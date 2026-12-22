"""Settings page support for the MCP interface (ADR 0048): the state route, the switch, snippets, the Skill install."""
import json
import os
import shlex
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from app import mcp_settings, mcp_tools, server

try:
    import tomllib
except ImportError:  # Python < 3.11
    tomllib = None

ROOT = Path(__file__).resolve().parents[1]
ODD = "/Users/x/My \"Library\" it's/Page Tide"


class SnippetTests(unittest.TestCase):
    def test_every_snippet_survives_a_path_with_spaces_and_quotes(self):
        for windows, env in ((False, {}), (False, {"PYTHONPATH": ODD}), (True, {})):
            command = r"C:\Program Files\PageTide\pagetide-server.exe" if windows else "/Applications/Page Tide.app/x"
            args = ["--mcp", "--data", ODD]
            snips = mcp_settings.snippets(command, args, env, windows=windows)
            data = json.loads(snips["antigravity"])["mcpServers"]["pagetide"]
            self.assertEqual((data["command"], data["args"]), (command, args))
            if tomllib:
                table = tomllib.loads(snips["codex"])["mcp_servers"]["pagetide"]
                self.assertEqual((table["command"], table["args"]), (command, args))
                self.assertEqual(table.get("env", {}), env)
            self.assertTrue(snips["dsh"].startswith("- insert:\n    - id: mcp-pagetide"))
            self.assertIn(json.dumps(ODD), snips["dsh"])
            if not windows:
                words = shlex.split(snips["claude_code"])
                self.assertEqual(words[:6], ["claude", "mcp", "add", "--scope", "user", "--env" if env else "pagetide"])
                self.assertEqual(words[words.index("--") + 1:], [command] + args)
            else:
                self.assertIn("'C:\\Program Files\\PageTide\\pagetide-server.exe'", snips["claude_code"])
                self.assertIn("'/Users/x/My \"Library\" it''s/Page Tide'", snips["claude_code"])

    def test_frozen_and_source_launch(self):
        with mock.patch.object(sys, "frozen", True, create=True):
            for environ in ({}, {"PAGETIDE_DATA_SOURCE": "default"}, {"PAGETIDE_DATA_SOURCE": "moved"}):
                self.assertEqual(mcp_settings.launch("/d", environ)[1], ["--mcp"])
            for environ in ({"PAGETIDE_DATA_SOURCE": "env"}, {"PAGETIDE_CHANNEL": "dev"},
                            {"PAGETIDE_CHANNEL": "dev", "PAGETIDE_DATA_SOURCE": "moved"}):
                self.assertEqual(mcp_settings.launch("/d", environ)[1], ["--mcp", "--data", "/d"])
        self.assertEqual(mcp_settings.launch("/d")[1][:2], ["-m", "app.mcp_server"])
        self.assertEqual(mcp_settings.launch("/d")[2], {"PYTHONPATH": str(ROOT)})


class HttpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.data, self.home = base / "data dir", base / "home"
        self.data.mkdir(); self.home.mkdir()
        patches = [mock.patch.dict(os.environ, {"PAGETIDE_DATA": str(self.data), "HOME": str(self.home),
                                                "USERPROFILE": str(self.home)}),
                   mock.patch.object(Path, "home", return_value=self.home)]
        for p in patches:
            p.start(); self.addCleanup(p.stop)
        (base / "app").mkdir()
        (base / "app" / "budget.json").write_text((ROOT / "app" / "budget.json").read_text())
        self.httpd = server.build_server(port=0, root=str(base))
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def call(self, method, path, body=None, headers=None):
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method=method,
                                         data=None if body is None else json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read() or b"{}")

    def test_get_shape(self):
        status, state = self.call("GET", "/api/mcp")
        self.assertEqual(status, 200)
        self.assertFalse(state["enabled"])
        self.assertEqual(state["data_dir"], str(self.data))
        self.assertEqual(set(state["snippets"]), {"claude_code", "codex", "antigravity", "dsh"})
        self.assertEqual(state["args"][-1], str(self.data))
        self.assertEqual(state["skill"]["installed"], {"claude_code": False, "agents": False})
        self.assertEqual(state["skill"]["paths"]["claude_code"], str(self.home / ".claude/skills/pagetide/SKILL.md"))
        for text in state["snippets"].values():
            self.assertIn("pagetide", text)

    def test_toggle_round_trip_and_the_read_model_sees_it(self):
        self.call("GET", "/api/mcp")
        self.assertEqual(self.call("POST", "/api/mcp", {"enabled": True}), (200, {"enabled": True}))
        self.assertTrue(self.call("GET", "/api/mcp")[1]["enabled"])
        self.assertTrue(mcp_tools.Reader(self.data, ROOT).enabled())
        self.call("POST", "/api/mcp", {"enabled": False})
        self.assertFalse(self.call("GET", "/api/mcp")[1]["enabled"])
        self.assertFalse(mcp_tools.Reader(self.data, ROOT).enabled())
        self.assertEqual(self.call("POST", "/api/mcp", {"enabled": "yes"})[0], 400)

    def test_skill_install_conflict_and_overwrite(self):
        status, result = self.call("POST", "/api/mcp/skill", {"target": "claude_code"})
        self.assertEqual((status, result["status"]), (200, "installed"))
        dest = self.home / ".claude/skills/pagetide/SKILL.md"
        self.assertEqual(dest.read_bytes(), mcp_settings.bundled_skill().read_bytes())
        self.assertEqual(self.call("POST", "/api/mcp/skill", {"target": "claude_code"})[1]["status"], "unchanged")
        dest.write_text("mine")
        status, result = self.call("POST", "/api/mcp/skill", {"target": "claude_code"})
        self.assertTrue(result["conflict"]); self.assertFalse(result["ok"])
        self.assertEqual(dest.read_text(), "mine")
        status, result = self.call("POST", "/api/mcp/skill", {"target": "claude_code", "overwrite": True})
        self.assertEqual(result["status"], "installed")
        self.assertTrue(result["skill"]["installed"]["claude_code"])
        self.assertEqual(self.call("POST", "/api/mcp/skill", {"target": "agents"})[1]["status"], "installed")
        self.assertTrue((self.home / ".agents/skills/pagetide/SKILL.md").is_file())
        self.assertEqual(self.call("POST", "/api/mcp/skill", {"target": "../x"})[0], 400)

    def test_cross_origin_write_refused(self):
        status, _ = self.call("POST", "/api/mcp", {"enabled": True}, {"Origin": "http://evil.example"})
        self.assertEqual(status, 403)
        self.assertFalse(self.call("GET", "/api/mcp")[1]["enabled"])

    def test_demo_header_is_not_honoured(self):
        status, _ = self.call("POST", "/api/mcp", {"enabled": True}, {"X-PT-Demo": "1"})
        self.assertEqual(status, 200)   # real-only: the header never switches it to a demo database
        self.assertTrue(self.call("GET", "/api/mcp")[1]["enabled"])
        self.assertTrue(mcp_tools.Reader(self.data, ROOT).enabled())
        from app import demo
        self.assertTrue(demo.real_only("POST", "/api/mcp/skill"))
        self.assertTrue(demo.real_only("GET", "/api/mcp"))


if __name__ == "__main__":
    unittest.main()
