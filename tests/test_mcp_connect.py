"""One-click connect (ADR 0048): every target in a temporary HOME, the Claude CLI faked, then the server routes."""
import json
import os
import shutil
import stat
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from app import demo, mcp_connect, mcp_settings, server

try:
    import tomllib
except ImportError:  # Python < 3.11
    tomllib = None

ROOT = Path(__file__).resolve().parents[1]
ODD = "/Users/x/My \"Library\" it's\\here/Page Tide"
FILES = ("claude_desktop", "codex", "antigravity", "dsh")

# A stand-in for `claude`: logs its argv as one JSON line and keeps the single server in a state file.
FAKE_CLAUDE = """#!%s
import json, os, sys
home = os.environ["HOME"]
with open(os.path.join(home, "claude.log"), "a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
state = os.path.join(home, "claude.state")
entries = json.load(open(state)) if os.path.exists(state) else {}
def save():
    json.dump(entries, open(state, "w"))
verb = sys.argv[2]
if verb == "add":
    if os.path.exists(os.path.join(home, "claude.fail")):
        sys.exit(1)
    if os.path.exists(os.path.join(home, "claude.fail_once")):
        os.remove(os.path.join(home, "claude.fail_once"))
        sys.exit(1)
    cut = sys.argv.index("--")
    name, rest = sys.argv[cut - 1], sys.argv[cut + 1:]
    if name in entries:
        print("MCP server " + name + " already exists in user config")
        sys.exit(1)
    env = [sys.argv[i + 1] for i, a in enumerate(sys.argv[:cut]) if a == "-e"]
    entries[name] = {"command": rest[0], "args": rest[1:], "env": env}
    save()
    sys.exit(0)
name = sys.argv[-1]
if name not in entries:
    print("No MCP server found with name: " + name)
    sys.exit(1)
if verb == "remove":
    del entries[name]
    save()
else:
    entry = entries[name]
    print(name + ":\\n  Scope: User config (available in all your projects)\\n  Type: " + entry.get("type", "stdio"))
    print("  Command: " + entry["command"])
    print("  Args: " + " ".join(entry["args"]))
    print("  Environment:")
    for item in entry["env"]:
        print("    " + item)
    print("\\nTo remove this server, run: claude mcp remove " + name + " -s user")
""" % sys.executable


class Sandbox(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name).resolve()
        self.base, self.data, self.home = base, base / "data dir", base / "home"
        self.data.mkdir()
        self.home.mkdir()
        (base / "Applications").mkdir()
        env = {"HOME": str(self.home), "USERPROFILE": str(self.home), "APPDATA": str(self.home / "AppData" / "Roaming"),
               "LOCALAPPDATA": str(self.home / "AppData" / "Local"), "CODEX_HOME": "", "PATH": str(base / "nothing"),
               "PAGETIDE_DATA": str(self.data), "PAGETIDE_DATA_SOURCE": "", "PAGETIDE_CHANNEL": ""}
        for patch in (mock.patch.dict(os.environ, env), mock.patch.object(Path, "home", return_value=self.home),
                      mock.patch.object(mcp_connect, "APPLICATIONS", base / "Applications"),
                      mock.patch.object(mcp_connect, "SYSTEM_BIN_DIRS", (base / "sysbin",))):
            patch.start()
            self.addCleanup(patch.stop)

    def path(self, client):
        path = mcp_connect.config_path(client)
        self.assertTrue(str(path).startswith(str(self.home)), path)    # never outside the temporary HOME
        return path

    def put(self, client, text):
        path = self.path(client)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        return path

    def detect(self, client):
        folder = {"claude_desktop": self.path("claude_desktop").parent, "codex": self.home / ".codex",
                  "antigravity": self.home / ".gemini" / "antigravity", "dsh": self.home / ".dsh" / "profiles" / "web"}
        folder[client].mkdir(parents=True, exist_ok=True)

    def status(self, client):
        return next(c for c in mcp_connect.clients(self.data) if c["id"] == client)["status"]

    def connect(self, client, **kw):
        return mcp_connect.connect(client, self.data, **kw)

    def backups(self, client):
        path = self.path(client)
        return sorted(path.parent.glob(path.name + ".pagetide-backup-*"))

    def install_fake_claude(self):
        cli = self.home / ".local" / "bin" / "claude"
        cli.parent.mkdir(parents=True, exist_ok=True)
        cli.write_text(FAKE_CLAUDE)
        cli.chmod(0o755)
        return cli


class FileTargetTests(Sandbox):
    def test_nothing_installed(self):
        self.assertEqual([c["status"] for c in mcp_connect.clients(self.data)], ["not_installed"] * 5)
        for client in mcp_connect.CLIENT_IDS:
            self.assertFalse(self.connect(client)["ok"])
        self.assertEqual(list(self.home.iterdir()), [])

    @unittest.skipIf(os.name == "nt", "detection by /Applications is macOS only")
    def test_detection_by_installed_application(self):
        for name in ("Claude.app", "ChatGPT.app", "Antigravity.app"):
            (self.base / "Applications" / name).mkdir()
        for client in ("claude_desktop", "codex", "antigravity"):
            self.assertEqual(self.status(client), "available")

    def test_connect_disconnect_cycle_for_every_file_target(self):
        originals = {
            "claude_desktop": '{\n  "preferences": {\n    "theme": "深色"\n  }\n}\n',
            "codex": '# mine\nmodel = "x"\n\n[mcp_servers.other]\ncommand = "o" # keep\nargs = [\n  "[mcp_servers.pagetide]",\n]\n\n[profiles.a]\nnote = """\n[mcp_servers.pagetide]\n"""\n',
            "antigravity": '{\n  "mcpServers": {\n    "other": {\n      "command": "o"\n    }\n  }\n}\n',
            "dsh": "# my rows\n- id: something\n  disabled: true\n- insert:\n    - id: mcp-other\n      name: 'x'\n",
        }
        for client, original in originals.items():
            with self.subTest(client=client):
                self.detect(client)
                path = self.put(client, original)
                path.chmod(0o640)
                self.assertEqual(self.status(client), "available")
                result = self.connect(client)
                self.assertTrue(result["ok"], result)
                self.assertEqual(result["client"]["status"], "connected")
                self.assertEqual(result["client"]["path"], str(path))
                if os.name != "nt":                         # Windows has no POSIX modes
                    self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o640)
                self.assertEqual([b.read_text() for b in self.backups(client)], [original])
                written = path.read_bytes()
                self.assertIn(b"pagetide", written)
                self.assertTrue(self.connect(client)["ok"])                    # idempotent: no write, no new backup
                self.assertEqual(path.read_bytes(), written)
                self.assertEqual(len(self.backups(client)), 1)
                self.assertTrue(mcp_connect.disconnect(client, self.data)["ok"])
                self.assertEqual(path.read_text(), original)
                self.assertEqual(self.status(client), "available")
                self.assertEqual(len(self.backups(client)), 2)
                self.assertEqual(list(path.parent.glob("*.pagetide-tmp")), [])

    @unittest.skipIf(sys.platform.startswith("win"), "macOS folder layout")
    def test_claude_desktop_third_party_mode_uses_its_own_folder(self):
        """Found on a real install: Claude Desktop on a third-party API (deploymentMode "3p") reads Claude-3p/, so an entry
        in Claude/ never showed up. A 1P install, or a Claude-3p folder in another mode, still uses Claude/."""
        support = self.home / "Library" / "Application Support"
        (support / "Claude").mkdir(parents=True)
        (support / "Claude" / "claude_desktop_config.json").write_text('{"preferences": {}}')
        self.assertEqual(self.path("claude_desktop").parent.name, "Claude")
        third = support / "Claude-3p"
        third.mkdir()
        (third / "claude_desktop_config.json").write_text('{"deploymentMode": "1p", "preferences": {}}')
        self.assertEqual(self.path("claude_desktop").parent.name, "Claude")
        (third / "claude_desktop_config.json").write_text('{"deploymentMode": "3p", "preferences": {"x": 1}}')
        self.assertEqual(self.path("claude_desktop").parent, third)
        self.assertTrue(self.connect("claude_desktop")["ok"])
        written = json.loads((third / "claude_desktop_config.json").read_text())
        self.assertEqual((written["deploymentMode"], written["preferences"]), ("3p", {"x": 1}))
        self.assertIn("pagetide", written["mcpServers"])
        self.assertEqual(json.loads((support / "Claude" / "claude_desktop_config.json").read_text()), {"preferences": {}})
        self.assertEqual(self.status("claude_desktop"), "connected")

    def test_written_content(self):
        command, args, env = mcp_settings.launch(self.data)
        self.assertEqual(args[-2:], ["--data", str(self.data)])
        for client in FILES:
            self.detect(client)
        self.put("claude_desktop", '{"preferences": {"a": 1}}')
        for client in FILES:
            self.assertTrue(self.connect(client)["ok"])
        desktop = json.loads(self.path("claude_desktop").read_text())
        self.assertEqual(desktop["preferences"], {"a": 1})
        entry = {"command": command, "args": args, "env": env}
        self.assertEqual(desktop["mcpServers"]["pagetide"], entry)
        self.assertEqual(json.loads(self.path("antigravity").read_text()), {"mcpServers": {"pagetide": entry}})
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(self.path("antigravity").stat().st_mode), 0o600)
        dsh = self.path("dsh").read_text()
        self.assertEqual(dsh, "# >>> pagetide (managed by PageTide)\n" + mcp_settings.snippets(command, args, env)["dsh"]
                         + "# <<< pagetide\n")
        codex = self.path("codex").read_text()
        self.assertTrue(codex.startswith("[mcp_servers.pagetide]\ncommand = "))
        self.assertIn("\n[mcp_servers.pagetide.env]\nPYTHONPATH = ", codex)

    @unittest.skipUnless(tomllib, "tomllib needs Python 3.11")
    def test_toml_round_trips_odd_paths(self):
        self.detect("codex")
        self.put("codex", '[mcp_servers.other]\ncommand = "o"\n')
        for command, args, env in ((ODD, ["--mcp", "--data", ODD], {"PYTHONPATH": ODD}),
                                   ("C:\\Program Files\\PageTide\\pagetide-server.exe", ["--mcp", "a\tb\x7f"], {})):
            self.put("codex", '[mcp_servers.other]\ncommand = "o"\n')      # an env of the person's own would stay
            with mock.patch.object(mcp_settings, "launch", return_value=(command, args, env)):
                self.assertTrue(self.connect("codex", with_skill=False)["ok"])
                self.assertEqual(self.status("codex"), "connected")
            tables = tomllib.loads(self.path("codex").read_text())["mcp_servers"]
            self.assertEqual(tables["other"], {"command": "o"})
            self.assertEqual((tables["pagetide"]["command"], tables["pagetide"]["args"], tables["pagetide"].get("env", {})),
                             (command, args, env))

    def test_codex_replaces_table_and_sub_tables_and_reads_a_reformatted_one(self):
        self.detect("codex")
        command, args, env = mcp_settings.launch(self.data)
        self.put("codex", '[ mcp_servers."pagetide" ]\ncommand = "old"\n\n[mcp_servers.pagetide.tools.x]\n'
                          'approval_mode = "approve"\n\n# about b\n[b]\nk = 1\n\n[mcp_servers.pagetide.env]\nA = "1"\n'
                          '[mcp_servers.pagetidex]\ncommand = "stays"\n')
        self.assertEqual(self.status("codex"), "outdated")
        self.assertTrue(self.connect("codex", with_skill=False)["ok"])
        text = self.path("codex").read_text()
        for gone in ('"old"', 'A = "1"'):
            self.assertNotIn(gone, text)
        self.assertIn("# about b\n[b]\nk = 1\n", text)
        self.assertIn('[mcp_servers.pagetide.tools.x]\napproval_mode = "approve"\n', text)
        self.assertIn('[mcp_servers.pagetidex]\ncommand = "stays"\n', text)
        self.assertEqual(text.count("command = "), 2)          # ours, once, and pagetidex's
        self.assertTrue(text.startswith('[ mcp_servers."pagetide" ]\ncommand = '))   # the header stays as written
        # the same entry as another program might rewrite it: literal strings, a multi-line array, an inline env
        self.put("codex", "[mcp_servers.pagetide]\ncommand = '%s'\nargs = [\n  %s,  # c\n]\nenv = { PYTHONPATH = '%s' }\n"
                 % (command, ",\n  ".join("'%s'" % a for a in args), env["PYTHONPATH"]))
        self.assertEqual(self.status("codex"), "connected")

    def test_codex_keeps_crlf(self):
        self.detect("codex")
        original = 'model = "x"\r\n\r\n[a]\r\nk = 1\r\n'
        path = self.put("codex", original)
        self.connect("codex", with_skill=False)
        self.assertNotIn(b"\n", path.read_bytes().replace(b"\r\n", b""))
        mcp_connect.disconnect("codex", self.data)
        self.assertEqual(path.read_bytes().decode(), original)

    def test_codex_home_is_honoured(self):
        custom = self.home / "elsewhere"
        custom.mkdir()
        with mock.patch.dict(os.environ, {"CODEX_HOME": str(custom)}):
            self.assertTrue(self.connect("codex", with_skill=False)["ok"])
        self.assertTrue((custom / "config.toml").is_file())

    def test_unreadable_files_are_refused_untouched(self):
        cases = [("claude_desktop", "{not json"), ("claude_desktop", "[1]"), ("claude_desktop", '{"mcpServers": []}'),
                 ("antigravity", '{// comment\n}'), ("codex", '[a\nk = 1\n'), ("codex", 'k = """open\n'),
                 ("codex", "args = [\n"), ("codex", "just words\n"),
                 ("codex", '[mcp_servers]\npagetide = { command = "x" }\n'), ("codex", 'mcp_servers.pagetide.command = "x"\n'),
                 ("codex", "mcp_servers = {}\n"), ("dsh", "key: value\n"), ("dsh", "[{id: a}]\n"),
                 ("dsh", "# >>> pagetide (managed by PageTide)\n- id: a\n"),
                 ("dsh", "- insert:\n    - id: mcp-pagetide\n    - id: other\n")]
        for client, text in cases:
            with self.subTest(client=client, text=text):
                self.detect(client)
                path = self.put(client, text)
                self.assertEqual(self.status(client), "config_unreadable")
                self.assertFalse(self.connect(client)["ok"])
                self.assertFalse(mcp_connect.disconnect(client, self.data)["ok"])
                self.assertEqual(path.read_text(), text)
                self.assertEqual(self.backups(client), [])
        self.assertFalse((self.home / ".agents").exists())      # a refused connect installs no Skill

    def test_not_utf8_is_refused(self):
        self.detect("antigravity")
        path = self.path("antigravity")
        path.parent.mkdir(parents=True)
        path.write_bytes(b"\xff\xfe{}")
        self.assertEqual(self.status("antigravity"), "config_unreadable")

    def test_empty_antigravity_file(self):
        self.detect("antigravity")
        for blank in ("", " \n\n"):
            self.put("antigravity", blank)
            self.assertEqual(self.status("antigravity"), "available")
            self.assertTrue(self.connect("antigravity")["ok"])
            self.assertIn("pagetide", json.loads(self.path("antigravity").read_text())["mcpServers"])

    def test_dsh_empty_list_and_hand_added_row(self):
        self.detect("dsh")
        for original in ("[]\n", "# patch\n[]\n"):
            path = self.put("dsh", original)
            self.assertTrue(self.connect("dsh", with_skill=False)["ok"])
            self.assertNotIn("\n[]", "\n" + path.read_text())
            mcp_connect.disconnect("dsh", self.data)
            self.assertEqual(path.read_text(), original)
        snippet = mcp_settings.snippets(*mcp_settings.launch(self.data))["dsh"]
        path = self.put("dsh", "- id: a\n" + snippet)
        self.assertEqual(self.status("dsh"), "connected")
        self.assertTrue(self.connect("dsh", with_skill=False)["ok"])
        self.assertEqual(path.read_text().count("id: mcp-pagetide"), 1)
        self.assertIn(mcp_connect.DSH_BEGIN, path.read_text())

    def test_outdated_after_the_command_changes(self):
        for client in FILES:
            self.detect(client)
            self.connect(client)
        with mock.patch.object(mcp_settings, "launch", return_value=("/moved/pagetide-server", ["--mcp"], {})):
            for client in FILES:
                with self.subTest(client=client):
                    self.assertEqual(self.status(client), "outdated")
                    self.assertEqual(self.connect(client)["client"]["status"], "connected")
                    self.assertEqual(self.path(client).read_text().count("/moved/pagetide-server"), 1)

    def test_backups_are_capped_at_three(self):
        self.detect("antigravity")
        self.put("antigravity", "{}")
        for n in range(6):
            with mock.patch.object(mcp_settings, "launch", return_value=("/v%d" % n, [], {})):
                self.connect("antigravity", with_skill=False)
        kept = self.backups("antigravity")
        self.assertEqual(len(kept), 3)
        self.assertEqual([json.loads(p.read_text())["mcpServers"]["pagetide"]["command"] for p in kept], ["/v2", "/v3", "/v4"])

    def test_symlinked_config_stays_a_link(self):
        self.detect("antigravity")
        real = self.home / "dotfiles.json"
        real.write_text("{}")
        link = self.path("antigravity")
        link.parent.mkdir(parents=True)
        link.symlink_to(real)
        self.connect("antigravity", with_skill=False)
        self.assertTrue(link.is_symlink())
        self.assertIn("pagetide", real.read_text())

    def test_skill_install_update_conflict_and_removal(self):
        for client in FILES:
            self.detect(client)
        self.assertEqual(self.connect("claude_desktop")["skill"], "none")
        self.assertEqual(self.connect("codex", with_skill=False)["skill"], "skipped")
        self.assertFalse((self.home / ".agents").exists())
        skill = self.home / ".agents/skills/pagetide/SKILL.md"
        self.assertEqual(self.connect("codex")["skill"], "installed")
        self.assertEqual(self.connect("dsh")["skill"], "unchanged")
        mine = "---\nname: pagetide\ndescription: older\n---\nmy edits\n"
        skill.write_text(mine)
        result = self.connect("antigravity")
        self.assertEqual((result["ok"], result["skill"]), (True, "backed_up"))
        self.assertEqual(skill.read_bytes(), mcp_settings.bundled_skill().read_bytes())
        self.assertEqual([p.read_text() for p in skill.parent.glob("SKILL.md.pagetide-backup-*")], [mine])

    def test_windows_locations(self):
        with mock.patch.object(sys, "platform", "win32"):
            self.assertEqual(mcp_connect.config_path("claude_desktop"),
                             self.home / "AppData" / "Roaming" / "Claude" / "claude_desktop_config.json")
            self.assertEqual(mcp_connect.config_path("antigravity"), self.home / ".gemini" / "config" / "mcp_config.json")


class LaunchTests(Sandbox):
    def test_packaged_command_and_the_dev_channel(self):
        with mock.patch.object(sys, "frozen", True, create=True):
            self.assertEqual(mcp_settings.launch(self.data), (sys.executable, ["--mcp"], {}))
            for extra in ({"PAGETIDE_CHANNEL": "dev"}, {"PAGETIDE_DATA_SOURCE": "env"}):
                with mock.patch.dict(os.environ, extra):
                    self.assertEqual(mcp_settings.launch(self.data)[1], ["--mcp", "--data", str(self.data)])
            with mock.patch.dict(os.environ, {"PAGETIDE_CHANNEL": "dev"}):
                self.detect("antigravity")
                self.connect("antigravity", with_skill=False)
        entry = json.loads(self.path("antigravity").read_text())["mcpServers"]["pagetide-dev"]
        self.assertEqual(entry, {"command": sys.executable, "args": ["--mcp", "--data", str(self.data)]})


@unittest.skipIf(os.name == "nt", "the fake CLI is a #! script")
class ClaudeCodeTests(Sandbox):
    def calls(self):
        log = self.home / "claude.log"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def test_cli_missing(self):
        (self.home / ".claude").mkdir()
        self.assertEqual(self.status("claude_code"), "cli_missing")
        self.assertFalse(self.connect("claude_code")["ok"])

    def test_exact_argv_through_the_cli(self):
        cli = self.install_fake_claude()
        command, args, env = mcp_settings.launch(self.data)
        self.assertEqual(self.status("claude_code"), "available")
        (self.home / "claude.log").unlink()
        with mock.patch.object(mcp_connect.subprocess, "run", wraps=mcp_connect.subprocess.run) as run:
            result = self.connect("claude_code")
        self.assertEqual((result["ok"], result["client"]["status"], result["skill"]), (True, "connected", "installed"))
        self.assertEqual(result["client"]["path"], str(cli))
        for call in run.call_args_list:
            self.assertIsInstance(call.args[0], list)
            self.assertFalse(call.kwargs.get("shell", False))
            self.assertEqual((call.kwargs["timeout"], call.kwargs["stdin"]), (20, mcp_connect.subprocess.DEVNULL))
        get = ["mcp", "get", "pagetide"]
        add = ["mcp", "add", "--scope", "user", "-e", "PYTHONPATH=" + env["PYTHONPATH"], "--transport", "stdio",
               "pagetide", "--", command] + args
        self.assertEqual(self.calls(), [get, get, add, get])                # nothing to remove on a first connect
        self.assertTrue((self.home / ".claude/skills/pagetide/SKILL.md").is_file())
        self.assertFalse((self.home / ".claude.json").exists())                # only the CLI writes it
        with mock.patch.object(mcp_settings, "launch", return_value=("/new", ["--mcp"], {})):
            self.assertEqual(self.status("claude_code"), "outdated")
        self.assertEqual(mcp_connect.disconnect("claude_code", self.data)["client"]["status"], "available")

    def test_argv_without_env_and_a_failing_add(self):
        self.assertEqual(mcp_connect.claude_add_arguments("/a b/x", ["--mcp"], {}),
                         ["mcp", "add", "--scope", "user", "pagetide", "--", "/a b/x", "--mcp"])
        self.install_fake_claude()
        (self.home / "claude.fail").write_text("")
        result = self.connect("claude_code")
        self.assertEqual((result["ok"], result["skill"]), (False, "skipped"))

    def test_found_outside_path(self):
        cli = self.base / "sysbin" / "claude"
        cli.parent.mkdir()
        cli.write_text("#!/bin/sh\n")
        cli.chmod(0o755)
        self.assertEqual(mcp_connect.claude_cli(), str(cli))


@unittest.skipIf(os.name == "nt", "the fake CLI is a #! script")
class ClaudeCodeReplaceTests(Sandbox):
    OLD = {"command": "/old app/pagetide-server", "args": ["--mcp", "--data", "/a b/My  Library"], "env": ["K=v w"]}

    def seed(self, **extra):
        self.install_fake_claude()
        (self.home / "claude.state").write_text(json.dumps({"pagetide": dict(self.OLD, **extra)}))

    def entry(self):
        return json.loads((self.home / "claude.state").read_text()).get("pagetide")

    def verbs(self):
        return [json.loads(line)[1] for line in (self.home / "claude.log").read_text().splitlines()]

    def test_a_failed_add_puts_the_old_entry_back(self):
        self.seed()
        (self.home / "claude.fail_once").write_text("")
        result = self.connect("claude_code")
        self.assertEqual((result["ok"], result["client"]["status"], result["lost"]), (False, "outdated", False))
        self.assertEqual(self.entry(), self.OLD)

    def test_an_old_entry_that_cannot_be_put_back_is_reported_lost(self):
        self.seed()
        (self.home / "claude.fail").write_text("")
        result = self.connect("claude_code")
        self.assertEqual((result["ok"], result["lost"]), (False, True))
        self.assertIsNone(self.entry())

    def test_an_identical_entry_is_left_alone(self):
        self.install_fake_claude()
        self.assertTrue(self.connect("claude_code")["ok"])
        (self.home / "claude.log").unlink()
        (self.home / "claude.fail").write_text("")
        self.assertTrue(self.connect("claude_code")["ok"])
        self.assertEqual(set(self.verbs()), {"get"})

    def test_refused_arguments_remove_nothing(self):
        self.seed()
        cmd = self.base / "sysbin" / "claude.cmd"
        with mock.patch.object(mcp_connect, "claude_cli", return_value=str(cmd)), \
             mock.patch.object(mcp_settings, "launch", return_value=("C:\\R&D\\x.exe", ["--mcp"], {})), \
             mock.patch.object(mcp_connect.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=0, stdout=b"  Command: other\n")
            self.assertFalse(self.connect("claude_code")["ok"])
        self.assertNotIn("remove", [c.args[0][2] for c in run.call_args_list])

    def test_an_entry_that_cannot_be_read_back_is_not_removed(self):
        self.seed(type="http")
        self.assertFalse(self.connect("claude_code")["ok"])
        self.assertNotIn("remove", self.verbs())

    def test_a_cli_that_does_not_answer_removes_nothing(self):
        self.seed()
        real = mcp_connect._run_claude
        calls = []

        def slow(cli, arguments):
            calls.append(arguments[1])
            return (None, "") if arguments[1] == "get" else real(cli, arguments)
        with mock.patch.object(mcp_connect, "_run_claude", slow):
            self.assertFalse(self.connect("claude_code")["ok"])
        self.assertEqual(set(calls), {"get"})
        self.assertEqual(self.entry(), self.OLD)


class SkillTests(Sandbox):
    def skill(self, root=".agents"):
        return self.home / root / "skills" / "pagetide" / "SKILL.md"

    def test_backups_of_an_edited_skill_are_capped(self):
        self.detect("codex")
        for n in range(5):
            self.skill().parent.mkdir(parents=True, exist_ok=True)
            self.skill().write_text("edit %d" % n)
            self.assertEqual(self.connect("codex")["skill"], "backed_up")
        kept = sorted(self.skill().parent.glob("SKILL.md.pagetide-backup-*"))
        self.assertEqual([p.read_text() for p in kept], ["edit 2", "edit 3", "edit 4"])

    def test_the_shared_skill_stays_while_another_assistant_uses_it(self):
        for client in ("codex", "antigravity", "dsh"):
            self.detect(client)
            self.connect(client)
        for client in ("codex", "antigravity"):
            self.assertEqual(mcp_connect.disconnect(client, self.data, remove_skill=True)["skill"], "skipped")
            self.assertTrue(self.skill().exists())
        self.assertEqual(mcp_connect.disconnect("dsh", self.data, remove_skill=True)["skill"], "removed")
        self.assertFalse(self.skill().exists())

    def test_an_edited_skill_is_never_removed(self):
        self.detect("codex")
        self.connect("codex")
        self.skill().write_text("---\nname: pagetide\n---\nmine\n")
        self.assertEqual(mcp_connect.disconnect("codex", self.data, remove_skill=True)["skill"], "skipped")
        self.assertTrue(self.skill().exists())

    def test_a_symlinked_skill_stays_a_link(self):
        self.detect("codex")
        real = self.home / "dotfiles-skill.md"
        real.write_text("mine")
        self.skill().parent.mkdir(parents=True)
        self.skill().symlink_to(real)
        stale = self.skill().with_name("SKILL.md.tmp")
        stale.write_text("someone else's")
        self.assertEqual(self.connect("codex")["skill"], "backed_up")
        self.assertTrue(self.skill().is_symlink())
        self.assertEqual(real.read_bytes(), mcp_settings.bundled_skill().read_bytes())
        self.assertEqual(stale.read_text(), "someone else's")


class DevChannelTests(Sandbox):
    def dev(self):
        return mock.patch.dict(os.environ, {"PAGETIDE_CHANNEL": "dev"})

    def test_a_dev_build_has_its_own_entry_everywhere(self):
        for client in FILES:
            self.detect(client)
            self.assertTrue(self.connect(client, with_skill=False)["ok"])
        release = {client: self.path(client).read_text() for client in FILES}
        with self.dev():
            for client in FILES:
                with self.subTest(client=client):
                    self.assertEqual(self.status(client), "available")
                    result = self.connect(client, with_skill=False)
                    self.assertEqual((result["ok"], result["client"]["status"]), (True, "connected"))
            snips = mcp_settings.snippets(*mcp_settings.launch(self.data))
            self.assertIn("pagetide-dev -- ", snips["claude_code"])
            self.assertIn("[mcp_servers.pagetide-dev]", snips["codex"])
            self.assertIn('"pagetide-dev"', snips["antigravity"])
            self.assertIn("id: mcp-pagetide-dev\n", snips["dsh"])
            self.assertIn("serverName: pagetide-dev\n", snips["dsh"])
        both = json.loads(self.path("claude_desktop").read_text())["mcpServers"]
        self.assertEqual(sorted(both), ["pagetide", "pagetide-dev"])
        self.assertIn("[mcp_servers.pagetide-dev]", self.path("codex").read_text())
        self.assertIn("# >>> pagetide-dev (managed by PageTide)", self.path("dsh").read_text())
        for client in FILES:
            with self.subTest(client=client):
                self.assertEqual(self.status(client), "connected")         # the release entry is untouched
                with self.dev():
                    self.assertTrue(mcp_connect.disconnect(client, self.data)["ok"])
                self.assertEqual(self.path(client).read_text(), release[client])

    @unittest.skipIf(os.name == "nt", "the fake CLI is a #! script")
    def test_claude_code_uses_the_dev_name(self):
        self.install_fake_claude()
        with self.dev():
            self.assertTrue(self.connect("claude_code", with_skill=False)["ok"])
        self.assertEqual(list(json.loads((self.home / "claude.state").read_text())), ["pagetide-dev"])

    def test_dsh_ids_match_only_themselves(self):
        self.detect("dsh")
        others = "".join("- insert:\n    - id: %s\n      name: 'x'\n" % i
                         for i in ("mcp-pagetide-old", "'mcp-pagetide-dev2'", "mcp-pagetidex"))
        self.put("dsh", others)
        self.assertEqual(self.status("dsh"), "available")
        with self.dev():
            self.assertEqual(self.status("dsh"), "available")
        self.put("dsh", "- insert:\n    - id: mcp-pagetide-dev  # mine\n      name: 'x'\n")
        self.assertEqual(self.status("dsh"), "available")
        with self.dev():
            self.assertEqual(self.status("dsh"), "outdated")


class MergeTests(Sandbox):
    def test_json_keeps_the_keys_the_person_added(self):
        for client in ("claude_desktop", "antigravity"):
            with self.subTest(client=client):
                self.detect(client)
                self.put(client, json.dumps({"mcpServers": {"pagetide": {
                    "command": "old", "args": [], "timeout": 30, "disabled": True, "env": {"MINE": "1"}}}}))
                with mock.patch.object(mcp_settings, "launch", return_value=("/new", ["--mcp"], {})):
                    self.assertEqual(self.connect(client, with_skill=False)["client"]["status"], "connected")
                entry = json.loads(self.path(client).read_text())["mcpServers"]["pagetide"]
                self.assertEqual(entry, {"command": "/new", "args": ["--mcp"], "timeout": 30, "env": {"MINE": "1"}})
                with mock.patch.object(mcp_settings, "launch", return_value=("/new", ["--mcp"], {"P": "2"})):
                    self.connect(client, with_skill=False)
                self.assertEqual(json.loads(self.path(client).read_text())["mcpServers"]["pagetide"]["env"], {"P": "2"})
                mcp_connect.disconnect(client, self.data)
                self.assertNotIn("pagetide", self.path(client).read_text())

    def test_codex_keeps_the_keys_and_sub_tables_the_person_added(self):
        self.detect("codex")
        original = ('[mcp_servers.pagetide]\n# why\ncommand = "old"\nstartup_timeout_sec = 30\nargs = [\n  "a",\n]\n'
                    'enabled = false\n\n[mcp_servers.pagetide.env]\nOLD = "1"\n\n[mcp_servers.pagetide.tools.search_papers]\n'
                    'approval_mode = "approve"\n\n[b]\nk = 1\n')
        self.put("codex", original)
        with mock.patch.object(mcp_settings, "launch", return_value=("/new", ["--mcp"], {})):
            self.assertEqual(self.connect("codex", with_skill=False)["client"]["status"], "connected")
            text = self.path("codex").read_text()
        for kept in ("# why\n", "startup_timeout_sec = 30\n", '[mcp_servers.pagetide.env]\nOLD = "1"\n',
                     '[mcp_servers.pagetide.tools.search_papers]\napproval_mode = "approve"\n', "[b]\nk = 1\n"):
            self.assertIn(kept, text)
        self.assertNotIn('"old"', text)
        self.assertNotIn('"a"', text)
        self.assertNotIn("enabled", text)
        with mock.patch.object(mcp_settings, "launch", return_value=("/new", ["--mcp"], {"P": "2"})):
            self.assertEqual(self.connect("codex", with_skill=False)["client"]["status"], "connected")
        text = self.path("codex").read_text()
        self.assertNotIn("OLD", text)
        self.assertEqual(text.count("[mcp_servers.pagetide.env]"), 1)
        self.assertIn("startup_timeout_sec = 30\n", text)
        if tomllib:
            table = tomllib.loads(text)["mcp_servers"]["pagetide"]
            self.assertEqual((table["command"], table["env"], table["startup_timeout_sec"]), ("/new", {"P": "2"}, 30))
        mcp_connect.disconnect("codex", self.data)
        self.assertNotIn("pagetide", self.path("codex").read_text())

    def test_codex_sub_table_without_a_main_table(self):
        self.detect("codex")
        self.put("codex", '[mcp_servers.pagetide.tools.x]\napproval_mode = "approve"\n')
        self.assertEqual(self.connect("codex", with_skill=False)["client"]["status"], "connected")
        text = self.path("codex").read_text()
        self.assertIn('approval_mode = "approve"\n', text)
        self.assertEqual(text.count("[mcp_servers.pagetide]"), 1)


class TextShapeTests(Sandbox):
    def test_dsh_indented_or_preceded_content_is_refused(self):
        self.detect("dsh")
        for text in ("  - id: a\n", "  key: v\n- id: a\n", "# c\n    stray\n- id: a\n", "---\n  - id: a\n"):
            with self.subTest(text=text):
                path = self.put("dsh", text)
                self.assertEqual(self.status("dsh"), "config_unreadable")
                self.assertFalse(self.connect("dsh", with_skill=False)["ok"])
                self.assertEqual(path.read_text(), text)

    def test_dsh_keeps_a_nested_empty_list(self):
        self.detect("dsh")
        original = "- id: a\n  config:\n    list:\n      []\n"
        path = self.put("dsh", original)
        self.assertTrue(self.connect("dsh", with_skill=False)["ok"])
        self.assertIn(original, path.read_text())

    def test_bom_and_missing_final_newline_survive(self):
        cases = [("codex", 'model = "x"'), ("codex", '\ufeffmodel = "x"\n'), ("codex", '\ufeff[mcp_servers.other]\r\nk = 1'),
                 ("dsh", "- id: a"), ("dsh", "\ufeff- id: a\n"), ("dsh", "\ufeff[]")]
        for client, original in cases:
            with self.subTest(client=client, original=original):
                self.detect(client)
                path = self.put(client, original)
                self.assertTrue(self.connect(client, with_skill=False)["ok"])
                written = path.read_bytes().decode("utf-8")
                self.assertEqual(written.startswith("\ufeff"), original.startswith("\ufeff"))
                self.assertEqual(written.endswith("\n"), original.endswith("\n"))
                self.assertEqual(written.count("\ufeff"), original.count("\ufeff"))
                self.assertEqual(self.status(client), "connected")
                self.assertTrue(mcp_connect.disconnect(client, self.data)["ok"])
                self.assertEqual(path.read_bytes().decode("utf-8"), original)

    def test_disconnect_keeps_the_persons_blank_lines(self):
        for client, original in (("codex", "a = 1\n\n"), ("dsh", "- id: a\n\n")):
            with self.subTest(client=client):
                self.detect(client)
                path = self.put(client, original)
                self.connect(client, with_skill=False)
                mcp_connect.disconnect(client, self.data)
                self.assertEqual(path.read_text(), original)
        snippet = mcp_settings.snippets(*mcp_settings.launch(self.data))["codex"]
        path = self.put("codex", "a = 1\n\n" + snippet + "\n[b]\n")
        mcp_connect.disconnect("codex", self.data)
        self.assertEqual(path.read_text(), "a = 1\n\n\n[b]\n")


class TranslocationTests(Sandbox):
    def test_a_translocated_app_refuses_to_connect(self):
        self.detect("antigravity")
        moved = "/private/var/folders/x/AppTranslocation/ABC/d/PageTide.app/Contents/MacOS/pagetide-server"
        with mock.patch.object(sys, "executable", moved):
            listed = next(c for c in mcp_connect.clients(self.data) if c["id"] == "antigravity")
            result = self.connect("antigravity")
        for message in (listed["notice"], result["error"]):
            self.assertIn("应用程序", message)
            self.assertIn("Applications", message)
        self.assertFalse(result["ok"])
        self.assertFalse(self.path("antigravity").exists())
        self.assertFalse((self.home / ".agents").exists())


class HttpTests(Sandbox):
    def setUp(self):
        super().setUp()
        (self.base / "app").mkdir()
        (self.base / "app" / "budget.json").write_text((ROOT / "app" / "budget.json").read_text())
        self.httpd = server.build_server(port=0, root=str(self.base))
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def call(self, method, path, body=None, headers=None):
        request = urllib.request.Request("http://127.0.0.1:%d%s" % (self.port, path), method=method,
                                         data=None if body is None else json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read() or b"{}")

    def test_list_connect_disconnect(self):
        self.detect("antigravity")
        status, listed = self.call("GET", "/api/mcp/clients")
        self.assertEqual((status, [c["id"] for c in listed["clients"]]), (200, list(mcp_connect.CLIENT_IDS)))
        self.assertEqual(set(listed["clients"][0]), {"id", "name", "status", "path", "experimental"})
        status, result = self.call("POST", "/api/mcp/connect", {"client": "antigravity", "path": "/etc/x"})
        self.assertEqual((status, result["ok"], result["skill"]), (200, True, "installed"))
        status, result = self.call("POST", "/api/mcp/disconnect", {"client": "antigravity", "remove_skill": True})
        self.assertEqual((result["client"]["status"], result["skill"]), ("available", "removed"))

    def test_refusals(self):
        self.detect("antigravity")
        for route in ("/api/mcp/connect", "/api/mcp/disconnect"):
            for client in ("../x", None, ["codex"]):
                self.assertEqual(self.call("POST", route, {"client": client})[0], 400)
            self.assertEqual(self.call("POST", route, {"client": "antigravity"}, {"Origin": "http://evil.example"})[0], 403)
            self.assertEqual(self.call("POST", route, {"client": "antigravity", "x": "y" * 9000})[0], 413)
            self.assertTrue(demo.real_only("POST", route))
            self.assertFalse(demo.allowed("POST", route))
        self.assertTrue(demo.real_only("GET", "/api/mcp/clients"))
        self.assertFalse(demo.allowed("GET", "/api/mcp/clients"))
        self.assertFalse(self.path("antigravity").exists())

    def test_a_config_that_cannot_be_written_back_answers_instead_of_crashing(self):
        self.detect("antigravity")
        for text in ('{"x": "\\ud800"}', '{"x": ' + "[" * 100000 + "]" * 100000 + "}"):
            path = self.put("antigravity", text)
            status, result = self.call("POST", "/api/mcp/connect", {"client": "antigravity"})
            self.assertFalse(result["ok"])
            self.assertEqual(path.read_text(), text)
            self.assertEqual(self.backups("antigravity"), [])
        for error in (ValueError("x"), UnicodeError("x"), RecursionError("x")):
            for route, name in (("/api/mcp/connect", "connect"), ("/api/mcp/disconnect", "disconnect")):
                with mock.patch.object(mcp_connect, name, side_effect=error):
                    status, result = self.call("POST", route, {"client": "antigravity"})
                self.assertEqual((status, result["ok"]), (422, False))
                self.assertIn("没有改动", result["error"])

    def test_deeply_nested_toml_is_unreadable_not_a_crash(self):
        self.detect("codex")
        self.put("codex", "[mcp_servers.pagetide]\ncommand = " + "[" * 100000 + "]" * 100000 + "\n")
        status, listed = self.call("GET", "/api/mcp/clients")
        self.assertEqual(status, 200)
        self.assertEqual(next(c for c in listed["clients"] if c["id"] == "codex")["status"], "config_unreadable")

    def test_desktop_token_required(self):
        self.detect("antigravity")
        self.httpd.desktop_token = "secret"
        self.assertEqual(self.call("GET", "/api/mcp/clients")[0], 403)
        self.assertEqual(self.call("POST", "/api/mcp/connect", {"client": "antigravity"})[0], 403)
        self.assertFalse(self.path("antigravity").exists())
        self.assertEqual(self.call("GET", "/api/mcp/clients", headers={"Cookie": "pt_session=secret"})[0], 200)


if __name__ == "__main__":
    unittest.main()
