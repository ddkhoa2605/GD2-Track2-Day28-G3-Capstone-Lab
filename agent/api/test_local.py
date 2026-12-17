import json
import os
import unittest
from contextlib import asynccontextmanager, contextmanager
from threading import Event
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict

from approval import approval_credentials, approved_request
from config import checkpoint_dsn
from main import app
from telemetry import send_trace
from model_chat import execute_tool
from tools import ToolUnavailable, Tools, ask_research, gateway_call, request_authorization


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

    def test_document_visibility_does_not_hide_service_errors(self):
        body = {"tool": "get_document", "args": {"doc_id": "DOC-CREDIT-05"}}
        with (
            patch.object(app.state.tools, "local_demo", False),
            patch.dict(os.environ, {"AGENT_LITELLM_KEY": "test-key"}),
            patch("tools.streamable_http_client") as transport,
            patch("tools.ClientSession") as session,
        ):
            transport.return_value.__aenter__.return_value = (None, None, None)
            remote = session.return_value.__aenter__.return_value
            remote.list_tools.return_value = SimpleNamespace(tools=[SimpleNamespace(name="get_document")])
            remote.call_tool.side_effect = [
                SimpleNamespace(isError=True, content=[SimpleNamespace(text="Không tìm thấy tài liệu")]),
                SimpleNamespace(isError=True, content=[SimpleNamespace(text="Qdrant unavailable")]),
                httpx.ConnectError("upstream unavailable"),
            ]
            for expected in (403, 503, 503):
                result = self.client.post("/tools/call", json=body, headers=self.viewer)
                self.assertEqual(result.status_code, expected)
                self.assertNotIn("DOC-CREDIT-05", result.text)
                self.assertNotIn("unavailable", result.text)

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

    def test_model_chat_routes_reads_with_user_identity_and_checks_roles(self):
        app.state.tools.local_demo = False
        account = {"id": "C-42", "display_name": "Công ty mẫu"}
        cases = (
            ("Tra cứu C-42", self.viewer, ["read_crm"], {"accounts": [account]}, ["read_crm"], []),
            ("Cho xem đơn ERP và tạo yêu cầu hạn mức", self.viewer,
             ["read_erp", "create_credit_request"], None, [], ["read_erp", "create_credit_request"]),
            ("Nhờ research agent tra cứu", self.viewer, ["ask_research_agent"], None, [], ["ask_research_agent"]),
            ("Tra cứu rồi tạo yêu cầu hạn mức", self.analyst, ["create_credit_request"], None, [], []),
            ("Dùng Python để tính tổng từ 1 đến 10", self.viewer, ["run_python"], {"stdout": "55"}, ["run_python"], []),
        )
        for question, headers, names, response_data, called, denied in cases:
            with self.subTest(question=question):
                payloads = []

                def lite_llm(request):
                    self.assertEqual(request.url.path, "/v1/chat/completions")
                    self.assertEqual(request.headers["Authorization"], "Bearer test-virtual-key")
                    body = json.loads(request.content)
                    payloads.append(body)
                    specs = {tool["function"]["name"] for tool in body["tools"]}
                    self.assertTrue(set(names).issubset(specs))
                    if len(payloads) == 1:
                        message = {"tool_calls": [{
                            "id": name, "type": "function", "function": {
                                "name": name, "arguments": json.dumps(
                                    {"code": "print(sum(range(1, 11)))"} if name == "run_python" else {"account_id": "C-42"}
                                ),
                            },
                        } for name in names]}
                    else:
                        results = [json.loads(message["content"]) for message in body["messages"] if message["role"] == "tool"]
                        if response_data:
                            self.assertEqual(results, [response_data])
                        else:
                            self.assertEqual(len(results), len(names))
                            self.assertTrue(all("error" in result for result in results))
                            if headers is self.analyst:
                                self.assertIn("Hãy dùng mẫu", results[0]["error"])
                        message = {"content": account["display_name"] if response_data else "Không có quyền hoặc không hỗ trợ."}
                    return httpx.Response(200, json={"choices": [{"message": message}]})

                http_client = httpx.Client
                with (
                    patch.dict(os.environ, {"AGENT_LITELLM_KEY": "test-virtual-key"}),
                    patch("model_chat.httpx.Client", side_effect=lambda **kwargs: http_client(
                        transport=httpx.MockTransport(lite_llm), **kwargs,
                    )),
                    patch("tools.gateway_call", new_callable=AsyncMock, return_value=response_data) as gateway,
                    patch("tools.ask_research") as research,
                    patch.object(app.state.tools, "sandbox", return_value=response_data) as sandbox,
                ):
                    result = self.chat(question, headers)
                    self.assertEqual(len(payloads), 2)
                    self.assertEqual(result["tool_calls"], called)
                    self.assertEqual(result["denied_tools"], denied)
                    if names == ["read_crm"]:
                        gateway.assert_awaited_once_with(
                            "mcp_data", "read_crm", {"account_id": "C-42"},
                            "test-virtual-key", self.viewer["Authorization"],
                        )
                        self.assertIn(account["display_name"], result["answer"])
                    else:
                        gateway.assert_not_awaited()
                    if names == ["run_python"]:
                        sandbox.assert_called_once_with("/run", {"code": "print(sum(range(1, 11)))"})
                    else:
                        sandbox.assert_not_called()
                    research.assert_not_called()
                    self.assertEqual(request_authorization.get(), "")

    def test_model_http_error_logs_status_without_credentials(self):
        app.state.tools.local_demo = False
        http_client = httpx.Client
        with (
            patch.dict(os.environ, {"AGENT_LITELLM_KEY": "test-virtual-key"}),
            patch("model_chat.httpx.Client", side_effect=lambda **kwargs: http_client(
                transport=httpx.MockTransport(lambda request: httpx.Response(429, text="private upstream detail")),
                **kwargs,
            )),
            self.assertLogs("model_chat", "WARNING") as logs,
        ):
            result = self.chat("Hạn mức của C-42?")
        self.assertIn("LiteLLM", result["answer"])
        self.assertIn("HTTP 429", logs.output[0])
        self.assertNotIn("private upstream detail", logs.output[0])
        self.assertNotIn("test-virtual-key", logs.output[0])

    def test_a2a_client_reads_completed_artifacts(self):
        artifacts = [
            {"name": "answer", "parts": [{"text": "Theo [DOC-CREDIT-02]"}]},
            {"name": "sources", "parts": [{"data": {"doc_ids": ["DOC-CREDIT-02"]}}]},
        ]
        with (
            patch.dict(os.environ, {"A2A_TOKEN": "test-only"}),
            patch("tools.httpx.post", return_value=httpx.Response(
                200, json={"result": {"status": {"state": "completed"}, "artifacts": artifacts}},
                request=httpx.Request("POST", "http://research-agent:28111/"),
            )) as post,
        ):
            self.assertEqual(ask_research("Tra cứu chính sách")["sources"], ["DOC-CREDIT-02"])
            self.assertEqual(post.call_args.kwargs["json"]["method"], "message/send")
            self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "Bearer test-only")

    def test_chat_exports_tool_span_without_content_or_credentials(self):
        with (
            patch.dict(os.environ, {
                "LANGFUSE_PUBLIC_KEY": "test-public",
                "LANGFUSE_SECRET_KEY": "test-secret",
                "LANGFUSE_HOST": "http://langfuse.test",
            }),
            patch("telemetry.httpx.post", return_value=httpx.Response(
                200, request=httpx.Request("POST", "http://langfuse.test"),
            )) as post,
        ):
            result = self.chat("Dữ liệu riêng của C-42", self.viewer)
        self.assertEqual(post.call_args.args[0], "http://langfuse.test/api/public/otel/v1/traces")
        payload = post.call_args.kwargs["json"]
        root, tool = payload["resourceSpans"][0]["scopeSpans"][0]["spans"]
        self.assertEqual((root["name"], tool["name"]), ("agent-chat", "read_crm"))
        self.assertEqual(tool["parentSpanId"], root["spanId"])
        session = next(attr["value"]["stringValue"] for attr in tool["attributes"]
                       if attr["key"] == "langfuse.session.id")
        self.assertEqual(session, f"viewer:{result['thread_id']}")
        serialized = json.dumps(payload, ensure_ascii=False)
        for private in ("Dữ liệu riêng", "C-42", "test-secret", self.viewer["Authorization"]):
            self.assertNotIn(private, serialized)

    @contextmanager
    def exported_spans(self):
        """Gom các span của mọi lần gửi trace: (tên, loại, kết quả)."""
        class Spans(list):
            sent = Event()

        spans = Spans()

        def post(url, **kwargs):
            for item in kwargs["json"]["resourceSpans"][0]["scopeSpans"][0]["spans"]:
                values = {a["key"]: a["value"]["stringValue"] for a in item["attributes"]}
                spans.append((item["name"], values["langfuse.observation.type"], values["agent.outcome"]))
            spans.sent.set()
            return httpx.Response(200, request=httpx.Request("POST", url))

        with patch.dict(os.environ, {"LANGFUSE_PUBLIC_KEY": "test-public", "LANGFUSE_SECRET_KEY": "test-secret"}), \
                patch("telemetry.httpx.post", post):
            yield spans

    def test_model_call_gets_its_own_span_that_is_not_a_tool(self):
        app.state.tools.local_demo = False
        http_client = httpx.Client
        reply = httpx.Response(200, json={"choices": [{"message": {"content": "xin chào"}}]})
        with (
            patch.dict(os.environ, {"AGENT_LITELLM_KEY": "test-virtual-key"}),
            patch("model_chat.httpx.Client", side_effect=lambda **kwargs: http_client(
                transport=httpx.MockTransport(lambda request: reply), **kwargs,
            )),
            self.exported_spans() as spans,
        ):
            self.chat("Xin chào")
        self.assertIn(("chat", "generation", "ok"), spans)
        self.assertNotIn("tool", [kind for _, kind, _ in spans])

    def test_failed_turn_is_still_traced(self):
        with self.exported_spans() as spans, patch.object(app.state.tools, "_call", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                self.client.post("/chat", json={"message": "Hạn mức của C-42?"}, headers=self.analyst)
            self.assertTrue(spans.sent.wait(5))
        self.assertIn(("agent-chat", "agent", "error"), spans)
        self.assertIn(("read_crm", "tool", "error"), spans)

    def test_slow_langfuse_does_not_delay_a_failed_turn(self):
        release, finished = Event(), Event()

        def slow_post(url, **kwargs):
            release.wait(5)
            finished.set()
            return httpx.Response(200, request=httpx.Request("POST", url))

        with patch.dict(os.environ, {"LANGFUSE_PUBLIC_KEY": "test-public", "LANGFUSE_SECRET_KEY": "test-secret"}), \
                patch("telemetry.httpx.post", slow_post), \
                patch.object(app.state.tools, "_call", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                self.client.post("/chat", json={"message": "Hạn mức của C-42?"}, headers=self.analyst)
            # Request đã trả về trong khi việc gửi trace còn treo, tức khóa thread đã được nhả.
            self.assertFalse(finished.is_set())
            release.set()
            self.assertTrue(finished.wait(5))

    def test_broken_trace_config_never_raises(self):
        with patch.dict(os.environ, {
            "LANGFUSE_PUBLIC_KEY": "test-public", "LANGFUSE_SECRET_KEY": "test-secret",
            "LANGFUSE_HOST": "http://langfuse-web:abc",
        }), self.assertLogs("telemetry", "WARNING"):
            send_trace("viewer:t", 1, 2, "error", [])

    def test_template_path_denial_is_traced(self):
        with self.exported_spans() as spans:
            result = self.chat("Tạo yêu cầu nâng hạn mức 1000 VND cho C-42, lý do thử", self.viewer)
        self.assertEqual(result["denied_tools"], ["create_credit_request"])
        self.assertIn(("create_credit_request", "tool", "denied"), spans)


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


class GatewayReadTest(unittest.IsolatedAsyncioTestCase):
    async def test_http_success_with_mcp_error_does_not_return_data(self):
        remote_name = "mcp_data-read_crm"
        session = SimpleNamespace(
            initialize=AsyncMock(),
            list_tools=AsyncMock(return_value=SimpleNamespace(
                tools=[SimpleNamespace(name=remote_name)],
            )),
            call_tool=AsyncMock(return_value=SimpleNamespace(isError=True)),
        )

        @asynccontextmanager
        async def transport(url, http_client):
            self.assertTrue(url.endswith("/mcp"))
            self.assertEqual(http_client.headers["x-mcp-mcp_data-authorization"], "Bearer user-token")
            self.assertEqual(http_client.headers["x-mcp-servers"], "mcp_data")
            yield None, None, None

        @asynccontextmanager
        async def connected(*_):
            yield session

        with (
            patch("tools.streamable_http_client", transport),
            patch("tools.ClientSession", connected),
            self.assertRaises(ToolUnavailable),
        ):
            await gateway_call("mcp_data", "read_crm", {}, "test-key", "Bearer user-token")
        session.call_tool.assert_awaited_once_with(remote_name, {})


class SandboxModelOutputTest(unittest.TestCase):
    def test_empty_stdout_instructs_model_to_print_results(self):
        tools = SimpleNamespace(call=lambda name, args: {"exit_code": 0, "stdout": ""})
        called, denied = [], []
        result = execute_tool(tools, "viewer", {"name": "run_python", "arguments": '{"code":"1 + 1"}'}, called, denied)
        self.assertIn("print()", result["error"])
        self.assertEqual(called, ["run_python"])


if __name__ == "__main__":
    unittest.main()
