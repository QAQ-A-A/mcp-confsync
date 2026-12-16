"""Tests for mcp-confsync. Everything runs inside a temp home."""

import io
import json
import os
import sys
import tempfile
import tomllib
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parent.parent / "src")
)

from mcp_confsync.cli import main  # noqa: E402
from mcp_confsync.core import TARGETS, target_path  # noqa: E402

MASTER = {
    "servers": {
        "filesystem": {
            "command": "npx",
            "args": ["-y", "@modelcontextprotocol/server-filesystem", "/tmp"],
            "env": {"FS_TOKEN": "secret-value"},
        },
        "remote-docs": {
            "url": "https://example.com/mcp",
            "headers": {"Authorization": "Bearer abc"},
        },
    }
}


class ConfsyncTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = Path(self._tmp.name)
        self._saved_env = dict(os.environ)
        for key in list(os.environ):
            if key.startswith("MCP_CONFSYNC_"):
                del os.environ[key]
        os.environ["MCP_CONFSYNC_HOME"] = str(self.home)
        self.config = self.home / ".config" / "mcp-confsync" / "servers.json"

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._saved_env)
        self._tmp.cleanup()

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def write_master(self, data=None):
        self.config.parent.mkdir(parents=True, exist_ok=True)
        self.config.write_text(
            json.dumps(data or MASTER, indent=2), encoding="utf-8"
        )

    def path_of(self, target_name):
        return target_path(TARGETS[target_name], self.home)

    def read_json(self, target_name):
        return json.loads(self.path_of(target_name).read_text("utf-8"))


class TestInitAndList(ConfsyncTestCase):
    def test_init_creates_example_and_refuses_overwrite(self):
        code, out, _ = self.run_cli("init")
        self.assertEqual(code, 0)
        self.assertTrue(self.config.exists())
        data = json.loads(self.config.read_text("utf-8"))
        self.assertIn("servers", data)
        code, out, _ = self.run_cli("init")
        self.assertEqual(code, 1)
        self.assertIn("already exists", out)

    def test_init_force_backs_up(self):
        self.run_cli("init")
        code, _, _ = self.run_cli("init", "--force")
        self.assertEqual(code, 0)
        backups = list(self.config.parent.glob("servers.json.bak-*"))
        self.assertEqual(len(backups), 1)

    def test_list(self):
        self.write_master()
        code, out, _ = self.run_cli("list")
        self.assertEqual(code, 0)
        self.assertIn("filesystem", out)
        self.assertIn("stdio", out)
        self.assertIn("remote-docs", out)
        self.assertIn("https://example.com/mcp", out)
        self.assertNotIn("secret-value", out)

    def test_invalid_master_rejected(self):
        self.write_master(
            {"servers": {"bad": {"command": "x", "url": "https://e.com"}}}
        )
        code, _, err = self.run_cli("list")
        self.assertEqual(code, 2)
        self.assertIn("exactly one of", err)

    def test_missing_master_message(self):
        code, _, err = self.run_cli("sync")
        self.assertEqual(code, 2)
        self.assertIn("init", err)


class TestAddAndRemove(ConfsyncTestCase):
    def read_servers(self):
        return json.loads(self.config.read_text("utf-8"))["servers"]

    def backups(self):
        return list(self.config.parent.glob("servers.json.bak-*"))

    def test_add_stdio_creates_master(self):
        code, out, err = self.run_cli(
            "add", "fs", "--command", "npx",
            "--arg", "-y", "--arg", "server", "--arg=--verbose",
            "--env", "TOKEN=secret-value==", "--env", "EMPTY=",
        )
        self.assertEqual(code, 0, err)
        self.assertNotIn("secret-value", out + err)
        self.assertEqual(self.read_servers(), {"fs": {
            "command": "npx", "args": ["-y", "server", "--verbose"],
            "env": {"TOKEN": "secret-value==", "EMPTY": ""},
        }})
        self.assertEqual(self.backups(), [])

    def test_add_remote_preserves_existing_servers(self):
        self.write_master()
        code, out, err = self.run_cli(
            "add", "web", "--url", "https://example.com/mcp",
            "--header", "Authorization=Bearer secret-token==",
            "--header", "X-Client=demo",
        )
        self.assertEqual(code, 0, err)
        self.assertNotIn("secret-token", out + err)
        self.assertEqual(self.read_servers(), {**MASTER["servers"], "web": {
            "url": "https://example.com/mcp",
            "headers": {"Authorization": "Bearer secret-token==",
                        "X-Client": "demo"},
        }})
        self.assertEqual(len(self.backups()), 1)

    def test_add_refuses_duplicate(self):
        self.write_master()
        original = self.config.read_bytes()
        code, out, err = self.run_cli(
            "add", "filesystem", "--command", "other", "--env", "K=private"
        )
        self.assertEqual(code, 1)
        self.assertIn("--force", out + err)
        self.assertNotIn("private", out + err)
        self.assertEqual(self.config.read_bytes(), original)
        self.assertEqual(self.backups(), [])

    def test_add_force_replaces_whole_entry_and_backs_up(self):
        self.write_master()
        original = self.config.read_bytes()
        code, out, err = self.run_cli(
            "add", "filesystem", "--url", "https://example.org", "--force"
        )
        self.assertEqual(code, 0, err)
        self.assertNotIn("secret-value", out + err)
        self.assertEqual(self.read_servers(), {
            "filesystem": {"url": "https://example.org"},
            "remote-docs": MASTER["servers"]["remote-docs"],
        })
        self.assertEqual([p.read_bytes() for p in self.backups()], [original])

    def test_remove(self):
        self.write_master()
        code, out, err = self.run_cli("remove", "remote-docs")
        self.assertEqual(code, 0, err)
        self.assertNotIn("Bearer abc", out + err)
        self.assertEqual(self.read_servers(), {
            "filesystem": MASTER["servers"]["filesystem"],
        })
        self.assertEqual(len(self.backups()), 1)

    def test_remove_missing_leaves_master_untouched(self):
        self.write_master()
        original = self.config.read_bytes()
        code, out, err = self.run_cli("remove", "unknown")
        self.assertEqual(code, 1)
        self.assertIn("not found", out + err)
        self.assertEqual(self.config.read_bytes(), original)
        self.assertEqual(self.backups(), [])

    def test_invalid_add_does_not_write_or_echo_values(self):
        for options in (
            [],
            ["--command", "cmd", "--url", "https://example.org"],
            ["--command", "cmd", "--header", "H=private"],
            ["--url", "https://example.org", "--env", "K=private"],
            ["--url", "https://example.org", "--arg", "arg"],
            ["--command", "cmd", "--env", "private"],
            ["--url", "https://example.org", "--header", "=private"],
        ):
            with self.subTest(options=options):
                code, out, err = self.run_cli("add", "bad", *options)
                self.assertEqual(code, 2)
                self.assertNotIn("private", out + err)
                self.assertFalse(self.config.exists())

    def test_unquoted_header_does_not_leak_in_parser_error(self):
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            with self.assertRaises(SystemExit) as exc:
                main(["add", "web", "--url", "https://example.org",
                      "--header", "Authorization=Bearer", "private"])
        self.assertEqual(exc.exception.code, 2)
        self.assertNotIn("private", output.getvalue())
        self.assertFalse(self.config.exists())

    def test_edits_refuse_invalid_master(self):
        self.write_master({"servers": {"bad": {"env": {"K": "private"}}}})
        original = self.config.read_bytes()
        for argv in (["add", "bad", "--command", "cmd", "--force"],
                     ["remove", "bad"]):
            with self.subTest(argv=argv):
                code, out, err = self.run_cli(*argv)
                self.assertEqual(code, 2)
                self.assertIn("exactly one of", err)
                self.assertNotIn("private", out + err)
                self.assertEqual(self.config.read_bytes(), original)
                self.assertEqual(self.backups(), [])

    def test_edits_respect_path_overrides(self):
        other = self.home / "other"
        for option, path, config in (
            ("--home", other, other / ".config/mcp-confsync/servers.json"),
            ("--config", other / "custom.json", other / "custom.json"),
        ):
            with self.subTest(option=option):
                code, _, err = self.run_cli(
                    option, str(path), "add", "test", "--command", "cmd"
                )
                self.assertEqual(code, 0, err)
                self.assertTrue(config.exists())
                code, _, err = self.run_cli(option, str(path), "remove", "test")
                self.assertEqual(code, 0, err)
                data = json.loads(config.read_text("utf-8"))
                self.assertEqual(data, {"servers": {}})
                self.assertFalse(self.config.exists())


class TestSyncFormats(ConfsyncTestCase):
    def setUp(self):
        super().setUp()
        self.write_master()
        code, out, _ = self.run_cli("sync")
        self.assertEqual(code, 0, out)

    def test_claude_code(self):
        doc = self.read_json("claude-code")
        fs = doc["mcpServers"]["filesystem"]
        self.assertEqual(fs["command"], "npx")
        self.assertEqual(fs["env"], {"FS_TOKEN": "secret-value"})
        remote = doc["mcpServers"]["remote-docs"]
        self.assertEqual(remote["type"], "http")
        self.assertEqual(remote["url"], "https://example.com/mcp")
        self.assertEqual(remote["headers"], {"Authorization": "Bearer abc"})

    def test_antigravity_uses_server_url(self):
        doc = self.read_json("antigravity")
        remote = doc["mcpServers"]["remote-docs"]
        self.assertEqual(remote["serverUrl"], "https://example.com/mcp")
        self.assertNotIn("url", remote)

    def test_gemini_cli_uses_http_url(self):
        doc = self.read_json("gemini-cli")
        remote = doc["mcpServers"]["remote-docs"]
        self.assertEqual(remote["httpUrl"], "https://example.com/mcp")

    def test_cursor_uses_url(self):
        doc = self.read_json("cursor")
        remote = doc["mcpServers"]["remote-docs"]
        self.assertEqual(remote["url"], "https://example.com/mcp")
        self.assertNotIn("type", remote)

    def test_vscode_uses_servers_key_and_types(self):
        doc = self.read_json("vscode")
        self.assertNotIn("mcpServers", doc)
        self.assertEqual(doc["servers"]["filesystem"]["type"], "stdio")
        self.assertEqual(doc["servers"]["filesystem"]["command"], "npx")
        remote = doc["servers"]["remote-docs"]
        self.assertEqual(remote["type"], "http")
        self.assertEqual(remote["url"], "https://example.com/mcp")

    def test_codex_toml(self):
        text = self.path_of("codex").read_text("utf-8")
        doc = tomllib.loads(text)
        fs = doc["mcp_servers"]["filesystem"]
        self.assertEqual(fs["command"], "npx")
        self.assertEqual(fs["args"][0], "-y")
        self.assertEqual(fs["env"], {"FS_TOKEN": "secret-value"})
        remote = doc["mcp_servers"]["remote-docs"]
        self.assertEqual(remote["url"], "https://example.com/mcp")
        self.assertEqual(
            remote["http_headers"], {"Authorization": "Bearer abc"}
        )

    def test_second_sync_is_noop_without_backup(self):
        code, out, _ = self.run_cli("sync")
        self.assertEqual(code, 0)
        self.assertIn("already in sync", out)
        for target in TARGETS.values():
            path = self.path_of(target.name)
            backups = list(path.parent.glob(path.name + ".bak-*"))
            self.assertEqual(backups, [], target.name)


class TestSyncBehaviour(ConfsyncTestCase):
    def test_dry_run_writes_nothing(self):
        self.write_master()
        code, out, _ = self.run_cli("sync", "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("add filesystem", out)
        self.assertIn("dry-run", out)
        for target in TARGETS.values():
            self.assertFalse(self.path_of(target.name).exists(), target.name)

    def test_preserves_other_keys_and_extra_servers(self):
        self.write_master()
        cursor = self.path_of("cursor")
        cursor.parent.mkdir(parents=True)
        cursor.write_text(json.dumps({
            "mcpServers": {"my-own": {"command": "mine"}},
            "someOtherSetting": True,
        }), encoding="utf-8")
        code, out, _ = self.run_cli("sync", "--target", "cursor")
        self.assertEqual(code, 0)
        doc = self.read_json("cursor")
        self.assertTrue(doc["someOtherSetting"])
        self.assertIn("my-own", doc["mcpServers"])
        self.assertIn("filesystem", doc["mcpServers"])
        self.assertIn("keep extra: my-own", out)

    def test_prune_removes_extra_servers(self):
        self.write_master()
        cursor = self.path_of("cursor")
        cursor.parent.mkdir(parents=True)
        cursor.write_text(json.dumps({
            "mcpServers": {"my-own": {"command": "mine"}},
        }), encoding="utf-8")
        code, out, _ = self.run_cli(
            "sync", "--target", "cursor", "--prune"
        )
        self.assertEqual(code, 0)
        doc = self.read_json("cursor")
        self.assertNotIn("my-own", doc["mcpServers"])
        self.assertIn("remove my-own", out)

    def test_backup_created_when_file_changes(self):
        self.write_master()
        cursor = self.path_of("cursor")
        cursor.parent.mkdir(parents=True)
        cursor.write_text('{"mcpServers": {}}', encoding="utf-8")
        code, out, _ = self.run_cli("sync", "--target", "cursor")
        self.assertEqual(code, 0)
        backups = list(cursor.parent.glob("mcp.json.bak-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(
            backups[0].read_text("utf-8"), '{"mcpServers": {}}'
        )

    def test_unparseable_target_left_untouched(self):
        self.write_master()
        cursor = self.path_of("cursor")
        cursor.parent.mkdir(parents=True)
        cursor.write_text("{not json", encoding="utf-8")
        code, out, _ = self.run_cli("sync", "--target", "cursor")
        self.assertEqual(code, 1)
        self.assertIn("ERROR", out)
        self.assertEqual(cursor.read_text("utf-8"), "{not json")

    def test_unmanaged_entry_fields_preserved(self):
        self.write_master()
        cursor = self.path_of("cursor")
        cursor.parent.mkdir(parents=True)
        cursor.write_text(json.dumps({
            "mcpServers": {
                "filesystem": {"command": "old", "timeout": 30}
            }
        }), encoding="utf-8")
        self.run_cli("sync", "--target", "cursor")
        fs = self.read_json("cursor")["mcpServers"]["filesystem"]
        self.assertEqual(fs["command"], "npx")
        self.assertEqual(fs["timeout"], 30)

    def test_target_path_env_override(self):
        self.write_master()
        custom = self.home / "elsewhere" / "cursor.json"
        os.environ["MCP_CONFSYNC_CURSOR_PATH"] = str(custom)
        code, _, _ = self.run_cli("sync", "--target", "cursor")
        self.assertEqual(code, 0)
        self.assertTrue(custom.exists())


class TestCodexPreservation(ConfsyncTestCase):
    def test_non_mcp_content_preserved_verbatim(self):
        self.write_master()
        codex = self.path_of("codex")
        codex.parent.mkdir(parents=True)
        original = (
            '# my codex config\n'
            'model = "gpt-5"\n'
            'approval_policy = "on-request"\n'
            '\n'
            '[projects."/home/me/work"]\n'
            'trust_level = "trusted"\n'
            '\n'
            '[mcp_servers.my-own]\n'
            'command = "mine"\n'
            '# keep this comment\n'
            '\n'
            '[mcp_servers.filesystem]\n'
            'command = "old-command"\n'
        )
        codex.write_text(original, encoding="utf-8")
        code, out, _ = self.run_cli("sync", "--target", "codex")
        self.assertEqual(code, 0, out)
        text = codex.read_text("utf-8")
        self.assertIn('# my codex config\nmodel = "gpt-5"', text)
        self.assertIn('[projects."/home/me/work"]', text)
        self.assertIn('trust_level = "trusted"', text)
        self.assertIn("# keep this comment", text)
        doc = tomllib.loads(text)
        self.assertEqual(doc["model"], "gpt-5")
        self.assertEqual(doc["mcp_servers"]["my-own"]["command"], "mine")
        self.assertEqual(
            doc["mcp_servers"]["filesystem"]["command"], "npx"
        )
        self.assertNotIn("old-command", text)

    def test_codex_prune(self):
        self.write_master()
        codex = self.path_of("codex")
        codex.parent.mkdir(parents=True)
        codex.write_text(
            '[mcp_servers.my-own]\ncommand = "mine"\n', encoding="utf-8"
        )
        code, _, _ = self.run_cli(
            "sync", "--target", "codex", "--prune"
        )
        self.assertEqual(code, 0)
        doc = tomllib.loads(codex.read_text("utf-8"))
        self.assertNotIn("my-own", doc["mcp_servers"])


class TestImport(ConfsyncTestCase):
    def test_import_from_cursor(self):
        cursor = self.path_of("cursor")
        cursor.parent.mkdir(parents=True)
        cursor.write_text(json.dumps({
            "mcpServers": {
                "fs": {"command": "npx", "args": ["-y", "srv"],
                       "env": {"K": "V"}},
                "web": {"url": "https://example.com/mcp"},
            }
        }), encoding="utf-8")
        code, out, _ = self.run_cli("import", "--from", "cursor")
        self.assertEqual(code, 0, out)
        master = json.loads(self.config.read_text("utf-8"))["servers"]
        self.assertEqual(master["fs"]["command"], "npx")
        self.assertEqual(master["fs"]["env"], {"K": "V"})
        self.assertEqual(master["web"], {"url": "https://example.com/mcp"})

    def test_import_from_codex_and_antigravity(self):
        codex = self.path_of("codex")
        codex.parent.mkdir(parents=True)
        codex.write_text(
            '[mcp_servers.docs]\nurl = "https://example.com/mcp"\n'
            '\n[mcp_servers.docs.http_headers]\n'
            'Authorization = "Bearer abc"\n',
            encoding="utf-8",
        )
        code, out, _ = self.run_cli("import", "--from", "codex")
        self.assertEqual(code, 0, out)
        master = json.loads(self.config.read_text("utf-8"))["servers"]
        self.assertEqual(master["docs"]["url"], "https://example.com/mcp")
        self.assertEqual(
            master["docs"]["headers"], {"Authorization": "Bearer abc"}
        )

    def test_import_skips_existing_unless_force(self):
        self.write_master()
        cursor = self.path_of("cursor")
        cursor.parent.mkdir(parents=True)
        cursor.write_text(json.dumps({
            "mcpServers": {"filesystem": {"command": "different"}}
        }), encoding="utf-8")
        code, out, _ = self.run_cli("import", "--from", "cursor")
        self.assertEqual(code, 0)
        self.assertIn("skipped", out)
        master = json.loads(self.config.read_text("utf-8"))["servers"]
        self.assertEqual(master["filesystem"]["command"], "npx")
        code, out, _ = self.run_cli(
            "import", "--from", "cursor", "--force"
        )
        self.assertEqual(code, 0)
        master = json.loads(self.config.read_text("utf-8"))["servers"]
        self.assertEqual(master["filesystem"]["command"], "different")


class TestDoctor(ConfsyncTestCase):
    def test_doctor_ok_after_sync(self):
        self.write_master()
        self.run_cli("sync")
        code, out, _ = self.run_cli("doctor")
        self.assertEqual(code, 0, out)
        self.assertIn("all targets in sync", out)

    def test_doctor_detects_drift_and_missing(self):
        self.write_master()
        self.run_cli("sync")
        cursor = self.path_of("cursor")
        doc = json.loads(cursor.read_text("utf-8"))
        doc["mcpServers"]["filesystem"]["command"] = "tampered"
        cursor.write_text(json.dumps(doc), encoding="utf-8")
        self.path_of("vscode").unlink()
        code, out, _ = self.run_cli("doctor")
        self.assertEqual(code, 1)
        self.assertIn("drift", out)
        self.assertIn("differs: filesystem", out)
        self.assertIn("missing", out)

    def test_doctor_reports_unparseable(self):
        self.write_master()
        cursor = self.path_of("cursor")
        cursor.parent.mkdir(parents=True)
        cursor.write_text("{nope", encoding="utf-8")
        code, out, _ = self.run_cli("doctor", "--target", "cursor")
        self.assertEqual(code, 1)
        self.assertIn("error", out)


if __name__ == "__main__":
    unittest.main()
