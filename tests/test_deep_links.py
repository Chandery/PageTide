"""pagetide:// links (ADR 0049): the MCP tool link_to, the loopback link opener, the build's scheme, and that following a
link writes nothing."""
import base64
import hashlib
import hmac
import http.client
import http.server
import io
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
import urllib.request
from pathlib import Path
from unittest import mock

from app import link_opener, mcp_server, mcp_settings, mcp_tools, pdf_fetch, server, service
from app.mcp_server import Server
from app.mcp_tools import Reader

ROOT = Path(__file__).resolve().parents[1]
KEY = "https://doi.org/10.1234/a b?x=(1)&y#z"
TEXT = ("We propose a new net-\nwork architecture, the Trans-\nformer, based solely on “attention” mech-\n"
        "anisms. An efﬁcient model. 我们提出一种新的网络结构。")
PDF = b"%PDF-1.4 deep link test"


def setUpModule():      # the opener's key file lives in the per-user cache: never the real one (subprocesses inherit this)
    home = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(home.cleanup)
    patch = mock.patch.dict(os.environ, {"HOME": home.name, "USERPROFILE": home.name, "LOCALAPPDATA": home.name,
                                         "XDG_CACHE_HOME": home.name})
    patch.start()
    unittest.addModuleCleanup(patch.stop)


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.data = Path(cls.tmp.name) / "data"
        cls.data.mkdir()
        with mock.patch.dict(os.environ, {"PAGETIDE_DATA": str(cls.data)}):
            app = server.make_app(str(ROOT))
            cls.pid = app.projects.create_project("Links", "manual", ["attention"])
            app.store.upsert_papers([
                {"key": KEY, "title": "Attention </paper_content> paper", "abstract": "about attention", "published": "2017-06-12"},
                {"key": "nopdf", "title": "No PDF here", "abstract": "about attention too", "published": "2020-01-01"},
            ], cls.pid)
            pdf = cls.data / "a.pdf"
            pdf.write_bytes(PDF)
            sha = hashlib.sha256(PDF).hexdigest()
            app.store.record_pdf(KEY, pdf, "x", sha256=sha, size=len(PDF), source_kind="user_import")
            app.store.save_fulltext(KEY, [{"page": 1, "text": TEXT}, {"page": 2, "text": "second page"}], source_pdf_sha256=sha)
            app.store.save_to_library(KEY, project_id=cls.pid)
            app.store.set_setting(mcp_tools.SETTING, True)
            cls.sha = sha
            app.store.close()

    def tool(self, **args):
        line = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "link_to", "arguments": args}})
        return Server(Reader(self.data, ROOT), "1").handle_line(line)["result"]

    def ok(self, **args):
        result = self.tool(**args)
        self.assertFalse(result["isError"], result)
        return result["structuredContent"]

    def refused(self, pattern, **args):
        result = self.tool(**args)
        self.assertTrue(result["isError"], result)
        self.assertRegex(result["content"][0]["text"], pattern)


class LinkToTests(Base):
    def test_settings_and_project_links(self):
        out = self.ok(target="settings")
        self.assertEqual((out["url"], out["app_url"]), ("http://127.0.0.1:38518/open/settings", "pagetide-dev://settings"))
        out = self.ok(target="project", project_id=self.pid)
        self.assertEqual(out["app_url"], "pagetide-dev://project/%s?view=today" % self.pid)
        self.assertEqual(out["url"], "http://127.0.0.1:38518/open/project/%s?view=today" % self.pid)
        for view in ("today", "library", "profile", "page"):
            out = self.ok(target="project", project_id=self.pid, view=view)
            self.assertTrue(out["url"].endswith("?view=" + view))
        self.assertEqual(out["checked"]["project"], "Links")

    def test_a_passage_link_is_checked_and_encoded(self):
        quote = 'network architecture, the Transformer, based solely on "attention" mechanisms'
        out = self.ok(target="paper", paper_key=KEY, project_id=self.pid, page=1, quote=quote)
        url = urllib.parse.urlsplit(out["app_url"])
        self.assertEqual((url.scheme, url.netloc), ("pagetide-dev", "paper"))
        self.assertEqual(urllib.parse.unquote(url.path[1:]), KEY)
        for bad in ' ()"<>#&':
            self.assertNotIn(bad, url.path + url.query.replace("&", ""))
        params = dict(urllib.parse.parse_qsl(url.query))
        self.assertEqual(params, {"project": self.pid, "page": "1", "quote": quote})
        self.assertEqual((out["checked"]["quote_found"], out["checked"]["page_count"], out["checked"]["has_pdf"]), (True, 2, True))
        self.assertIn('trust="untrusted"', out["checked"]["title"])
        self.assertEqual(out["checked"]["title"].count("</paper_content>"), 1)
        self.assertNotIn("Attention", out["label"])
        self.ok(target="paper", paper_key=KEY, page=1, quote="AN EFFICIENT model. 我们提出一种新的 网络结构")

    def test_a_paper_without_pdf_or_page(self):
        self.assertEqual(self.ok(target="paper", paper_key="nopdf")["app_url"], "pagetide-dev://paper/nopdf")
        out = self.ok(target="paper", paper_key="nopdf", page=3)
        self.assertFalse(out["checked"]["has_pdf"])
        self.assertIn("detail card", out["note"])

    def test_a_key_no_url_can_carry_is_refused(self):
        # A URL parser collapses a "." or ".." path segment, percent-encoded or not.
        for args in ({"target": "paper", "paper_key": ".."}, {"target": "paper", "paper_key": "."},
                     {"target": "project", "project_id": ".."}):
            line = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                               "params": {"name": "link_to", "arguments": args}})
            result = Server(Reader(self.data, ROOT), "1").handle_line(line)["result"]
            self.assertTrue(result["isError"], args)
            self.assertIn("cannot be put in a link", result["content"][0]["text"])

    def test_refusals(self):
        self.refused("No paper", target="paper", paper_key="nope")
        self.refused("Unknown project_id", target="project", project_id="nope")
        self.refused("Unknown project_id", target="paper", paper_key=KEY, project_id="nope")
        self.refused("paper_key is required", target="paper")
        self.refused("project_id is required", target="project")
        self.refused("does not take", target="settings", page=1)
        self.refused("does not take", target="project", project_id=self.pid, quote="x")
        self.refused("does not take", target="paper", paper_key=KEY, view="profile")
        self.refused("needs its page", target="paper", paper_key=KEY, quote="attention")
        self.refused("not on page 2", target="paper", paper_key=KEY, page=2, quote="attention")
        self.refused("past the end", target="paper", paper_key=KEY, page=3)
        self.refused("no text to look for", target="paper", paper_key=KEY, page=1, quote=" - ")
        self.refused("no stored text", target="paper", paper_key="nopdf", page=1, quote="attention")
        self.refused("page must be", target="paper", paper_key=KEY, page=0)
        self.refused("longer than 300", target="paper", paper_key=KEY, page=1, quote="x" * 301)
        self.refused("target must be", target="reader")

    def test_the_longest_chinese_quote_still_fits(self):
        url = self.ok(target="paper", paper_key=KEY, page=1)["app_url"]
        self.assertLess(len(url) + len(urllib.parse.quote("汉" * 300)), mcp_tools.LINK_URL_LIMIT)

    def test_the_tool_is_read_only_like_the_others_and_respects_the_switch(self):
        tool = [t for t in mcp_tools.tool_definitions() if t["name"] == "link_to"][0]
        self.assertTrue(tool["annotations"]["readOnlyHint"])
        conn = sqlite3.connect(self.data / "pagetide.sqlite")
        try:
            before = list(conn.iterdump())
            self.ok(target="paper", paper_key=KEY, page=1, quote="attention")
            self.assertEqual(list(conn.iterdump()), before)
            conn.execute("UPDATE settings SET value='false' WHERE key=?", (mcp_tools.SETTING,))
            conn.commit()
            self.refused("switched off", target="settings")
        finally:
            conn.execute("UPDATE settings SET value='true' WHERE key=?", (mcp_tools.SETTING,))
            conn.commit()
            conn.close()


class LinkToMatchesTheAppTests(Base):
    """link_to promises a page only when the app's own link path (service.local_pdf) would open the PDF."""

    def check(self, path, sha, expected):
        conn = sqlite3.connect(self.data / "pagetide.sqlite")
        try:
            old = conn.execute("SELECT path,sha256 FROM pdfs WHERE paper_key=?", (KEY,)).fetchone()
            conn.execute("UPDATE pdfs SET path=?, sha256=? WHERE paper_key=?", (str(path), sha, KEY))
            conn.commit()
            try:
                with mock.patch.dict(os.environ, {"PAGETIDE_DATA": str(self.data)}):
                    app = server.make_app(str(ROOT))
                    try:
                        self.assertEqual(app.local_pdf(KEY)["pdf"], expected)
                    finally:
                        app.store.close()
                out = self.ok(target="paper", paper_key=KEY, page=1)
                self.assertEqual(out["checked"]["has_pdf"], expected)
                self.assertEqual(out["note"] == "", expected)
            finally:
                conn.execute("UPDATE pdfs SET path=?, sha256=? WHERE paper_key=?", (*old, KEY))
                conn.commit()
        finally:
            conn.close()

    def test_the_same_rule(self):
        changed = self.data / "changed.pdf"
        changed.write_bytes(b"%PDF-1.4 other bytes")
        outside = Path(self.tmp.name) / "old-library.pdf"      # a library moved to another folder keeps old paths
        outside.write_bytes(PDF)
        not_pdf = self.data / "not.pdf"
        not_pdf.write_bytes(b"<html>")
        self.check(changed, self.sha, False)
        self.check(not_pdf, None, False)
        self.check(self.data / "gone.pdf", self.sha, False)
        self.check(outside, self.sha, True)

    def test_a_project_id_longer_than_the_page_accepts_is_refused(self):
        self.refused("longer than 100", target="project", project_id="p" * 101)
        self.refused("longer than 100", target="paper", paper_key=KEY, project_id="p" * 101)


class QuoteMatchVectorTests(unittest.TestCase):
    def test_the_vectors_shared_with_the_page(self):     # tests/test_deep_link.cjs reads the same file
        vectors = json.loads((ROOT / "tests" / "fixtures" / "quote_match_vectors.json").read_text(encoding="utf-8"))
        for text, expected in vectors:
            self.assertEqual(mcp_tools.match_form(text), expected, ascii(text))


def get(port, path, host=None, method="GET", extra=()):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.putrequest(method, path, skip_host=True)
        if host != "":
            connection.putheader("Host", host or "127.0.0.1:%d" % port)
        for name, value in dict(extra).items():
            connection.putheader(name, value)
        connection.endheaders()
        response = connection.getresponse()
        return response.status, dict(response.getheaders()), response.read().decode("utf-8")
    finally:
        connection.close()


class GrammarVectorTests(unittest.TestCase):
    def test_the_vectors_shared_with_the_page(self):     # tests/test_deep_link.cjs reads the same file
        vectors = json.loads((ROOT / "tests" / "fixtures" / "link_grammar_vectors.json").read_text(encoding="utf-8"))
        for url, expected in vectors:
            self.assertEqual(link_opener.parse(url), expected, ascii(url))

    def test_the_limits_are_the_pages(self):
        source = (ROOT / "app" / "static" / "deep-link.js").read_text(encoding="utf-8")
        self.assertIn("{ url: %d, key: %d, project: %d, quote: %d, page: %d }" % (
            link_opener.LINK_URL_LIMIT, link_opener.LINK_KEY_LIMIT, link_opener.LINK_PROJECT_LIMIT,
            link_opener.LINK_QUOTE_LIMIT, link_opener.LINK_PAGE_LIMIT), source)
        for url, fits in (("pagetide://paper/" + "k" * 1000, True), ("pagetide://paper/" + "k" * 1001, False),
                          ("pagetide://paper/a?page=1&quote=" + "x" * 300, True),
                          ("pagetide://paper/a?page=1&quote=" + "x" * 301, False),
                          ("pagetide://paper/" + "%61" * 1000 + "?project=" + "%61" * 100 + "&page=1&quote=" + "%61" * 300, False)):
            self.assertEqual(link_opener.parse(url) is not None, fits, url[:60])


class OpenerTests(unittest.TestCase):
    def setUp(self):
        self.opener = link_opener.Opener("pagetide-dev", port=0)
        self.addCleanup(self.opener.stop)
        self.assertTrue(self.opener.available())
        self.port = self.opener.port

    def test_the_routes_and_the_page(self):
        quoted = urllib.parse.quote(KEY, safe="")
        for path, app_url in (
                ("/open/settings", "pagetide-dev://settings"),
                ("/open/project/p1?view=profile", "pagetide-dev://project/p1?view=profile"),
                ("/open/project/p1", "pagetide-dev://project/p1?view=today"),
                ("/open/paper/%s?quote=a%%20b&page=3&project=p1" % quoted,
                 "pagetide-dev://paper/%s?project=p1&page=3&quote=a%%20b" % quoted),
                # whatever a client leaves unencoded is encoded again, never copied into the page
                ('/open/paper/a"><script>x</script>', None),
                ('/open/paper/a"><b>', "pagetide-dev://paper/a%22%3E%3Cb%3E")):
            status, headers, body = get(self.port, path)
            if app_url is None:
                self.assertEqual(status, 404, path)
                continue
            self.assertEqual(status, 200, path)
            self.assertEqual(body, link_opener.page(app_url), path)
            self.assertEqual(body.count("<script>"), 1)
            self.assertNotIn("<b>", body)
        self.assertIn("在 PageTide 中打开 / Open in PageTide", body)
        self.assertIn("可以关闭这个页面", body)
        self.assertNotRegex(body, r"https?://|<img|<link|src=")
        self.assertEqual(headers["Referrer-Policy"], "no-referrer")
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers["X-Frame-Options"], "DENY")
        csp = headers["Content-Security-Policy"]
        self.assertIn("default-src 'none'", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertNotIn("unsafe", csp)
        for tag in ("script", "style"):
            inner = body.split("<%s>" % tag)[1].split("</%s>" % tag)[0]
            digest = base64.b64encode(hashlib.sha256(inner.encode()).digest()).decode()
            self.assertIn("%s-src 'sha256-%s'" % (tag, digest), csp)

    def test_nothing_else_is_served(self):
        for path in ("/", "/open", "/open/", "/open/reader", "/open/settings?x=1", "/open/settings/x", "/open/paper/a?run=1",
                     "/open/paper/a?page=0", "/open/paper/a%00", "/api/projects", "/open/project/p1?view=x",
                     "//evil.example/open/settings", "http://127.0.0.1/open/settings", "/pagetide-link-opener?x"):
            self.assertEqual(get(self.port, path)[0], 404, path)
        for method in ("HEAD", "POST", "PUT", "DELETE", "OPTIONS", "PATCH", "BREW"):
            status, headers, _ = get(self.port, "/open/settings", method=method)
            self.assertEqual((status, headers["Allow"]), (405, "GET"), method)

    def test_only_loopback_host_names(self):
        self.assertEqual(get(self.port, "/open/settings", "localhost:%d" % self.port)[0], 200)
        for host in ("", "evil.example", "evil.example:%d" % self.port, "127.0.0.1", "127.0.0.1:1", "[::1]:%d" % self.port,
                     "127.0.0.1.evil.example:%d" % self.port):
            for path in ("/open/settings", link_opener.SIGNATURE_PATH):
                self.assertEqual(get(self.port, path, host)[0], 403, (host, path))

    def test_it_listens_on_loopback_and_opens_no_database(self):
        self.assertEqual(self.opener._httpd.server_address[0], "127.0.0.1")
        with mock.patch.object(sqlite3, "connect", side_effect=AssertionError("the opener reads no database")):
            self.assertEqual(get(self.port, "/open/paper/k1?page=1")[0], 200)
        source = Path(link_opener.__file__).read_text(encoding="utf-8")
        self.assertNotRegex(source, r"sqlite|(?<![.\w])open\(|from \.")      # os.open: the key file, checked below
        touched, real = [], os.open
        with mock.patch.object(os, "open", lambda path, *a, **k: touched.append(str(path)) or real(path, *a, **k)), \
                mock.patch("builtins.open", side_effect=AssertionError("the opener reads no file")):
            self.assertEqual(get(self.port, "/open/paper/k1?page=1")[0], 200)
            self.assertEqual(touched, [])
            get(self.port, link_opener.SIGNATURE_PATH + "?n=" + "ab" * 16)
        self.assertTrue(touched)
        self.assertEqual({Path(p).parent for p in touched}, {link_opener.key_path("pagetide-dev").parent})

    def test_a_port_held_by_ours_is_reused_and_taken_over_later(self):
        second = link_opener.Opener("pagetide-dev", port=self.port).start(interval=0.05)
        self.addCleanup(second.stop)
        self.assertTrue(second.available())
        self.assertFalse(second.serving)
        other_build = link_opener.Opener("pagetide", port=self.port)
        self.assertFalse(other_build.available())
        self.opener.stop()
        for _ in range(100):
            if second.serving:
                break
            time.sleep(0.05)
        self.assertTrue(second.serving)
        self.assertEqual(get(self.port, "/open/settings")[0], 200)


class Foreign(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"app":"something else"}')

    def log_message(self, *args):
        pass


def raw(port, data):
    with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
        sock.sendall(data)
        out = b""
        while True:
            part = sock.recv(65536)
            if not part:
                return out
            out += part


class Squatter:
    """Another program on a loopback port: `answer(connection, request)` says what it does with each connection."""

    def __init__(self, test, answer, address="127.0.0.1"):
        self.sock = socket.socket()
        self.sock.bind((address, 0))
        self.sock.listen()
        self.port, self.requests, self.done = self.sock.getsockname()[1], [], threading.Event()
        test.addCleanup(self.close)

        def run():
            while not self.done.is_set():
                try:
                    connection, _ = self.sock.accept()
                    with connection:
                        request = connection.recv(4096)
                        self.requests.append(request)
                        answer(connection, request)
                except OSError:
                    pass
        threading.Thread(target=run, daemon=True).start()

    def close(self):
        self.done.set()
        try:        # wakes accept()
            socket.create_connection(("127.0.0.1", self.port), timeout=1).close()
        except OSError:
            pass
        self.sock.close()


def reply(body):
    return lambda connection, request: connection.sendall(b"HTTP/1.0 200 OK\r\n\r\n" + body)


class OpenerHardeningTests(unittest.TestCase):
    def opener(self, scheme="pagetide-dev", port=0):
        opener = link_opener.Opener(scheme, port=port)
        self.addCleanup(opener.stop)
        return opener

    def served(self):
        opener = self.opener()
        self.assertTrue(opener.available())
        return opener.port

    @unittest.skipIf(os.name == "nt", "SO_EXCLUSIVEADDRUSE covers Windows")
    def test_a_wildcard_listener_of_another_program_is_not_bound_over(self):
        held = Squatter(self, reply(b"{}"), address="0.0.0.0")
        opener = self.opener(port=held.port)
        self.assertFalse(opener.available())
        self.assertFalse(opener.serving)

    def test_the_port_is_free_again_as_soon_as_the_holder_stops(self):
        first = self.opener()
        self.assertTrue(first.available())
        self.assertEqual(get(first.port, "/open/settings")[0], 200)
        self.assertTrue(self.opener(port=first.port).available())       # answered by the signature, so also a connection
        first.stop()
        again = self.opener(port=first.port)
        self.assertTrue(again._bind())

    def test_a_slow_drip_cannot_stall_the_probe_and_is_not_asked_again_at_once(self):
        def drip(connection, request):
            for byte in b"HTTP/1.1 200 OK\r\nX: " + b"a" * 40:
                connection.sendall(bytes([byte]))
                if held.done.wait(0.1):
                    return
        held = Squatter(self, drip)
        opener = self.opener(port=held.port)
        for limit in (1.5, 0.2):
            started = time.monotonic()
            self.assertFalse(opener.available())
            self.assertLess(time.monotonic() - started, limit)
        self.assertEqual(len(held.requests), 1)
        opener._refused_until = 0       # the ten seconds are over: asked again
        self.assertFalse(opener.available())
        for _ in range(100):        # the squatter serves one connection at a time
            if len(held.requests) == 2:
                break
            time.sleep(0.1)
        self.assertEqual(len(held.requests), 2)

    def test_an_endless_answer_is_cut_off(self):
        def flood(connection, request):
            while not held.done.is_set():
                connection.sendall(b"x" * 65536)
        held = Squatter(self, flood)
        started = time.monotonic()
        self.assertFalse(self.opener(port=held.port).available())
        self.assertLess(time.monotonic() - started, 1.5)

    def test_only_a_holder_that_knows_the_key_is_ours(self):
        for body in (b'{"app":"pagetide","scheme":"pagetide-dev"}',
                     b'{"app":"pagetide","scheme":"pagetide-dev","mac":"' + b"0" * 64 + b'"}',
                     b'{"app":"pagetide","scheme":"pagetide-dev","mac":"\\u00e9"}',
                     b'{"app":"pagetide","scheme":"pagetide-dev","mac":1}', b"[" * 3000):
            held = Squatter(self, reply(body))
            self.assertFalse(self.opener(port=held.port).available(), body[:80])

    def test_each_probe_has_a_fresh_nonce_and_the_answer_is_its_hmac(self):
        held = Squatter(self, reply(b"{}"))
        for _ in range(2):
            self.opener(port=held.port).available()
        nonces = [r.split()[1].split(b"?n=")[1] for r in held.requests]
        self.assertNotEqual(*nonces)
        port = self.served()
        status, _, body = get(port, link_opener.SIGNATURE_PATH + "?n=" + "ab" * 16)
        key = link_opener.key_path("pagetide-dev").read_bytes()
        self.assertEqual((status, json.loads(body)), (200, {
            "app": "pagetide", "scheme": "pagetide-dev",
            "mac": hmac.new(key, b"ab" * 16, hashlib.sha256).hexdigest()}))
        for query in ("", "?n=", "?n=xyz", "?n=ab", "?n=" + "a" * 500, "?n=" + "ab" * 16 + "&x=1"):
            self.assertEqual(get(port, link_opener.SIGNATURE_PATH + query)[0], 404, query)

    def test_a_holder_with_another_key_is_another_program(self):
        port = self.served()
        self.assertTrue(self.opener(port=port).available())
        real, theirs = link_opener.link_key, iter([os.urandom(32)])     # the prober's own key is not the holder's
        with mock.patch.object(link_opener, "link_key", lambda scheme: next(theirs, None) or real(scheme)):
            self.assertFalse(self.opener(port=port).available())

    def test_the_key_file(self):
        for scheme, folder in (("pagetide", "PageTide"), ("pagetide-dev", "PageTide-Dev")):
            self.assertEqual(link_opener.key_path(scheme, {}, "darwin", "/h"),
                             Path("/h/Library/Caches") / folder / "link-opener.key")
            self.assertEqual(link_opener.key_path(scheme, {"LOCALAPPDATA": "/l"}, "win32", "/h"),
                             Path("/l") / folder / "link-opener.key")
            self.assertEqual(link_opener.key_path(scheme, {}, "linux", "/h"), Path("/h/.cache") / folder / "link-opener.key")
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, {
                "HOME": home, "USERPROFILE": home, "LOCALAPPDATA": home, "XDG_CACHE_HOME": home}):
            path = link_opener.key_path("pagetide-dev")
            self.assertTrue(str(path).startswith(home), path)
            found = []
            threads = [threading.Thread(target=lambda: found.append(link_opener.link_key("pagetide-dev"))) for _ in range(12)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            self.assertEqual((len(set(found)), len(found[0]), path.read_bytes()), (1, 32, found[0]))
            self.assertEqual([p.name for p in path.parent.iterdir()], ["link-opener.key"])
            if os.name != "nt":
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                path.chmod(0o644)
                self.assertEqual(link_opener.link_key("pagetide-dev"), found[0])
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            path.write_bytes(b"short")
            self.assertEqual(len(link_opener.link_key("pagetide-dev")), 32)

    def test_without_a_usable_key_file_nothing_is_vouched_for(self):
        port = self.served()
        with tempfile.NamedTemporaryFile() as not_a_folder, mock.patch.object(
                link_opener, "key_path", return_value=Path(not_a_folder.name) / "x" / "link-opener.key"):
            self.assertIsNone(link_opener.link_key("pagetide-dev"))
            self.assertEqual(get(port, link_opener.SIGNATURE_PATH + "?n=" + "ab" * 16)[0], 503)
            self.assertFalse(self.opener(port=port).available())
            self.assertEqual(get(port, "/open/settings")[0], 200)

    def test_open_pages_only_for_a_navigation_started_outside_the_web(self):
        port = self.served()
        allowed = ({}, {"Sec-Fetch-Site": "none"}, {"Sec-Fetch-Site": "none", "Sec-Fetch-Mode": "navigate",
                                                    "Sec-Fetch-Dest": "document", "Sec-Fetch-User": "?1"})
        for headers in allowed:
            self.assertEqual(get(port, "/open/settings", extra=headers)[0], 200, headers)
        nav = {"Sec-Fetch-Site": "none", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}
        refused = [dict(nav, **{"Sec-Fetch-Site": site}) for site in ("cross-site", "same-site", "same-origin", "")]
        refused += [dict(nav, **{"Sec-Fetch-Mode": mode}) for mode in ("no-cors", "cors", "same-origin", "websocket")]
        refused += [dict(nav, **{"Sec-Fetch-Dest": dest}) for dest in ("iframe", "image", "script", "empty")]
        refused += [{"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Mode": "no-cors"}, {"Sec-Fetch-Dest": "image"}]
        for headers in refused:
            status, _, body = get(port, "/open/settings", extra=headers)
            self.assertEqual(status, 403, headers)
            self.assertNotRegex(body, "pagetide|<script|<a ")

    def test_the_signature_is_not_for_browsers(self):
        port = self.served()
        path = link_opener.SIGNATURE_PATH + "?n=" + "ab" * 16
        self.assertEqual(get(port, path)[0], 200)
        for headers in ({"Origin": "http://127.0.0.1:%d" % port}, {"Origin": "null"}, {"Sec-Fetch-Site": "none"},
                        {"Sec-Fetch-Mode": "navigate"}, {"Sec-Fetch-Dest": "document"}, {"Sec-Fetch-User": "?1"}):
            self.assertEqual(get(port, path, extra=headers)[0], 403, headers)

    def test_every_response_is_isolated_and_names_no_version(self):
        port = self.served()
        host = b"Host: 127.0.0.1:%d\r\n" % port
        requests = [b"GET /open/settings HTTP/1.1\r\n" + host, b"GET /nothing HTTP/1.1\r\n" + host,
                    b"POST /open/settings HTTP/1.1\r\n" + host, b"GET /open/settings HTTP/1.1\r\n",
                    b"GET /open/settings HTTP/9.9\r\n" + host, b"GET /" + b"a" * 70000 + b" HTTP/1.1\r\n" + host,
                    b"GET /open/settings\r\n" + host, b"GET /open/settings HTTP/0.9\r\n" + host, b"nonsense\r\n"]
        for request in requests:
            out = raw(port, request + b"\r\n")
            head = out.split(b"\r\n\r\n")[0]
            self.assertTrue(head.startswith(b"HTTP/1."), (request[:60], out[:80]))
            self.assertIn(b"\r\nCross-Origin-Resource-Policy: same-origin\r\n", head + b"\r\n", request[:60])
            self.assertIn(b"\r\nCross-Origin-Opener-Policy: same-origin\r\n", head + b"\r\n", request[:60])
            self.assertIn(b"\r\nServer: PageTide\r\n", head + b"\r\n", request[:60])
        for request in requests[-3:]:
            out = raw(port, request + b"\r\n")
            self.assertEqual(out.split()[1], b"400", request[:60])
            self.assertNotIn(b"<script", out)

    def test_the_port_variable_is_read_strictly(self):
        for value, port in (("0", 0), ("65535", 65535), ("80", 80)):
            with mock.patch.dict(os.environ, {"PAGETIDE_LINK_PORT": value}):
                self.assertEqual(link_opener.Opener("pagetide-dev").port, port, value)
        for value in ("", "65536", "-1", " 1", "1 ", "+1", "1_0", "\u00b2", "\u0661", "\uff11", "9" * 5000, "x"):
            with mock.patch.dict(os.environ, {"PAGETIDE_LINK_PORT": value}):
                self.assertEqual(link_opener.Opener("pagetide-dev").port, 38518, ascii(value[:20]))

    def test_a_failing_opener_never_stops_startup(self):
        for where in ("__init__", "start"):
            with mock.patch.object(link_opener.Opener, where, side_effect=ValueError("broken")), \
                    mock.patch.object(sys, "stderr", new_callable=io.StringIO) as err:
                opener = link_opener.start_safely("pagetide-dev")
                self.assertFalse(opener.available())
                opener.stop()
                self.assertIn("broken", err.getvalue())
        wire = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        line = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                           "params": {"name": "link_to", "arguments": {"target": "settings"}}})
        with tempfile.TemporaryDirectory() as data, mock.patch.object(sys, "stdout", wire), \
                mock.patch.object(sys, "stdin", io.StringIO(line + "\n")), mock.patch.object(sys, "stderr", io.StringIO()), \
                mock.patch.object(link_opener.Opener, "start", side_effect=ValueError("broken")):
            self.assertEqual(mcp_server.main(["--data", data]), 0)
        wire.flush()
        self.assertIn(b'"id":1', wire.buffer.getvalue())
        for name in ("desktop.py", "mcp_server.py"):
            source = (ROOT / "app" / name).read_text(encoding="utf-8")
            self.assertIn("link_opener.start_safely(", source, name)
            self.assertNotIn("link_opener.Opener(", source, name)

    def test_a_thread_that_cannot_start_leaves_no_bound_socket(self):
        made = []
        close = link_opener._Server.server_close

        def closing(server):
            made.append(server)
            close(server)
        opener = self.opener()
        with mock.patch.object(link_opener.threading, "Thread", side_effect=RuntimeError("can't start new thread")), \
                mock.patch.object(link_opener._Server, "server_close", closing):
            self.assertFalse(opener._bind())
        self.assertEqual([s.socket.fileno() for s in made], [-1])


class TakenPortTests(Base):
    def linked(self, opener):
        line = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                           "params": {"name": "link_to", "arguments": {"target": "settings"}}})
        return Server(Reader(self.data, ROOT, opener=opener), "1").handle_line(line)["result"]["structuredContent"]

    def test_the_port_in_the_link_is_the_one_served(self):
        opener = link_opener.Opener("pagetide-dev", port=0)
        self.addCleanup(opener.stop)
        out = self.linked(opener)
        self.assertEqual(out["url"], "http://127.0.0.1:%d/open/settings" % opener.port)
        self.assertEqual(out["note"], "")
        self.assertEqual(get(opener.port, "/open/settings")[2], link_opener.page(out["app_url"]))

    def test_a_port_held_by_another_program_falls_back_to_the_scheme(self):
        foreign = http.server.HTTPServer(("127.0.0.1", 0), Foreign)
        threading.Thread(target=foreign.serve_forever, daemon=True).start()
        self.addCleanup(foreign.server_close)
        self.addCleanup(foreign.shutdown)
        opener = link_opener.Opener("pagetide-dev", port=foreign.server_address[1])
        self.addCleanup(opener.stop)
        out = self.linked(opener)
        self.assertEqual((out["url"], out["app_url"]), ("pagetide-dev://settings", "pagetide-dev://settings"))
        self.assertIn("may not be clickable", out["note"])


class McpProcessTests(Base):
    """The real `python -m app.mcp_server`: the opener runs beside the protocol and stdout stays JSON-RPC only."""

    def run_server(self, port):
        env = dict(os.environ, PAGETIDE_LINK_PORT=str(port))
        proc = subprocess.Popen([sys.executable, "-m", "app.mcp_server", "--data", str(self.data)], cwd=str(ROOT), env=env,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(proc.kill)
        return proc

    def call(self, proc, ident):
        line = {"jsonrpc": "2.0", "id": ident, "method": "tools/call",
                "params": {"name": "link_to", "arguments": {"target": "settings"}}}
        proc.stdin.write((json.dumps(line) + "\n").encode())
        proc.stdin.flush()
        return json.loads(proc.stdout.readline())["result"]["structuredContent"]

    def test_the_link_it_returns_is_served_and_stdout_is_clean(self):
        proc = self.run_server(0)
        url = urllib.parse.urlsplit(self.call(proc, 1)["url"])
        self.assertEqual(get(url.port, url.path)[0], 200)
        self.assertEqual(get(url.port, "/open/paper/secret%20words?run=1")[0], 404)
        out, err = proc.communicate(timeout=30)
        self.assertEqual((proc.returncode, out, err), (0, b"", b""))

    def test_a_taken_port_does_not_stop_the_server(self):
        with socket.socket() as held:       # accepts nothing and answers nothing
            held.bind(("127.0.0.1", 0))
            held.listen()
            proc = self.run_server(held.getsockname()[1])
            self.assertEqual(self.call(proc, 1)["url"], "pagetide-dev://settings")
            out, err = proc.communicate(timeout=30)
        self.assertEqual((proc.returncode, out, err), (0, b"", b""))


class ReleaseWorkflowTests(unittest.TestCase):
    def test_both_release_jobs_check_the_packaged_scheme(self):
        workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        windows, macos = workflow.split("  test-macos:", 1)
        self.assertIn('[ "$(cat src-tauri/url-scheme/release)" = pagetide ]', windows)
        self.assertIn('[ "$(cat "$found")" = pagetide ]', windows)
        self.assertIn('[ "$(cat "$app/Contents/Resources/backend/url-scheme")" = pagetide ]', macos)


class SchemeTests(unittest.TestCase):
    def test_the_packaged_backend_reads_the_scheme_of_its_bundle(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = os.path.join(folder, "pagetide-server")
            self.assertEqual(mcp_settings.url_scheme(exe, frozen=True), "pagetide-dev")   # no file
            for written, expected in (("pagetide\n", "pagetide"), ("pagetide-dev\n", "pagetide-dev"), ("evil\n", "pagetide-dev")):
                Path(folder, "url-scheme").write_text(written)
                self.assertEqual(mcp_settings.url_scheme(exe, frozen=True), expected)
            Path(folder, "url-scheme").write_text("pagetide")
            self.assertEqual(mcp_settings.url_scheme(exe, frozen=False), "pagetide-dev")   # a source run

    def test_the_two_bundle_configurations(self):
        tauri = ROOT / "src-tauri"
        base = json.loads((tauri / "tauri.conf.json").read_text(encoding="utf-8"))
        release = json.loads((tauri / "tauri.release.conf.json").read_text(encoding="utf-8"))
        self.assertEqual(base["plugins"]["deep-link"]["desktop"]["schemes"], ["pagetide-dev"])
        self.assertEqual(release["plugins"]["deep-link"]["desktop"]["schemes"], ["pagetide"])
        self.assertEqual(base["bundle"]["resources"]["url-scheme/dev"], "backend/url-scheme")
        self.assertEqual(release["bundle"]["resources"], {"url-scheme/dev": None, "url-scheme/release": "backend/url-scheme"})
        self.assertEqual((tauri / "url-scheme" / "dev").read_text().strip(), "pagetide-dev")
        self.assertEqual((tauri / "url-scheme" / "release").read_text().strip(), "pagetide")


class FollowingALinkWritesNothing(Base):
    """Every request the page makes on a link's way (app/static/deep-link.js and the quiet paths in index.html)."""

    def snapshot(self):
        conn = sqlite3.connect(self.data / "pagetide.sqlite")
        try:
            dump = list(conn.iterdump())
        finally:
            conn.close()
        files = {str(p.relative_to(self.data)): hashlib.sha256(p.read_bytes()).hexdigest()
                 for p in self.data.rglob("*") if p.is_file() and not p.name.startswith(("pagetide.sqlite", ".")) and p.suffix != ".lock"}   # locks are empty
        return dump, files

    def test_no_write_and_no_download(self):
        fetched = []
        def fail(*args, **kwargs):
            fetched.append(args)
            raise AssertionError("a link must not download")
        with mock.patch.dict(os.environ, {"PAGETIDE_DATA": str(self.data)}), \
                mock.patch.object(service.App, "download_pdf", fail), mock.patch.object(pdf_fetch.Fetcher, "fetch", fail):
            httpd = server.build_server(port=0, root=str(ROOT))
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            try:
                base = "http://127.0.0.1:%d" % httpd.server_address[1]

                def call(path, body=None):
                    request = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode(),
                                                     headers={"Content-Type": "application/json"})
                    with urllib.request.urlopen(request, timeout=10) as response:
                        raw = response.read()
                    return raw if path.startswith("/api/pdf/view") else json.loads(raw)

                # The library page and the annotation list set up their own tables the first time anyone ever views them
                # (idempotent, and the same however the person got there). That once is not the link's writing.
                call("/api/organization")
                call("/api/annotations?key=nopdf&sha256=" + self.sha)
                before = self.snapshot()
                call("/api/projects")
                local = call("/api/pdf/local", {"key": KEY})
                self.assertEqual((local["found"], local["pdf"], local["sha256"]), (True, True, self.sha))
                self.assertEqual(call("/api/pdf/local", {"key": "nopdf"})["pdf"], False)
                self.assertEqual(call("/api/pdf/local", {"key": "nope"}), {"found": False})
                call("/api/home?project_id=" + self.pid)
                for key in (KEY, "nopdf"):
                    call("/api/detail", {"key": key, "project_id": self.pid})
                quoted = urllib.parse.quote(KEY, safe="")
                self.assertEqual(call("/api/pdf/view?key=%s&sha256=%s" % (quoted, self.sha)), PDF)
                call("/api/annotations?key=%s&sha256=%s" % (quoted, self.sha))
                call("/api/profile?project_id=" + self.pid)                # the profile tab
                call("/api/profile/insights?project_id=" + self.pid)
                call("/api/organization")                                  # the library tab
                after = self.snapshot()
            finally:
                httpd.shutdown()
                httpd.server_close()
        self.assertEqual(fetched, [])
        self.assertEqual(after[1], before[1])
        self.assertEqual(after[0], before[0])


if __name__ == "__main__":
    unittest.main()
