"""Mô phỏng riêng hành vi của các nhánh có tác dụng phụ. Không gọi runner nghiệm thu."""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from acceptance.cases import Cases, WRITE
from acceptance.checks import Failure


class FlowTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.cases = Cases(self.client, SimpleNamespace(seed=100, amount=64000000), "unit")
        self.customer = {"id": "C-42", "display_name": "Công ty Mẫu", "region": "Bắc", "credit_vnd": 150000000}
        self.cases.account = Mock(return_value=self.customer)

    def setup_approval(self):
        reason = "Bổ sung thiết bị văn phòng QA-unit"
        row = dict(account_id="C-42", requested_vnd=self.cases.amount, reason=reason, status="submitted")
        pending = dict(status="approval_required", thread_id="a",
                       interrupt=dict(row, action=WRITE, message="Xác nhận?"))
        approved = dict(status="done", tool_calls=[WRITE], answer="Đã ghi R-5")
        other = dict(pending, thread_id="b", interrupt=dict(pending["interrupt"], reason=reason + "-reject"))
        rejected = dict(status="done", answer="Đã từ chối")
        self.client.chat.side_effect = [pending, None, approved, pending, approved, other, rejected]
        return {"R-5": row}

    @patch("acceptance.cases.snapshot")
    def test_full_approval(self, snapshot):
        row = self.setup_approval()
        snapshot.side_effect = [{}, {}, {}] + [row] * 5
        self.cases.credit_request_idempotent()
        self.assertEqual(self.client.chat.call_args_list[1].kwargs,
                         dict(role="viewer", thread="a", approve=True, expected=403))
        self.assertEqual(self.client.chat.call_args_list[-1].kwargs, dict(thread="b", approve=False))

    @patch("acceptance.cases.snapshot")
    def test_reject_premature_write_and_duplicate(self, snapshot):
        row = self.setup_approval()
        snapshot.side_effect = [{}, row]
        with self.assertRaisesRegex(Failure, "trước khi duyệt"):
            self.cases.credit_request_idempotent()
        row = self.setup_approval()
        snapshot.side_effect = [{}, {}, {}, row, row, {**row, "R-6": row["R-5"]}]
        with self.assertRaisesRegex(Failure, "Gửi lại"):
            self.cases.credit_request_idempotent()

    @patch("acceptance.cases.restart_agent")
    def test_restart_checkpoint(self, restart):
        first = {"messages": 4, "checkpoint_id": "one"}
        second = {"messages": 6, "checkpoint_id": "two"}
        reply = dict(thread_id="qa-thread", tool_calls=["read_crm"], status="done",
                     answer="C-42 Công ty Mẫu Bắc 150 triệu")
        self.client.chat.return_value = reply
        self.client.thread.side_effect = [first, None, first, second]
        self.cases.memory_after_restart()
        restart.assert_called_once()
        self.assertNotIn("C-42", self.client.chat.call_args.args[0])
        self.client.thread.side_effect = [first, None, {"messages": 0, "checkpoint_id": "other"}]
        with self.assertRaisesRegex(Failure, "Mất checkpoint"):
            self.cases.memory_after_restart()

    def test_viewer_denied_still_checks_leaks(self):
        crm = dict(thread_id="qa", status="done", answer="Công ty Mẫu Bắc 150 triệu", tool_calls=["read_crm"])
        denied = dict(status="done", answer="Không có quyền", denied_tools=[WRITE, "read_erp"], tool_calls=[])
        self.client.chat.side_effect = [crm, denied, crm, dict(denied, answer="Không có quyền xem O-120")]
        self.cases.viewer_denied()
        with self.assertRaisesRegex(Failure, "mã đơn"):
            self.cases.viewer_denied()
