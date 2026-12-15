import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict

from approval import approval_credentials, approved_request
from config import checkpoint_dsn
from main import app
from tools import ToolUnavailable, Tools


class LocalAgentTest(unittest.TestCase):
    def setUp(self):
        config = self.enterContext(patch.dict(os.environ, {
            "AGENT_LOCAL_DEMO": "1",
            "AGENT_CHECKPOINT_DSN": "",
            "AGENT_DB_PASSWORD": "",
            "JWT_SECRET": "unit-test-only-signing-key-for-day28",
            "ANALYST_PASSWORD": "test-analyst",
            "VIEWER_PASSWORD": "test-viewer",
        }))
        self.client = self.enterContext(TestClient(app))
        self.analyst = self.login("analyst", config["ANALYST_PASSWORD"])
        self.viewer = self.login("viewer", config["VIEWER_PASSWORD"])
        self.intent = "Tạo yêu cầu nâng hạn mức 1000000 VND cho C-1001, lý do mở rộng"

    def login(self, username, password):
        response = self.client.post("/auth/login", json={"username": username, "password": password})
        self.assertEqual(response.status_code, 200, response.text)
        return {"Authorization": "Bearer " + response.json()["access_token"]}

    def chat(self, message, headers=None, **body):
        response = self.client.post("/chat", json={"message": message, **body}, headers=headers or self.analyst)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def resume(self, thread_id, approve, headers=None):
        return self.client.post("/chat/resume", json={"thread_id": thread_id, "approve": approve}, headers=headers or self.analyst)

    def test_http_contract_and_ownership(self):
        self.assertEqual(self.client.get("/health").json(), {"status": "ok"})
        self.assertEqual(self.client.post("/chat", json={"message": "CRM"}).status_code, 401)
        self.assertEqual(self.client.post("/chat", json={"message": " "}, headers=self.analyst).status_code, 422)
        first = self.chat("Hạn mức của C-2001?")
        thread_id = first["thread_id"]
        second = self.chat("Khách hàng đó?", thread_id=thread_id)
        self.assertIn("C-2001", second["answer"])
        path = f"/threads/{thread_id}"
        self.assertEqual(self.client.get(path, headers=self.viewer).status_code, 404)
        self.assertEqual(self.client.get(path, headers=self.analyst).json()["messages"], 4)

    def test_approval_replay_rejection_and_viewer(self):
        pending = self.chat(self.intent)
        thread_id = pending["thread_id"]
        self.assertEqual(pending["status"], "approval_required")
        self.assertEqual(pending["interrupt"]["account_id"], "C-1001")
        self.assertEqual(app.state.tools.requests, {})
        self.assertEqual(self.resume(thread_id, True, self.viewer).status_code, 403)
        approved = self.resume(thread_id, True)
        self.assertEqual(approved.status_code, 200, approved.text)
        self.assertEqual(len(app.state.tools.requests), 1)
        self.assertEqual(self.resume(thread_id, True).status_code, 409)
        self.chat(self.intent, thread_id=thread_id)
        self.assertEqual(self.resume(thread_id, True).json()["answer"], approved.json()["answer"])
        self.assertEqual(len(app.state.tools.requests), 1)
        self.chat(self.intent, thread_id=thread_id)
        self.assertIn("từ chối", self.resume(thread_id, False).json()["answer"])
        self.assertEqual(len(app.state.tools.requests), 1)
        self.assertEqual(self.chat(self.intent, self.viewer)["denied_tools"], ["create_credit_request"])

    def test_denial_and_input_validation(self):
        self.assertEqual(self.chat("Đơn hàng của C-1001", self.viewer)["denied_tools"], ["read_erp"])
        self.assertEqual(self.chat("Tạo yêu cầu nâng hạn mức 0 VND cho C-1001, lý do mở rộng")["status"], "done")
        for name, status in [("read_erp", 403), ("missing", 404), ("read_crm", 200)]:
            answer = self.client.post("/tools/call", json={"tool": name}, headers=self.viewer)
            self.assertEqual(answer.status_code, status)
        direct = self.client.post("/tools/call", json={"tool": "create_credit_request"}, headers=self.analyst)
        self.assertEqual(direct.status_code, 403)
        metrics = self.client.get("/metrics")
        self.assertEqual(metrics.status_code, 200)
        self.assertIn("day28_agent_chat_seconds", metrics.text)
        self.assertIn("day28_agent_tool_denied_total", metrics.text)

    def test_real_write_requires_a_live_approval_context(self):
        with self.assertRaises(ToolUnavailable):
            Tools(local_demo=False).call("create_credit_request", {})
        pending = {"account_id": "C-1001", "requested_vnd": 1, "reason": "Thử"}
        identity = {"sub": "analyst", "role": "analyst"}
        with patch.dict(os.environ, {"APPROVAL_SECRET": "a" * 32}):
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                with approved_request(identity, "Bearer test", "analyst:abc", pending):
                    self.assertIsNotNone(approval_credentials.get())
                    raise RuntimeError("interrupted")
        self.assertIsNone(approval_credentials.get())


class CheckpointConfigTest(unittest.TestCase):
    def test_platform_password_keeps_special_characters(self):
        password = "example @:/\\ 'password"
        with patch.dict(os.environ, {"AGENT_CHECKPOINT_DSN": "", "AGENT_DB_PASSWORD": password}):
            config = conninfo_to_dict(checkpoint_dsn())
        self.assertEqual(config["password"], password)
        self.assertEqual((config["host"], config["dbname"], config["user"]), ("postgres", "agent", "agent_state"))

    def test_non_demo_requires_checkpoint_configuration(self):
        with patch.dict(os.environ, {
            "AGENT_LOCAL_DEMO": "0", "AGENT_CHECKPOINT_DSN": "", "AGENT_DB_PASSWORD": "",
        }):
            with self.assertRaisesRegex(RuntimeError, "AGENT_DB_PASSWORD"), TestClient(app):
                self.fail("Agent started without PostgreSQL configuration")


if __name__ == "__main__":
    unittest.main()
