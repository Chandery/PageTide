"""One-click connect (ADR 0048): put PageTide into an assistant's own configuration, or take it out again.

Every target lives at a fixed, known location; nothing here takes a path from a request. Our own entry (`pagetide`,
`pagetide-dev` in a development build) is the only thing changed, and keys the person added to it are kept: the file is backed up first, written atomically with its old mode, and left untouched when it cannot be read.
Claude Code is changed only through its own CLI (`~/.claude.json` is live state that other processes write).
Runs on Python 3.9, so there is no TOML or YAML library: Codex and DSH files are edited as text."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from . import mcp_settings

# (id, display name, Skill target or None, experimental)
CLIENTS = (("claude_desktop", "Claude 桌面版", None, False),
           ("claude_code", "Claude Code", "claude_code", False),
           ("codex", "Codex", "agents", False),
           ("antigravity", "Antigravity", "agents", False),
           ("dsh", "DSH", "agents", True))
CLIENT_IDS = tuple(c[0] for c in CLIENTS)
APPLICATIONS = Path("/Applications")
SYSTEM_BIN_DIRS = (Path("/opt/homebrew/bin"), Path("/usr/local/bin"))
CLI_TIMEOUT = 20
DSH_BEGIN = "# >>> pagetide (managed by PageTide)"      # the release entry; a development build's say pagetide-dev
DSH_END = "# <<< pagetide"
TRANSLOCATED = ("请先把 PageTide 移到“应用程序”文件夹，从那里打开，再连接。"
                " / Move PageTide to the Applications folder, open it from there, then connect.")

_LOCK = threading.Lock()


class Unreadable(Exception):
    """The existing file cannot be understood safely, so it is not written."""


def _translocated():
    """macOS runs a freshly downloaded app from a random read-only mount that is gone after it quits."""
    return "/AppTranslocation/" in sys.executable


# ------------------------------------------------------------------------------------------------------------- locations
def _windows():
    return sys.platform.startswith("win")


def _appdata(variable, *fallback):
    value = os.environ.get(variable)
    return Path(value) if value else Path.home().joinpath("AppData", *fallback)


def config_path(client):
    home = Path.home()
    if client == "claude_desktop":
        if _windows():
            base = _appdata("APPDATA", "Roaming")
        else:
            base = home / "Library" / "Application Support"
        return _claude_desktop_folder(base) / "claude_desktop_config.json"
    if client == "codex":
        custom = os.environ.get("CODEX_HOME")
        return (Path(custom) if custom else home / ".codex") / "config.toml"
    if client == "antigravity":
        return home / ".gemini" / "config" / "mcp_config.json"
    if client == "dsh":
        return home / ".dsh" / "profiles" / "web" / "cordis.patch.yml"
    return None


def _claude_desktop_folder(base):
    """Claude Desktop keeps a separate folder, Claude-3p, when it runs on a third-party API (deploymentMode "3p"), and
    then reads its MCP servers from there, not from Claude/. Found on a real install: writing Claude/ showed nothing."""
    third = base / "Claude-3p"
    try:
        data = json.loads((third / "claude_desktop_config.json").read_text(encoding="utf-8").lstrip("\ufeff"))
    except (OSError, ValueError, RecursionError):
        return base / "Claude"
    return third if isinstance(data, dict) and data.get("deploymentMode") == "3p" else base / "Claude"


def _app_installed(*names):
    return any((APPLICATIONS / name).is_dir() for name in names)


def detected(client):
    home = Path.home()
    if client == "claude_desktop":
        if config_path(client).parent.is_dir():
            return True
        if _windows():
            return (_appdata("LOCALAPPDATA", "Local") / "AnthropicClaude").is_dir()
        return _app_installed("Claude.app")
    if client == "claude_code":
        return claude_cli() is not None or (home / ".claude").is_dir() or (home / ".claude.json").is_file()
    if client == "codex":
        return config_path(client).parent.is_dir() or _app_installed("Codex.app", "ChatGPT.app")
    if client == "antigravity":
        return (home / ".gemini" / "antigravity").is_dir() or _app_installed("Antigravity.app")
    if client == "dsh":
        return (home / ".dsh" / "profiles" / "web").is_dir()
    return False


# ----------------------------------------------------------------------------------------------------------------- files
def _read(path):
    """The file's text exactly as stored, or None when there is no file."""
    try:
        return path.read_bytes().decode("utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError):
        raise Unreadable()


def _write(path, text):
    """Back up, then replace atomically. A symlinked config (dotfiles) keeps its link."""
    path = Path(os.path.realpath(path))
    data = text.encode("utf-8")
    exists = path.is_file()
    if exists and path.read_bytes() == data:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = path.stat().st_mode & 0o7777 if exists else 0o600
    if exists:
        mcp_settings.backup(path)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".pagetide-tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _split_lines(text):
    return re.findall(r"[^\n]*\n|[^\n]+$", text)


def _split_bom(text):
    bom = "\ufeff" if text.startswith("\ufeff") else ""
    return bom, text[len(bom):]


def _edit_lines(body, eol):
    """The lines to edit, every one of them terminated."""
    lines = _split_lines(body)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += eol
    return lines


def _finish(bom, body, lines):
    """Put the file back together, keeping its BOM and whether it ended with a newline."""
    out = "".join(lines)
    if body and not body.endswith("\n"):
        out = re.sub(r"\r?\n\Z", "", out)
    return bom + out


# ------------------------------------------------------------------------- JSON (Claude Desktop, Antigravity)
def _json_load(path):
    text = _read(path)
    if text is None or not text.lstrip("\ufeff").strip():
        return {}
    try:
        data = json.loads(text.lstrip("\ufeff"))
    except (ValueError, RecursionError):
        raise Unreadable()
    if not isinstance(data, dict) or not isinstance(data.get("mcpServers", {}), dict):
        raise Unreadable()
    return data


def _json_status(client, command, args, env):
    entry = _json_load(config_path(client)).get("mcpServers", {}).get(mcp_settings.server_name())
    if entry is None:
        return "available"
    same = (isinstance(entry, dict) and entry.get("command") == command and entry.get("args", []) == list(args)
            and (not env or entry.get("env") == env) and not entry.get("disabled"))
    return "connected" if same else "outdated"


def _json_change(client, launch):
    """Set command, args and env in our entry (other keys stay), or remove the entry when launch is None."""
    path, name = config_path(client), mcp_settings.server_name()
    data = _json_load(path)
    servers = data.get("mcpServers", {})
    if launch is None:
        if name not in servers:
            return
        del servers[name]
        if not servers:
            del data["mcpServers"]
    else:
        command, args, env = launch
        old = servers.get(name)
        entry = dict(old) if isinstance(old, dict) else {}
        if entry.get("disabled"):
            del entry["disabled"]                       # pressing Connect asks for it to be on
        entry["command"], entry["args"] = command, list(args)
        if env:
            entry["env"] = dict(env)
        if entry == old:
            return
        servers[name] = entry
        data["mcpServers"] = servers
    _write(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


# -------------------------------------------------------------------------------------------------------- TOML (Codex)
_BARE_KEY = re.compile(r"[A-Za-z0-9_-]+")
_ESCAPES = {"b": "\b", "t": "\t", "n": "\n", "f": "\f", "r": "\r", '"': '"', "\\": "\\", "e": "\x1b"}


def _toml_string(s, i):
    """Parse the string that opens at s[i]. Returns (value, index after it)."""
    quote = s[i]
    multi = s.startswith(quote * 3, i)
    end = quote * 3 if multi else quote
    i += len(end)
    if multi:
        if s.startswith("\r\n", i):
            i += 2
        elif s.startswith("\n", i):
            i += 1
    out = []
    while i < len(s):
        if s.startswith(end, i):
            i += len(end)
            while multi and i < len(s) and s[i] == quote:      # up to two quotes may sit before the closing three
                out.append(quote)
                i += 1
            return "".join(out), i
        ch = s[i]
        if ch == "\n" and not multi:
            break
        if ch == "\\" and quote == '"':
            nxt = s[i + 1:i + 2]
            if nxt in _ESCAPES:
                out.append(_ESCAPES[nxt])
                i += 2
                continue
            if nxt in ("u", "U"):
                size = 4 if nxt == "u" else 8
                try:
                    out.append(chr(int(s[i + 2:i + 2 + size], 16)))
                except (ValueError, OverflowError):
                    raise Unreadable()
                i += 2 + size
                continue
            if multi and nxt in ("\n", "\r", " ", "\t"):       # line-ending backslash
                i += 1
                while i < len(s) and s[i] in " \t\r\n":
                    i += 1
                continue
            raise Unreadable()
        out.append(ch)
        i += 1
    raise Unreadable()


def _skip(s, i, newlines=True):
    while i < len(s):
        if s[i] in " \t" or (newlines and s[i] in "\r\n"):
            i += 1
        elif newlines and s[i] == "#":
            while i < len(s) and s[i] != "\n":
                i += 1
        else:
            break
    return i


def _toml_key(s, i):
    parts = []
    while True:
        i = _skip(s, i, False)
        if i < len(s) and s[i] in "\"'":
            part, i = _toml_string(s, i)
        else:
            match = _BARE_KEY.match(s, i)
            if not match:
                raise Unreadable()
            part, i = match.group(), match.end()
        parts.append(part)
        i = _skip(s, i, False)
        if i < len(s) and s[i] == ".":
            i += 1
            continue
        return tuple(parts), i


def _toml_value(s, i):
    """Enough of a TOML value parser to read back command, args and env."""
    i = _skip(s, i)
    if i >= len(s):
        raise Unreadable()
    if s[i] in "\"'":
        return _toml_string(s, i)
    if s[i] == "[":
        items, i = [], _skip(s, i + 1)
        while i < len(s) and s[i] != "]":
            item, i = _toml_value(s, i)
            items.append(item)
            i = _skip(s, i)
            if i < len(s) and s[i] == ",":
                i = _skip(s, i + 1)
        if i >= len(s):
            raise Unreadable()
        return items, i + 1
    if s[i] == "{":
        table, i = {}, _skip(s, i + 1)
        while i < len(s) and s[i] != "}":
            key, i = _toml_key(s, i)
            if s[i:i + 1] != "=":
                raise Unreadable()
            table[".".join(key)], i = _toml_value(s, i + 1)
            i = _skip(s, i)
            if i < len(s) and s[i] == ",":
                i = _skip(s, i + 1)
        if i >= len(s):
            raise Unreadable()
        return table, i + 1
    match = re.compile(r"[^,\]\}\r\n#]+").match(s, i)
    if not match:
        raise Unreadable()
    raw = match.group().strip()
    return {"true": True, "false": False}.get(raw, raw), match.end()


def _toml_scan_value(line, i, mode, depth):
    """Follow one line of a value: which multiline string is open and how deep the brackets are."""
    n = len(line)
    while i < n:
        if mode:
            if mode == '"""' and line[i] == "\\":
                i += 2
            elif line.startswith(mode, i):
                i += 3
                mode = None
            else:
                i += 1
            continue
        ch = line[i]
        if ch == "#":
            break
        if line.startswith('"""', i) or line.startswith("'''", i):
            mode = line[i:i + 3]
            i += 3
            continue
        if ch in "\"'":
            _, i = _toml_string(line, i)
            continue
        if ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
            if depth < 0:
                raise Unreadable()
        i += 1
    return mode, depth


def _toml_items(lines):
    """Top-level statements: {"kind": "header"|"pair", "start", "end" (inclusive), "path", "array", "value"}."""
    items, mode, depth, pair = [], None, 0, None
    for number, line in enumerate(lines):
        bare = line.rstrip("\r\n")
        if number == 0:
            bare = bare.lstrip("\ufeff")
        if pair is None:
            stripped = bare.lstrip(" \t")
            if not stripped or stripped.startswith("#"):
                continue
            if stripped.startswith("["):
                array = stripped.startswith("[[")
                path, i = _toml_key(stripped, 2 if array else 1)
                close = "]]" if array else "]"
                rest = stripped[i + len(close):].strip()
                if not stripped.startswith(close, i) or (rest and not rest.startswith("#")):
                    raise Unreadable()
                items.append({"kind": "header", "start": number, "end": number, "path": path, "array": array})
                continue
            path, i = _toml_key(stripped, 0)
            if stripped[i:i + 1] != "=":
                raise Unreadable()
            value = stripped[i + 1:]
            if not value.strip() or value.strip().startswith("#"):
                raise Unreadable()
            pair = {"kind": "pair", "start": number, "path": path, "value": value}
            mode, depth = _toml_scan_value(value, 0, None, 0)
        else:
            pair["value"] += "\n" + bare
            mode, depth = _toml_scan_value(bare, 0, mode, depth)
        if mode is None and depth == 0:
            pair["end"] = number
            items.append(pair)
            pair = None
    if pair is not None:
        raise Unreadable()
    return items


def _toml_ours(items):
    """(line ranges of our tables, their parsed values as {key path below [mcp_servers.<name>]: value})."""
    ours = ("mcp_servers", mcp_settings.server_name())
    ranges, values, table, inside = [], {}, (), False
    for item in items:
        if item["kind"] == "header":
            table, inside = item["path"], item["path"][:2] == ours
            if item["array"] and (inside or table == ours[:1]):
                raise Unreadable()
            if inside:
                ranges.append([item["start"], item["end"]])
            continue
        full = table + item["path"]
        if inside:
            ranges[-1][1] = item["end"]                 # comments and blanks after the last key stay with what follows
            value, _ = _toml_value(item["value"], 0)
            values[".".join(full[2:])] = value
        elif full[:2] == ours or full == ours[:1]:
            # Defined some other way (dotted or inline): adding our table would make the file invalid.
            raise Unreadable()
    return ranges, values


def _toml_load(path):
    bom, body = _split_bom(_read(path) or "")
    eol = "\r\n" if "\r\n" in body else "\n"
    lines = _edit_lines(body, eol)
    items = _toml_items(lines)
    ranges, values = _toml_ours(items)
    return bom, body, eol, lines, items, ranges, values


def _toml_pairs(command, args):
    return ["command = " + mcp_settings._toml_str(command),
            "args = [" + ", ".join(mcp_settings._toml_str(a) for a in args) + "]"]


def _toml_env(env):
    return ["[mcp_servers.%s.env]" % mcp_settings.server_name()] + [
        "%s = %s" % (k, mcp_settings._toml_str(v)) for k, v in env.items()]


def _toml_merge(lines, items, launch, eol):
    """Replace command, args and env in our existing tables; every other key and sub-table of them stays. An env of the
    person's own is left alone when we have none to set."""
    command, args, env = launch
    ours = ("mcp_servers", mcp_settings.server_name())
    drop, env_tables, table, current = set(), [], (), None
    header = last = first = None
    for item in items:
        if item["kind"] == "header":
            table, current = item["path"], None
            if table[:2] != ours:
                continue
            first = item["start"] if first is None else first
            if table == ours:
                header = last = item["end"]
            elif env and table[2] == "env":
                current = [item["start"], item["end"]]
                env_tables.append(current)
        elif current is not None:
            current[1] = item["end"]
        elif table == ours:
            key = item["path"][0]
            last = item["end"]
            off = key == "enabled" and _toml_value(item["value"], 0)[0] is False
            if key in ("command", "args") or (key == "env" and env) or off:
                drop.update(range(item["start"], item["end"] + 1))
    for start, end in env_tables:
        drop.update(range(start, end + 1))
        if start and not lines[start - 1].strip():
            drop.add(start - 1)
    pairs = [line + eol for line in _toml_pairs(command, args)]
    sub = [line + eol for line in _toml_env(env)] if env else []
    before, after = {}, {}
    if header is None:                                  # only sub-tables exist: the main table goes in front of them
        main = ["[%s]%s" % (".".join(ours), eol)] + pairs
        before[first] = main + ([eol] + sub if sub else []) + [eol]
    else:
        after[header] = list(pairs)
        if sub:
            after.setdefault(last, []).extend([eol] + sub)
    out = []
    for number, line in enumerate(lines):
        out += before.get(number, [])
        if number not in drop:
            out.append(line)
        out += after.get(number, [])
    return out


def _codex_status(command, args, env):
    ranges, values = _toml_load(config_path("codex"))[5:]
    if not ranges:
        return "available"
    found = dict(values.get("env") or {}) if isinstance(values.get("env"), dict) else {}
    found.update({k[4:]: v for k, v in values.items() if k.startswith("env.")})
    same = (values.get("command") == command and values.get("args", []) == list(args) and (not env or found == env)
            and values.get("enabled", True) is not False)
    return "connected" if same else "outdated"


def _replace_ranges(lines, ranges, block, eol):
    """Drop the given inclusive line ranges and put `block` where the first one was (or at the end). Appending adds one
    blank line before the block, and removing a block at the end takes one away, so connect then disconnect is a no-op
    and the person's own blank lines stay."""
    out, at, previous = [], None, 0
    merged = []
    for start, end in ranges:
        if merged and not any(line.strip() for line in lines[merged[-1][1] + 1:start]):
            merged[-1][1] = end                         # the blank lines between our own tables go with them
        else:
            merged.append([start, end])
    for start, end in merged:
        out += lines[previous:start]
        if at is None:
            at = len(out)
        previous = end + 1
    out += lines[previous:]
    if block is None:
        if at is not None and at >= len(out) and at > 0 and not out[at - 1].strip():
            del out[at - 1]
        return out
    if at is None:
        return out + ([eol] if out else []) + block
    out[at:at] = block
    return out


def _codex_change(launch):
    path = config_path("codex")
    bom, body, eol, lines, items, ranges, _ = _toml_load(path)
    if launch is None:
        if not ranges:
            return
        out = _replace_ranges(lines, ranges, None, eol)
    elif ranges:
        out = _toml_merge(lines, items, launch, eol)
    else:
        command, args, env = launch
        block = ["[mcp_servers.%s]" % mcp_settings.server_name()] + _toml_pairs(command, args)
        block += [""] + _toml_env(env) if env else []
        out = _replace_ranges(lines, [], [line + eol for line in block], eol)
    _write(path, _finish(bom, body, out))


# ----------------------------------------------------------------------------------------------------------- YAML (DSH)
def _dsh_marks():
    name = mcp_settings.server_name()
    return "# >>> %s (managed by PageTide)" % name, "# <<< %s" % name


def _dsh_load():
    """(bom, body, eol, lines, marked block range or None, range of a hand-added item of ours or None, file is `[]`)."""
    bom, body = _split_bom(_read(config_path("dsh")) or "")
    eol = "\r\n" if "\r\n" in body else "\n"
    lines = _edit_lines(body, eol)
    bare = [line.rstrip("\r\n") for line in lines]
    begin_mark, end_mark = _dsh_marks()
    begins = [i for i, line in enumerate(bare) if line.strip() == begin_mark]
    ends = [i for i, line in enumerate(bare) if line.strip() == end_mark]
    block = None
    if begins or ends:
        if len(begins) != 1 or len(ends) != 1 or ends[0] < begins[0]:
            raise Unreadable()
        block = (begins[0], ends[0])
    content = [(i, line) for i, line in enumerate(bare) if line.strip() and not line.lstrip().startswith("#")]
    rows_only = [line for _, line in content if line not in ("---", "...")]
    if rows_only and rows_only[0][0].isspace():
        raise Unreadable()                              # content that belongs to no top-level item
    top = [(i, line) for i, line in content if not line[0].isspace() and line not in ("---", "...")]
    empty_list = [line.strip() for line in rows_only] == ["[]"]
    # Anything but a block list at the top level cannot safely take one more item.
    if not empty_list and any(not (line == "-" or line.startswith("- ")) for _, line in top):
        raise Unreadable()
    ident = r"\s*(-\s+)?id:\s*['\"]?mcp-" + re.escape(mcp_settings.server_name()) + r"['\"]?\s*(#|$)"
    manual = None
    for index, (start, _) in enumerate(top):
        stop = top[index + 1][0] if index + 1 < len(top) else len(lines)
        body_rows = [(i, line) for i, line in content if start <= i < stop]
        if block and block[0] <= start <= block[1]:
            continue
        if any(re.match(ident, line) for _, line in body_rows):
            rows = [line for _, line in body_rows if re.match(r"\s*-\s+id:", line)]
            if manual or bare[start].strip() != "- insert:" or len(rows) != 1:
                raise Unreadable()                      # not the shape we hand out: leave it to the person
            manual = (start, body_rows[-1][0])
    return bom, body, eol, lines, block, manual, empty_list


def _dsh_snippet(command, args, env):
    return mcp_settings.snippets(command, args, env)["dsh"].rstrip("\n").split("\n")


def _dsh_status(command, args, env):
    lines, block, manual = _dsh_load()[3:6]
    if not block and not manual:
        return "available"
    if block and manual:
        return "outdated"
    start, end = (block[0] + 1, block[1] - 1) if block else manual
    found = [line.rstrip() for line in lines[start:end + 1] if line.strip()]
    return "connected" if found == _dsh_snippet(command, args, env) else "outdated"


def _dsh_change(launch):
    path = config_path("dsh")
    bom, body, eol, lines, block, manual, empty_list = _dsh_load()
    ranges = sorted(r for r in (block, manual) if r)
    if launch is None and not ranges:
        return
    new = None
    if launch is not None:
        begin_mark, end_mark = _dsh_marks()
        new = [line + eol for line in [begin_mark] + _dsh_snippet(*launch) + [end_mark]]
        if empty_list and not ranges:
            lines = [line for line in lines if line.strip() != "[]"]
    out = _replace_ranges(lines, ranges, new, eol)
    if launch is None and not any(l.strip() and not l.lstrip().startswith("#") for l in out):
        out.append("[]" + eol)
    _write(path, _finish(bom, body, out))


# ------------------------------------------------------------------------------------------------- Claude Code (its CLI)
def claude_cli():
    """The `claude` program, without relying on PATH (a desktop app gets a minimal one)."""
    found = shutil.which("claude")
    if found:
        return found
    home = Path.home()
    if _windows():
        npm = _appdata("APPDATA", "Roaming") / "npm"
        candidates = [home / ".local" / "bin" / "claude.exe", npm / "claude.cmd", npm / "claude.exe"]
    else:
        candidates = [home / ".local" / "bin" / "claude"] + [d / "claude" for d in SYSTEM_BIN_DIRS] + [
            home / ".claude" / "local" / "claude"]
    for path in candidates:
        if path.is_file() and os.access(str(path), os.X_OK):
            return str(path)
    return None


def _cli_refuses(cli, arguments):
    """cmd.exe would reinterpret these characters: such a call is left to the manual command."""
    return cli.lower().endswith((".cmd", ".bat")) and any(set(a) & set('&|<>^%!"\r\n') for a in arguments)


def _run_claude(cli, arguments):
    """(exit code, output). Never a shell; a failure to run at all is exit code None."""
    if _cli_refuses(cli, arguments):
        return None, ""
    env = dict(os.environ)
    # An npm-installed claude is a node script: give it the usual places to find node.
    env["PATH"] = os.pathsep.join([str(Path(cli).parent), env.get("PATH", "")] + [str(d) for d in SYSTEM_BIN_DIRS])
    try:
        done = subprocess.run([cli] + list(arguments), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=CLI_TIMEOUT, env=env, cwd=str(Path.home()),
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return None, ""
    return done.returncode, done.stdout.decode("utf-8", "replace")


def _claude_get(cli):
    return _run_claude(cli, ["mcp", "get", mcp_settings.server_name()])


def _claude_status(cli, command, args, env):
    code, out = _claude_get(cli)
    if code != 0:
        return "available"
    lines = [line.strip() for line in out.splitlines()]
    same = ("Command: " + command) in lines and ("Args: " + " ".join(args)).strip() in lines and all(
        ("%s=%s" % item) in lines for item in env.items())
    return "connected" if same else "outdated"


def claude_add_arguments(command, args, env):
    """`--env` takes several values, so another option has to follow it before the server name."""
    flags = []
    for key, value in env.items():
        flags += ["-e", "%s=%s" % (key, value)]
    if flags:
        flags += ["--transport", "stdio"]
    return ["mcp", "add", "--scope", "user"] + flags + [mcp_settings.server_name(), "--", command] + list(args)


def _claude_entry(out):
    """(command, args, env) of a user-scope stdio entry as `mcp get` prints it, or None when it cannot be put back.
    Arguments are printed joined by spaces; `--data` is last in every entry of ours, so its folder stays whole."""
    fields, env, in_env = {}, {}, False
    for line in out.splitlines():
        text = line.strip()
        if in_env:
            key, sep, value = line[4:].partition("=")
            if line.startswith("    ") and sep:
                env[key] = value
                continue
            in_env = False
        if text == "Environment:":
            in_env = True
        else:
            key, sep, value = text.partition(":")
            if sep:
                fields[key] = value[1:]
    if (not fields.get("Command") or fields.get("Type") != "stdio" or not fields.get("Scope", "").startswith("User")
            or "Args" not in fields):
        return None
    head, sep, tail = (" " + fields["Args"]).partition(" --data ")
    return fields["Command"], head.split() + (["--data", tail] if sep else []), env


def _claude_connect(cli, launch):
    """(ok, lost). `add` refuses an existing name, so the old entry is removed first, but only once the new call is
    known to be acceptable and the old one has been read and can be added back. `lost`: it could not be."""
    add = claude_add_arguments(*launch)
    if _cli_refuses(cli, add):
        return False, False
    code, out = _claude_get(cli)
    if code is None:
        return False, False                             # unknown what is there: change nothing
    if code != 0:
        return _run_claude(cli, add)[0] == 0, False
    old = _claude_entry(out)
    if old is None or _cli_refuses(cli, claude_add_arguments(*old)):
        return False, False
    _run_claude(cli, ["mcp", "remove", "--scope", "user", mcp_settings.server_name()])
    if _run_claude(cli, add)[0] == 0:
        return True, False
    restored = _run_claude(cli, claude_add_arguments(*old))[0] == 0
    return False, not restored and _claude_get(cli)[0] != 0


# ----------------------------------------------------------------------------------------------------------------- public
def _info(client, data_dir):
    name, experimental = next((c[1], c[3]) for c in CLIENTS if c[0] == client)
    command, args, env = mcp_settings.launch(data_dir)
    path = config_path(client)
    if client == "claude_code":
        path = claude_cli()
    if not detected(client):
        status = "not_installed"
    elif client == "claude_code":
        status = "cli_missing" if path is None else _claude_status(path, command, args, env)
    else:
        try:
            if client == "codex":
                status = _codex_status(command, args, env)
            elif client == "dsh":
                status = _dsh_status(command, args, env)
            else:
                status = _json_status(client, command, args, env)
        except (Unreadable, ValueError, RecursionError):
            status = "config_unreadable"
    info = {"id": client, "name": name, "status": status, "path": None if path is None else str(path),
            "experimental": experimental}
    if _translocated() and status != "not_installed":
        info["notice"] = TRANSLOCATED
    return info


def clients(data_dir):
    return [_info(client, data_dir) for client in CLIENT_IDS]


def _install_skill(target):
    """The bundled Skill, replacing an edited one only after it was backed up."""
    if target is None:
        return "none"                                   # Claude Desktop has no Skill folder
    try:
        status = mcp_settings.install_skill(target)
        if status == "conflict":
            status = mcp_settings.install_skill(target, overwrite=True)
            status = "backed_up" if status == "installed" else status
    except OSError:
        return "failed"
    return status


def _remove_skill(client, target, data_dir):
    """Remove the Skill only while it is exactly ours and no other connected assistant reads the same folder."""
    path, source = mcp_settings.skill_paths()[target], mcp_settings.bundled_skill()
    if not (path.is_file() and source.is_file() and path.read_bytes() == source.read_bytes()):
        return "skipped"
    if any(c[2] == target and c[0] != client and _info(c[0], data_dir)["status"] in ("connected", "outdated")
           for c in CLIENTS):
        return "skipped"
    path.unlink()
    return "removed"


def connect(client, data_dir, with_skill=True):
    """{"ok", "client": info, "skill": installed|unchanged|backed_up|missing|failed|none|skipped, "lost", "error"?}.
    `lost`: Claude Code's previous entry was removed and could not be added back."""
    with _LOCK:
        info = _info(client, data_dir)
        refused = {"ok": False, "client": info, "skill": "skipped", "lost": False}
        if info["status"] in ("not_installed", "cli_missing", "config_unreadable"):
            return refused
        if _translocated():
            return dict(refused, error=TRANSLOCATED)
        launch = mcp_settings.launch(data_dir)
        ok, lost, skill = True, False, "skipped"
        try:
            if client in ("claude_code", "codex") and info["status"] == "connected":
                pass                                    # identical already: nothing to rewrite
            elif client == "claude_code":
                ok, lost = _claude_connect(claude_cli(), launch)
            elif client == "codex":
                _codex_change(launch)
            elif client == "dsh":
                _dsh_change(launch)
            else:
                _json_change(client, launch)
        except Unreadable:
            return dict(refused, client=dict(info, status="config_unreadable"))
        after = _info(client, data_dir)
        ok = ok or after["status"] == "connected"      # a CLI that timed out may still have done it
        if ok and with_skill:
            skill = _install_skill(next(c[2] for c in CLIENTS if c[0] == client))
        return {"ok": ok, "client": after, "skill": skill, "lost": lost and not ok}


def disconnect(client, data_dir, remove_skill=False):
    with _LOCK:
        info = _info(client, data_dir)
        if info["status"] in ("not_installed", "cli_missing", "config_unreadable"):
            return {"ok": False, "client": info, "skill": "skipped"}
        try:
            if client == "claude_code":
                code = _run_claude(claude_cli(), ["mcp", "remove", "--scope", "user", mcp_settings.server_name()])[0]
                ok = code == 0 or info["status"] == "available"
            elif client == "codex":
                _codex_change(None)
                ok = True
            elif client == "dsh":
                _dsh_change(None)
                ok = True
            else:
                _json_change(client, None)
                ok = True
        except Unreadable:
            return {"ok": False, "client": dict(info, status="config_unreadable"), "skill": "skipped"}
        skill = "skipped"
        target = next(c[2] for c in CLIENTS if c[0] == client)
        if ok and remove_skill and target:
            skill = _remove_skill(client, target, data_dir)
        return {"ok": ok, "client": _info(client, data_dir), "skill": skill}
