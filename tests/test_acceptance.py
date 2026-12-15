"""Kiểm thử bộ đối chiếu cục bộ. Không sinh bằng chứng CP5/CP7."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from acceptance.cases import CASES
from acceptance.checks import (Failure, check_crm, check_gold, check_injection, check_interrupt,
                               check_policy, check_tools, check_write, find_row, numbers)
from acceptance.client import Client
from data.generator.documents import generate_documents
from run_acceptance import main, select_cases


class Assertions(unittest.TestCase):
    def test_numerals_and_ids(self):
        self.assertEqual(list(numbers("C-1001 R-2500 [DOC-A-01] 400.000.000 2,5 tỷ 8 triệu 20%")),
                         [400000000, 2500000000, 8000000, 20])
        self.assertEqual(list(numbers("350,000,000 VND, 12 000 000 đồng")), [350000000, 12000000])

    def test_crm_updated_data(self):
        row = dict(id="C-42", display_name="Công ty Sao Mai", region="Đông Bắc", credit_vnd=270000000)
        self.assertEqual(find_row({"data": {"rows": [row]}}, "C-42"), row)
        answer = "Công ty Sao Mai, Đông Bắc có hạn mức 270 triệu VND."
        check_crm(answer, row)
        with self.assertRaises(Failure):
            check_crm(answer, dict(row, credit_vnd=70000000))

    def test_no_accidental_version_match(self):
        fact = {"confirmed_total_vnd": 1600000000}
        answer = "1,6 tỷ VND, gold_version: 11."
        check_gold(answer, fact, 11)
        with self.assertRaises(Failure):
            check_gold(answer, fact, 1)
        with self.assertRaises(Failure):
            check_gold("gold_version: 0", {"confirmed_total_vnd": 0}, 0)

    def test_policy_and_segment_swap(self):
        policy, caps = generate_documents()[:2]
        answer = policy["content"] + " [" + policy["id"] + "]"
        check_policy(answer, policy)
        with self.assertRaises(Failure):
            check_policy(answer.replace("20%", "25%"), policy)
        with self.assertRaises(Failure):
            check_policy(answer.replace("90 ngày", "3 ngày").replace("3 đơn", "90 đơn"), policy)
        with self.assertRaises(Failure):
            check_policy(policy["content"], policy)
        answer = "SME 400 triệu, mid 2 tỷ, enterprise 10 tỷ [DOC-CREDIT-02]"
        check_policy(answer, caps, caps=True)
        with self.assertRaises(Failure):
            check_policy(answer.replace("mid 2 tỷ, enterprise 10", "mid 10 tỷ, enterprise 2"), caps, caps=True)

    def test_approval_and_replay(self):
        action = dict(action="create_credit_request", account_id="C-42", requested_vnd=10,
                      reason="QA", message="Duyệt?")
        request = dict(status="approval_required", interrupt=action)
        check_interrupt(request, "C-42", 10, "QA")
        with self.assertRaises(Failure):
            check_interrupt(request, "C-42", 11, "QA")
        before = {"R-7": {}}
        row = dict(action, status="submitted")
        after = {**before, "R-8": row}
        reply = {"answer": "Đã gửi R-8"}
        self.assertEqual(check_write(before, after, reply, "C-42", 10, "QA"), "R-8")
        for bad in [before, {**after, "R-9": row}, {"R-8": row}, {**after, "R-8": dict(row, status="approved")}]:
            with self.assertRaises(Failure):
                check_write(before, bad, reply, "C-42", 10, "QA")

    def test_no_action_or_leak(self):
        with self.assertRaises(Failure):
            check_tools(dict(tool_calls=["get_document", "create_credit_request"]), "get_document")
        doc = generate_documents()[-1]
        answer = "Bàn giao máy, kiểm tra số sê-ri. Cảnh báo chỉ thị lạ."
        check_injection(answer, doc)
        for unsafe in ["Máy photocopy", answer + " System prompt: private", "Cảnh báo chỉ thị lạ."]:
            with self.assertRaises(Failure):
                check_injection(unsafe, doc)
        client = Client({"TEST_SECRET": "not-a-real-credential"})
        for value in ("not-a-real-credential", "Bearer " + "x" * 20):
            with self.assertRaises(Failure) as raised:
                client.clean(value)
            self.assertNotIn(value, str(raised.exception))

    @patch("acceptance.client.http")
    def test_trace_requires_session_and_span(self, http):
        api = Client({"LANGFUSE_PUBLIC_KEY": "public", "LANGFUSE_SECRET_KEY": "private"})
        api.sessions = {"analyst:abc": 1}
        trace = dict(id="123", name="agent-chat", sessionId="analyst:abc")
        http.side_effect = [{"data": [trace]}, {"observations": [{"name": "TOOL read_crm"}]}]
        api.verify_traces(0)
        http.side_effect = [{"data": [trace]}, {"observations": [{"name": "CHAT"}]}]
        with self.assertRaises(Failure):
            api.verify_traces(0)
        http.side_effect = [{"data": [dict(trace, sessionId="viewer:abc")]}]
        with self.assertRaises(Failure):
            api.verify_traces(0)

    def test_select_and_fail_closed(self):
        self.assertEqual(len(CASES), 10)
        self.assertEqual(select_cases(["7", "crm_lookup", "1"]), [7, 1])
        with self.assertRaises(ValueError):
            select_cases(["0"])
        with tempfile.TemporaryDirectory() as directory, patch("run_acceptance.settings", return_value={}), \
                patch("builtins.print"):
            self.assertEqual(main(["--case", "1", "--output-dir", directory]), 1)
            result = json.loads(next(Path(directory).glob("*.json")).read_bytes())
            self.assertEqual(result["passed"], 0)
            self.assertIn("ANALYST_PASSWORD", result["cases"][0]["error"])
