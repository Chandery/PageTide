"""The loopback link opener (ADR 0049 addendum): an http:// page that hands over to the pagetide:// scheme.

Claude Desktop and Codex strip links whose scheme is not http(s) or file, so link_to gives the reader
http://127.0.0.1:<fixed port>/open/... and this service answers with a small static page that navigates to the
custom-scheme URL. It only navigates: loopback only, loopback Host names only (DNS rebinding), GET only, no database, no
outbound request, nothing logged, and no file except its own key (below). The custom URL is rebuilt from validated parts,
never copied from the request. The page is only for a navigation a browser reports as started outside the web, and whether
a taken port is held by another PageTide process is proved with an HMAC over a per-user secret.
The grammar mirrors app/static/deep-link.js (shared vectors: tests/fixtures/link_grammar_vectors.json).
"""
import base64
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import socket
import socketserver
import stat
import sys
import threading
import time
import unicodedata
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, unquote_to_bytes

PORTS = {"pagetide": 38517, "pagetide-dev": 38518}
PORT_ENV = "PAGETIDE_LINK_PORT"     # tests only: 0 picks a free port
SIGNATURE_PATH = "/pagetide-link-opener"
RETRY_SECONDS = 5
PROBE_SECONDS = 1.0                 # the whole exchange with whoever holds the port, however slowly it answers
PROBE_BYTES = 4096
REFUSED_SECONDS = 10                # a holder that is not ours is not asked again for this long
KEY_BYTES = 32
_SIGNATURE = re.compile(re.escape(SIGNATURE_PATH) + r"\?n=([0-9a-f]{16,128})")

# ------------------------------------------------------------------------------------------------------------- grammar
LINK_URL_LIMIT, LINK_KEY_LIMIT, LINK_QUOTE_LIMIT, LINK_PAGE_LIMIT = 4096, 1000, 300, 10000
LINK_PROJECT_LIMIT = 100
LINK_VIEWS = ("today", "library", "profile", "page")
DOT_SEGMENTS = (".", "..")          # URL parsers collapse them, percent-encoded or not: they cannot be a path segment
_QUOTE_MARKS = {ord(c): "'" for c in "‘’‚‛′"}
_QUOTE_MARKS.update({ord(c): '"' for c in "“”„‟″"})
_URL = re.compile(r"([a-z-]+)://(paper|project|settings)(?:/([^/?#]*))?(?:\?([^#]*))?")
_PARAMS = {"paper": ("project", "page", "quote"), "project": ("view",), "settings": ()}


def match_form(text):
    """Text reduced for quote matching: case, spacing, hyphenation, accents and quotation-mark shapes do not count."""
    # One code point at a time, as the page does: lowercasing must not depend on the neighbours (Greek final sigma).
    kept = [c for ch in text for part in unicodedata.normalize("NFKD", ch) for c in part.lower()
            if not (c.isspace() or unicodedata.category(c) in ("Pd", "Mn", "Mc", "Me") or c in "\u00ad\u200b\u200c\u200d\u200e\u200f\u2060\ufeff\u2212")]
    return "".join(kept).translate(_QUOTE_MARKS)


def _decode(value, limit):
    """decodeURIComponent plus the page's limits; None when the page would refuse the value."""
    if re.search(r"%(?![0-9A-Fa-f]{2})", value):
        return None
    try:
        text = unquote_to_bytes(value).decode("utf-8")
    except UnicodeError:
        return None
    if not text or len(text) > limit or re.search("[\x00-\x1f\x7f-\x9f]", text):
        return None
    return text


def parse(url):
    """The link as a dict, exactly as deep-link.js `parse` reads it, or None. Either scheme is accepted."""
    if not isinstance(url, str) or len(url) > LINK_URL_LIMIT:
        return None
    found = _URL.fullmatch(url)
    if not found or found.group(1) not in PORTS:
        return None
    target, segment, query = found.group(2), found.group(3), found.group(4)
    params = {}
    for part in query.split("&") if query else []:
        name, sign, value = part.partition("=")
        if not sign or not name or name not in _PARAMS[target] or name in params:
            return None
        params[name] = value
    if target == "settings":
        return None if segment or query is not None else {"target": target}
    ident = _decode(segment or "", LINK_KEY_LIMIT if target == "paper" else LINK_PROJECT_LIMIT)
    if ident is None or ident in DOT_SEGMENTS:
        return None
    if target == "project":
        view = params.get("view", "today")
        return {"target": target, "project": ident, "view": view} if view in LINK_VIEWS else None
    link = {"target": target, "key": ident}
    if "project" in params:
        link["project"] = _decode(params["project"], LINK_PROJECT_LIMIT)
        if link["project"] is None:
            return None
    if "page" in params:
        if not re.fullmatch(r"[1-9][0-9]{0,4}", params["page"]) or int(params["page"]) > LINK_PAGE_LIMIT:
            return None
        link["page"] = int(params["page"])
    if "quote" in params:
        link["quote"] = _decode(params["quote"], LINK_QUOTE_LIMIT)
        if link["quote"] is None or "page" not in link or not match_form(link["quote"]):
            return None
    return link


def build(scheme, link):
    """The one spelling of a link: everything percent-encoded, parameters in a fixed order."""
    target = link["target"]
    if target == "settings":
        return scheme + "://settings"
    ident = link["key"] if target == "paper" else link["project"]
    names = ("project", "page", "quote") if target == "paper" else ("view",)
    query = "&".join("%s=%s" % (n, quote(str(link[n]), safe="")) for n in names if n in link)
    return "%s://%s/%s%s" % (scheme, target, quote(ident, safe=""), "?" + query if query else "")


def http_url(port, app_url):
    return "http://127.0.0.1:%d/open/%s" % (port, app_url.split("://", 1)[1])


# ----------------------------------------------------------------------------------------------------------------- key
def key_path(scheme, environ=None, platform=None, home=None):
    """The per-user secret shared by the PageTide processes of one build, in the OS per-user cache folder."""
    environ = os.environ if environ is None else environ
    platform = sys.platform if platform is None else platform
    home = Path.home() if home is None else Path(home)
    if platform.startswith("win"):
        base = Path(environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
    elif platform == "darwin":
        base = home / "Library" / "Caches"
    else:
        base = Path(environ.get("XDG_CACHE_HOME") or home / ".cache")
    return base / ("PageTide" if scheme == "pagetide" else "PageTide-Dev") / "link-opener.key"


def _read_key(path):
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    handle = os.open(str(path), flags)
    try:
        found = os.fstat(handle)
        if not stat.S_ISREG(found.st_mode):
            raise OSError("the key is not a regular file")
        if hasattr(os, "getuid"):
            if found.st_uid != os.getuid():
                raise OSError("the key belongs to another user")
            if found.st_mode & 0o077:
                os.fchmod(handle, 0o600)
        return os.read(handle, KEY_BYTES + 1)
    finally:
        os.close(handle)


def _create_key(path):
    """Written beside and then linked into place: a reader never sees half a key, and the first writer wins."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temp = path.with_name("%s.%s.tmp" % (path.name, secrets.token_hex(8)))
    handle = os.open(str(temp), os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(secrets.token_bytes(KEY_BYTES))
        try:
            os.link(str(temp), str(path))
        except FileExistsError:
            pass
        except OSError:             # a file system without hard links
            os.replace(str(temp), str(path))
    finally:
        try:
            os.unlink(str(temp))
        except FileNotFoundError:
            pass


def link_key(scheme):
    """The secret, created on first use; None when it cannot be kept (then no other holder can be recognised)."""
    path = key_path(scheme)
    try:
        try:
            key = _read_key(path)
        except FileNotFoundError:
            _create_key(path)
            key = _read_key(path)
        if len(key) != KEY_BYTES:   # damaged
            os.unlink(str(path))
            _create_key(path)
            key = _read_key(path)
    except OSError:
        return None
    return key if len(key) == KEY_BYTES else None


def _sign(key, nonce):
    return hmac.new(key, nonce.encode("ascii"), hashlib.sha256).hexdigest()


# ---------------------------------------------------------------------------------------------------------------- page
_STYLE = ("body{font:16px/1.6 -apple-system,system-ui,sans-serif;text-align:center;margin:20vh 16px 0;color-scheme:light dark}"
          "a{display:inline-block;padding:10px 20px;border:1px solid;border-radius:8px;text-decoration:none;color:inherit}")
# The close is late on purpose: browsers ask before opening an app, and closing the tab would take that question with it.
_SCRIPT = ("location.href=document.getElementById('open').getAttribute('href');"
           "setTimeout(function(){window.close()},10000);")
_PAGE = ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
         '<meta name="viewport" content="width=device-width,initial-scale=1"><title>在 PageTide 中打开</title>'
         "<style>%s</style></head><body><p><a id=\"open\" href=\"%s\">在 PageTide 中打开 / Open in PageTide</a></p>"
         "<p>可以关闭这个页面 / You can close this page.</p><script>%s</script></body></html>")


def _hash(text):
    return "'sha256-%s'" % base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode("ascii")


_CSP = ("default-src 'none'; script-src %s; style-src %s; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
        % (_hash(_SCRIPT), _hash(_STYLE)))


def page(app_url):
    return _PAGE % (_STYLE, html.escape(app_url, quote=True), _SCRIPT)


_REFUSED = ('<!doctype html><html><head><meta charset="utf-8"></head><body>'
            "<p>请从其他应用点开这个链接，或把地址粘贴到浏览器地址栏。</p>"
            "<p>Open this link from another application, or paste it into the address bar.</p></body></html>")


def _started_outside_the_web(headers):
    """A top-level navigation the person started from another application (or a browser that does not say)."""
    for name, wanted in (("Sec-Fetch-Site", "none"), ("Sec-Fetch-Mode", "navigate"), ("Sec-Fetch-Dest", "document")):
        if any(value != wanted for value in headers.get_all(name) or []):
            return False
    return True


# -------------------------------------------------------------------------------------------------------------- server
class _Handler(BaseHTTPRequestHandler):
    timeout = 5                     # an idle connection does not keep its thread
    default_request_version = "HTTP/1.0"      # so that the refusal of a malformed request line has headers

    def version_string(self):
        return "PageTide"

    def parse_request(self):
        if not super().parse_request():
            return False
        if len(self.requestline.split()) < 3 or self.request_version == "HTTP/0.9":
            self.request_version = "HTTP/1.0"
            self.send_error(400)
            return False
        return True

    def send_error(self, code, message=None, explain=None):     # the base class's own refusals, with our headers
        self.close_connection = True
        self._reply(int(code), "text/plain", "bad request")

    def log_message(self, *args):   # a request path names a paper and quotes it: never logged
        pass

    def __getattr__(self, name):    # every other method: HEAD, POST, OPTIONS, anything made up
        if name.startswith("do_"):
            return lambda: self._reply(405, "text/plain", "method not allowed", {"Allow": "GET"})
        raise AttributeError(name)

    def _reply(self, status, kind, body, extra=None):
        data = body.encode("utf-8")
        self.send_response(status)
        headers = {"Content-Type": kind + "; charset=utf-8", "Content-Length": str(len(data)), "Cache-Control": "no-store",
                   "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff",
                   "Content-Security-Policy": _CSP, "Cross-Origin-Resource-Policy": "same-origin",
                   "Cross-Origin-Opener-Policy": "same-origin", "Connection": "close"}
        headers.update(extra or {})
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def do_GET(self):
        port = self.server.server_port
        hosts = self.headers.get_all("Host") or []
        if len(hosts) != 1 or hosts[0].lower() not in ("127.0.0.1:%d" % port, "localhost:%d" % port):
            return self._reply(403, "text/plain", "forbidden")
        scheme, link = self.server.scheme, None
        asked = _SIGNATURE.fullmatch(self.path)
        if asked:
            if "Origin" in self.headers or any(name.lower().startswith("sec-fetch-") for name in self.headers.keys()):
                return self._reply(403, "text/plain", "forbidden")      # for PageTide processes, not for browsers
            key = link_key(scheme)
            if key is None:
                return self._reply(503, "text/plain", "unavailable")
            return self._reply(200, "application/json", json.dumps(
                {"app": "pagetide", "scheme": scheme, "mac": _sign(key, asked.group(1))}))
        if self.path.startswith("/open/"):
            if not _started_outside_the_web(self.headers):
                return self._reply(403, "text/html", _REFUSED)
            if all("!" <= c <= "~" for c in self.path):
                link = parse(scheme + "://" + self.path[len("/open/"):])
        app_url = build(scheme, link) if link else ""
        if not link or len(app_url) > LINK_URL_LIMIT:
            return self._reply(404, "text/plain", "not found")
        return self._reply(200, "text/html", page(app_url))


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    # Never SO_REUSEADDR: on macOS it binds 127.0.0.1 over another program's 0.0.0.0 listener and takes its clients, and on
    # Windows it takes a port someone else holds. The price is TIME_WAIT, avoided in shutdown_request.
    allow_reuse_address = False
    linger_seconds, linger_bytes = 2.0, 1 << 20

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        socketserver.TCPServer.server_bind(self)    # not HTTPServer's: its name lookup can stall the start
        self.server_name, self.server_port = self.server_address[:2]

    def shutdown_request(self, request):
        """Let the client close first: whoever closes first keeps the port's TIME_WAIT, and that would stop the next
        holder from binding for half a minute. Every response has a length and says `Connection: close`."""
        try:
            deadline, left = time.monotonic() + self.linger_seconds, self.linger_bytes
            while left > 0:
                request.settimeout(max(deadline - time.monotonic(), 0.001))
                part = request.recv(65536)
                if not part or time.monotonic() >= deadline:
                    break
                left -= len(part)
        except OSError:
            pass
        self.close_request(request)

    def handle_error(self, request, client_address):
        pass


def _configured_port(scheme):
    value = os.environ.get(PORT_ENV, "")
    plain = value.isascii() and value.isdigit() and len(value) <= 5
    return int(value) if plain and int(value) <= 65535 else PORTS[scheme]


def _exchange(port, request):
    """One request to 127.0.0.1 (never through a proxy) under one deadline and size limit: (status, body) of whatever
    arrived. We close as soon as the announced length is in, before the server does."""
    deadline = time.monotonic() + PROBE_SECONDS
    data, end = b"", None
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(PROBE_SECONDS)
        sock.connect(("127.0.0.1", port))
        sock.sendall(request)
        while len(data) < PROBE_BYTES and (end is None or len(data) < end):
            left = deadline - time.monotonic()
            if left <= 0:
                break
            sock.settimeout(left)
            try:
                part = sock.recv(PROBE_BYTES - len(data))
            except socket.timeout:
                break
            if not part:
                break
            data += part
            head, sep, _ = data.partition(b"\r\n\r\n")
            length = re.search(rb"(?i)\r\nContent-Length: (\d{1,6})(?=\r\n|$)", head) if sep and end is None else None
            if length:
                end = len(head) + len(sep) + int(length.group(1))
    head, _, body = data.partition(b"\r\n\r\n")
    status = head.split(None, 2)[1:2]
    return (status[0] if status else b""), body


class Opener:
    """This process's share of the fixed port. Whoever binds it serves; the others (a second assistant, the app) reuse it
    and take over when it is free again."""

    def __init__(self, scheme, port=None):
        self.scheme = scheme
        self.port = _configured_port(scheme) if port is None else port
        self._httpd = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._refused_until = 0.0

    @property
    def serving(self):
        return self._httpd is not None

    def _bind(self):
        with self._lock:
            if self._httpd is not None:
                return True
            if self._stop.is_set():
                return False
            try:
                httpd = _Server(("127.0.0.1", self.port), _Handler)
            except OSError:
                return False
            try:
                httpd.scheme = self.scheme
                threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True).start()
            except (OSError, RuntimeError):
                httpd.server_close()
                return False
            self._httpd, self.port = httpd, httpd.server_port
            return True

    def _held_by_ours(self):
        key = link_key(self.scheme)
        if key is None:
            return False
        nonce = secrets.token_hex(16)
        request = "GET %s?n=%s HTTP/1.0\r\nHost: 127.0.0.1:%d\r\n\r\n" % (SIGNATURE_PATH, nonce, self.port)
        try:
            status, body = _exchange(self.port, request.encode("ascii"))
            answer = json.loads(body.decode("utf-8"))
        except (OSError, ValueError, OverflowError, RecursionError):
            return False
        mac = answer.get("mac") if isinstance(answer, dict) else None
        return (status == b"200" and isinstance(mac, str) and answer.get("scheme") == self.scheme
                and hmac.compare_digest(mac.encode("utf-8", "replace"), _sign(key, nonce).encode("ascii")))

    def available(self):
        """Will an http link on this port reach PageTide: we serve it (or can now), or another PageTide process does."""
        if self._bind():
            return True
        if time.monotonic() < self._refused_until:
            return False
        if self._held_by_ours():
            return True
        self._refused_until = time.monotonic() + REFUSED_SECONDS
        return False

    def start(self, interval=RETRY_SECONDS):
        """In the background: bind, and while someone else holds the port try again (binding only, nothing is sent)."""
        def run():
            while not self._bind() and not self._stop.wait(interval):
                pass
        threading.Thread(target=run, daemon=True).start()
        return self

    def stop(self):
        self._stop.set()
        with self._lock:
            httpd, self._httpd = self._httpd, None
        if httpd is not None:
            httpd.shutdown()
            httpd.server_close()


class _NoOpener:
    """Stands in when the opener could not be started: nothing is served, so link_to gives the scheme address."""
    port, serving = 0, False

    def available(self):
        return False

    def stop(self):
        pass


def start_safely(scheme):
    """A started Opener; whatever goes wrong, the program that asked still starts."""
    try:
        return Opener(scheme).start()
    except Exception as error:      # a convenience: never a reason not to start
        print("PageTide: the link opener did not start: %s: %s" % (type(error).__name__, error), file=sys.stderr)
        return _NoOpener()
