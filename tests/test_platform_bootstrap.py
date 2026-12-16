"""Regression tests for CP1 setup. No provider or database required."""

import hashlib
import io
import os
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from infra.litellm import bootstrap

ROOT = Path(__file__).resolve().parents[1]


class InitEnvTests(unittest.TestCase):
    def test_windows_defaults_and_repeat_run(self):
        for existing in (False, True):
            with self.subTest(existing=existing), tempfile.TemporaryDirectory() as tmp:
                project = Path(tmp)
                (project / "scripts").mkdir()
                shutil.copyfile(ROOT / "scripts/init-env.sh", project / "scripts/init-env.sh")
                for name in (".env.example", ".llm.env.example"):
                    text = (ROOT / name).read_text(encoding="utf-8")
                    (project / name).write_bytes(text.replace("\n", "\r\n").encode())
                env = project / ".env"
                if existing:
                    env.write_bytes(b"PG_ADMIN_PASSWORD=existing\r\nLITELLM_MASTER_KEY=\r\n")
                cmd = ["bash", "scripts/init-env.sh"]
                subprocess.run(cmd, cwd=tmp, check=True, capture_output=True)
                first = env.read_bytes()
                self.assertNotIn(b"\r", first)
                values = dict(line.split("=", 1) for line in first.decode().splitlines()
                              if line and not line.startswith("#"))
                self.assertTrue(values["PG_ADMIN_PASSWORD"] and values["LITELLM_MASTER_KEY"])
                if existing:
                    self.assertEqual(values["PG_ADMIN_PASSWORD"], "existing")
                # Assert booleans to keep generated values out of failure logs.
                encryption = values["LANGFUSE_ENCRYPTION_KEY"]
                self.assertTrue(len(encryption) == 64 and all(c in "0123456789abcdef" for c in encryption))
                self.assertTrue(values["LANGFUSE_PUBLIC_KEY"].startswith("pk-lf-"))
                self.assertTrue(values["LANGFUSE_SECRET_KEY"].startswith("sk-lf-"))
                self.assertTrue(values["LANGFUSE_USER_PASSWORD"])
                keys = {values[name] for name, *_ in bootstrap.KEYS}
                self.assertGreaterEqual(len(values["APPROVAL_SECRET"]), 32)
                self.assertNotEqual(values["APPROVAL_SECRET"], values["JWT_SECRET"])
                self.assertEqual(len(keys), len(bootstrap.KEYS))
                self.assertTrue(all(key.startswith("sk-") for key in keys))
                subprocess.run(cmd, cwd=tmp, check=True, capture_output=True)
                self.assertEqual(first, env.read_bytes())


class LangfuseKeyLengthTests(unittest.TestCase):
    def test_short_old_key_is_kept_and_blocks_only_observability(self):
        for profiles, expected in (("core,observability", 1), ("*", 1), ("core,agents", 0), (None, 0)):
            with self.subTest(profiles=profiles), tempfile.TemporaryDirectory() as tmp:
                project = Path(tmp)
                (project / "scripts").mkdir()
                shutil.copyfile(ROOT / "scripts/init-env.sh", project / "scripts/init-env.sh")
                for name in (".env.example", ".llm.env.example"):
                    shutil.copyfile(ROOT / name, project / name)
                old = "a" * 32
                (project / ".env").write_bytes(f"LANGFUSE_ENCRYPTION_KEY={old}\n".encode())
                env = {k: v for k, v in os.environ.items() if k != "COMPOSE_PROFILES"}
                if profiles:
                    env["COMPOSE_PROFILES"] = profiles
                run = subprocess.run(["bash", "scripts/init-env.sh"], cwd=tmp, env=env, capture_output=True)
                self.assertEqual(run.returncode, expected)
                self.assertIn(b"64", run.stderr)
                self.assertNotIn(old.encode(), run.stdout + run.stderr)
                self.assertIn(f"LANGFUSE_ENCRYPTION_KEY={old}", (project / ".env").read_text(encoding="utf-8"))


class VirtualKeyTests(unittest.TestCase):
    def setUp(self):
        self.keys = {name: "sk-" + name for name, *_ in bootstrap.KEYS}
        self.env = {**self.keys, "LITELLM_MASTER_KEY": "local-test-only"}

    def test_hash_lookup_and_create_only_once(self):
        registered = set()

        def fake_call(method, path, body=None):
            if method == "GET":
                digest = path.removeprefix("/key/info?key=")
                self.assertIn(digest, {hashlib.sha256(v.encode()).hexdigest() for v in self.keys.values()})
                return (200, {}) if digest in registered else (404, {})
            self.assertEqual((method, path), ("POST", "/key/generate"))
            if body["key_alias"] == "agent-api":
                self.assertEqual(set(body["object_permission"]["mcp_servers"]),
                                 {"mcp_data", "mcp_knowledge", "mcp_actions"})
            else:
                self.assertNotIn("object_permission", body)
            digest = hashlib.sha256(body["key"].encode()).hexdigest()
            self.assertNotIn(digest, registered)
            registered.add(digest)
            return 200, {}

        with patch.dict(os.environ, self.env), patch.object(bootstrap, "call", fake_call), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(bootstrap.main(), 0)
            self.assertEqual(bootstrap.main(), 0)
        self.assertEqual(len(registered), len(self.keys))

    def test_upgrade_existing_agent_key_only_once(self):
        agent_key = self.keys["LITELLM_KEY_AGENT"]
        digest = hashlib.sha256(agent_key.encode()).hexdigest()
        info = {"key_alias": "agent-api"}
        updates = []

        def call(method, path, body=None):
            if method == "GET":
                return 200, {"info": info if path.endswith(digest) else {"key_alias": "other"}}
            self.assertEqual((method, path), ("POST", "/key/update"))
            self.assertEqual(body["key"], agent_key)
            info["object_permission"] = body["object_permission"]
            updates.append(info["object_permission"]["mcp_servers"])
            return 200, {}

        with patch.dict(os.environ, self.env), patch.object(bootstrap, "call", call), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(bootstrap.main(), 0)
            self.assertEqual(bootstrap.main(), 0)
        self.assertEqual(updates, [bootstrap.AGENT_MCP_SERVERS])

    def test_errors_do_not_leak_or_create_on_lookup_failure(self):
        for status in (403, 404, 503):
            output = io.StringIO()
            with self.subTest(status=status), patch.dict(os.environ, self.env), \
                    patch.object(bootstrap, "call", return_value=(status, {"error": "private-data"})) as call, \
                    redirect_stdout(output):
                self.assertNotEqual(bootstrap.main(), 0)
                self.assertNotIn("private-data", output.getvalue())
                if status != 404:
                    self.assertTrue(all(c.args[0] == "GET" for c in call.call_args_list))
