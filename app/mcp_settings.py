"""Settings-page support for the read-only MCP interface (ADR 0048): the connection snippets for each assistant and
the optional install of the bundled Agent Skill. Nothing here touches the library except the one `mcp_enabled` row."""
import json
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

from . import platform_compat

SETTING = "mcp_enabled"
SKILL_TARGETS = {"claude_code": (".claude", "skills", "pagetide"), "agents": (".agents", "skills", "pagetide")}
BACKUPS_KEPT = 3


def server_name(environ=None):
    """The name of our entry in every assistant's configuration. A development build uses its own, so that connecting it
    never replaces the release app's entry. (The Skill folder is `pagetide` for both.)"""
    return "pagetide-dev" if platform_compat.is_dev_channel(environ) else "pagetide"


URL_SCHEMES = ("pagetide", "pagetide-dev")


def url_scheme(executable=None, frozen=None):
    """The link scheme of the build this program belongs to (ADR 0049). The desktop bundle puts a `url-scheme` file next to
    the packaged backend, chosen by the same configuration that registers the scheme with the system; an assistant starts
    the backend without the shell's environment, so nothing else would tell the two builds apart. A source run or a bundle
    without the file is a development build."""
    if getattr(sys, "frozen", False) if frozen is None else frozen:
        try:
            found = (Path(executable or sys.executable).parent / "url-scheme").read_text(encoding="ascii").strip()
        except (OSError, UnicodeError):
            found = ""
        if found in URL_SCHEMES:
            return found
    return "pagetide-dev"


def backup(path):
    """Copy next to the original; several in one second get -01, -02 so that names still sort by age."""
    prefix = path.name + ".pagetide-backup-"
    shape = re.compile(re.escape(prefix) + r"(\d{14})(?:-(\d+))?")
    old = sorted((m.group(1), int(m.group(2) or 0), p) for p in path.parent.iterdir()
                 for m in [shape.fullmatch(p.name)] if m)
    stamp, number = time.strftime("%Y%m%d%H%M%S"), 0
    if old and old[-1][0] >= stamp:
        stamp, number = old[-1][0], old[-1][1] + 1
    dest = path.with_name(prefix + stamp + ("-%02d" % number if number else ""))
    shutil.copy2(path, dest)
    for _, _, extra in (old + [(stamp, number, dest)])[:-BACKUPS_KEPT]:
        extra.unlink()


def repo_root():
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))


def bundled_skill():
    return repo_root() / "app" / "agent_skill" / "pagetide" / "SKILL.md"


def launch(data_dir, environ=None):
    """(command, args, env) that start the MCP server on this data directory: the one definition behind both the
    one-click connect and the manual snippets.

    The packaged server finds the default and a moved library by itself, so `--data` is added only when it could not:
    PAGETIDE_DATA chose the folder, or this is a development build (the shell sets PAGETIDE_CHANNEL=dev, an assistant
    starting the binary does not, and would read the library in daily use)."""
    environ = os.environ if environ is None else environ
    if getattr(sys, "frozen", False):
        pin = environ.get("PAGETIDE_DATA_SOURCE") == "env" or platform_compat.is_dev_channel(environ)
        return sys.executable, ["--mcp"] + (["--data", str(data_dir)] if pin else []), {}
    root = str(Path(__file__).resolve().parents[1])
    return sys.executable, ["-m", "app.mcp_server", "--data", str(data_dir)], {"PYTHONPATH": root}


def _posix_quote(text):
    import shlex
    return shlex.quote(text)


def _ps_quote(text):
    return "'" + text.replace("'", "''") + "'"


def _toml_str(text):
    out = ['"']
    for ch in text:
        if ch == "\\": out.append("\\\\")
        elif ch == '"': out.append('\\"')
        elif ch == "\n": out.append("\\n")
        elif ch == "\r": out.append("\\r")
        elif ch == "\t": out.append("\\t")
        elif ord(ch) < 0x20 or ord(ch) == 0x7F: out.append("\\u%04x" % ord(ch))
        else: out.append(ch)
    out.append('"')
    return "".join(out)


def _yaml_str(text):
    return json.dumps(text, ensure_ascii=False)     # a JSON string is a valid YAML double-quoted scalar


def snippets(command, args, env, windows=None):
    name = server_name()
    windows = (os.name == "nt") if windows is None else windows
    q = _ps_quote if windows else _posix_quote
    parts = ["claude", "mcp", "add", "--scope", "user"]
    flags = ["--env " + q(f"{k}={v}") for k, v in env.items()]
    if flags:
        flags.append("--transport stdio")     # --env takes several values: without this it would swallow the name
    shell = " ".join(parts + flags + [name, "--", q(command)] + [q(a) for a in args])
    toml = [f"[mcp_servers.{name}]", f"command = {_toml_str(command)}",
            "args = [" + ", ".join(_toml_str(a) for a in args) + "]"]
    if env:
        toml.append("env = { " + ", ".join(f"{k} = {_toml_str(v)}" for k, v in env.items()) + " }")
    entry = {"command": command, "args": list(args)}
    if env:
        entry["env"] = dict(env)
    antigravity = json.dumps({"mcpServers": {name: entry}}, indent=2, ensure_ascii=False)
    # A new row in a DSH patch file must sit inside an `insert` list (a bare `- id:` only overrides an existing row);
    # format checked against the bundled README of @deepseek-ai/dsh-mcp-client and the dsh-base / dsh-headless patches.
    dsh = ["- insert:", f"    - id: mcp-{name}", "      name: '@deepseek-ai/dsh-mcp-client'", "      config:",
           f"        serverName: {name}", "        transport: stdio", f"        command: {_yaml_str(command)}",
           "        args: [" + ", ".join(_yaml_str(a) for a in args) + "]"]
    if env:
        dsh.append("        env: {" + ", ".join(f"{k}: {_yaml_str(v)}" for k, v in env.items()) + "}")
    return {"claude_code": shell, "codex": "\n".join(toml) + "\n", "antigravity": antigravity, "dsh": "\n".join(dsh) + "\n"}


def skill_paths():
    home = Path.home()
    return {name: home.joinpath(*parts, "SKILL.md") for name, parts in SKILL_TARGETS.items()}


def skill_state():
    source = bundled_skill()
    paths, installed = skill_paths(), {}
    for name, path in paths.items():
        installed[name] = path.is_file()
    return {"installed": installed, "paths": {k: str(v) for k, v in paths.items()}, "available": source.is_file()}


def install_skill(target, overwrite=False):
    """Copy the bundled SKILL.md. Returns 'installed', 'unchanged', 'conflict', 'missing' or 'bad_target'. A different
    file is replaced only with `overwrite`, and is first copied to SKILL.md.pagetide-backup-<time> beside it."""
    if target not in SKILL_TARGETS:
        return "bad_target"
    source, dest = bundled_skill(), skill_paths()[target]
    if not source.is_file():
        return "missing"
    data = source.read_bytes()
    mode = 0o644
    if dest.is_file():
        if dest.read_bytes() == data:
            return "unchanged"
        if not overwrite:
            return "conflict"
        mode = dest.stat().st_mode & 0o7777
        backup(dest)
    real = Path(os.path.realpath(dest))     # a symlinked SKILL.md (dotfiles) keeps its link
    real.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=real.name + ".", suffix=".pagetide-tmp", dir=str(real.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, real)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return "installed"


def state(data_dir, enabled):
    command, args, env = launch(data_dir)
    return {"enabled": bool(enabled), "command": command, "args": args, "env": env, "data_dir": str(data_dir),
            "from_source": not getattr(sys, "frozen", False), "snippets": snippets(command, args, env),
            "skill": skill_state()}
