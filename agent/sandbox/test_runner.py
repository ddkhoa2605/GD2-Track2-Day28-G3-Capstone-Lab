import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from main import app

from runner import IMAGE, run_python


class SandboxAccessTest(unittest.TestCase):
    def test_metrics_are_public_but_execution_and_probe_require_token(self):
        with TestClient(app) as client:
            metrics = client.get("/metrics")
            self.assertEqual(metrics.status_code, 200)
            self.assertIn("day28_sandbox_runs_total", metrics.text)
            self.assertEqual(client.post("/run", json={"code": "print(1)"}).status_code, 401)
            self.assertEqual(client.get("/probe").status_code, 401)


class SandboxRunnerTest(unittest.TestCase):
    def setUp(self):
        self.client = MagicMock()
        self.container = self.client.containers.create.return_value
        self.client.info.return_value = {"Runtimes": {"runc": {}}}
        self.container.attrs = {
            "State": {"OOMKilled": False, "Running": False, "ExitCode": 0},
            "HostConfig": {"Runtime": "runc"},
        }
        self.container.logs.side_effect = [b"5050\n", b""]
        self.enterContext(patch("runner.docker.from_env", return_value=self.client))

    def test_applies_isolation_and_cleans_up(self):
        result = run_python("print(sum(range(1, 101)))")
        self.assertEqual(result["stdout"].strip(), "5050")
        self.assertEqual(result["runtime"], "runc")
        args, options = self.client.containers.create.call_args
        self.assertEqual(args, (IMAGE,))
        self.assertEqual(options["network_mode"], "none")
        self.assertTrue(options["read_only"])
        self.assertEqual(options["cap_drop"], ["ALL"])
        self.assertEqual(options["user"], "65534:65534")
        self.container.reload.assert_called_once()
        self.container.remove.assert_called_once_with(force=True)
        self.client.close.assert_called_once()

    def test_timeout_kills_and_removes_container(self):
        self.container.attrs["State"]["Running"] = True
        with patch("runner.TIMEOUT", 0):
            result = run_python("import time; time.sleep(30)")
        self.assertTrue(result["timed_out"])
        self.assertEqual(result["exit_code"], 137)
        self.container.kill.assert_called_once()
        self.container.remove.assert_called_once_with(force=True)

    def test_cleanup_when_start_fails(self):
        self.container.start.side_effect = RuntimeError("start failed")
        with self.assertRaisesRegex(RuntimeError, "start failed"):
            run_python("print(0)")
        self.container.remove.assert_called_once_with(force=True)
        self.client.close.assert_called_once()
