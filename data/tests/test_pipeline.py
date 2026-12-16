"""Kiểm thử logic pipeline trên lake cục bộ, không cần Kafka/MinIO/Postgres. Cách chạy: data/README.md."""
import json
import re
from types import SimpleNamespace

import pytest

from generator.generate import CAPS, checksums, generate
from pipeline import bronze, contract, documents, gold, lineage, metrics, publish, silver
from pipeline.lake import Lake, StepError

A, O, R = bronze.TOPICS
SHA = contract.load("silver")[1]


class System:
    """Ba topic giả và một lượt DAG."""

    def __init__(self, path):
        self.lake, self.topics, self.serving = Lake(str(path / "lake")), {t: [] for t in bronze.TOPICS}, {}
        self.account("C-1", 100_000_000), self.account("C-2", 200_000_000)
        self.order("O-1", "C-1", 5_000_000, "confirmed"), self.order("O-2", "C-1", 7_000_000, "paid")
        self.send(R, "R-1", "r", {"account_id": "C-1", "requested_vnd": 9, "reason": "x",
                                  "status": "submitted", "idempotency_key": "k1"})

    def raw(self, topic, key, value):
        self.topics[topic].append((key, value))

    def send(self, topic, key, op, after=None):
        after = after and {"id": key, "updated_at": "2026-12-15T01:02:03Z", **after}
        self.raw(topic, json.dumps({"id": key}).encode(), json.dumps(
            {"op": op, "before": None, "after": after, "source": {"ts_ms": 1}}).encode())

    def account(self, key, credit, op="c"):
        self.send(A, key, op, {"display_name": "Công ty A", "region": "Tây Nguyên", "segment": "sme",
                               "status": "active", "credit_vnd": credit})

    def order(self, key, account, amount, status):
        self.send(O, key, "c", {"account_id": account, "amount_vnd": amount, "status": status})

    def read(self, done):
        messages = [(t, i, k, v) for t, rows in self.topics.items()
                    for i, (k, v) in enumerate(rows) if i > done.get(t, -1)]
        return messages, {t: len(rows) - 1 for t, rows in self.topics.items()}

    def write(self, rows, version, published_at):
        self.serving = {row["account_id"]: {**row, "gold_version": version} for row in rows}

    def step(self, name):
        calls = {"bronze": lambda run: bronze.run(self.lake, run, SHA, metrics, self.read),
                 "silver": lambda run: silver.run(self.lake, run),
                 "contract": lambda run: contract.run(self.lake, run, metrics),
                 "gold": lambda run: gold.run(self.lake, run),
                 "publish": lambda run: publish.run(self.lake, run, self.write)}
        with lineage.track(self.lake, name, "test") as run:
            return calls[name](run)

    def dag(self):
        if not self.step("bronze")["changed"]:
            return "skipped"
        for name in ("silver", "contract", "gold", "publish"):
            self.step(name)
        return self.manifest["gold_version"]

    @property
    def manifest(self):
        return self.lake.get_json("manifests/latest.json")


@pytest.fixture
def system(tmp_path):
    system = System(tmp_path)
    assert system.dag() == 0
    return system


def test_generator_is_deterministic_and_within_spec():
    data = generate(7)
    assert checksums(data) == checksums(generate(7)) != checksums(generate(8))
    accounts = {a["id"]: a for a in data["accounts"]}
    assert len(accounts) >= 200 and len(data["orders"]) >= 2000 and len(data["credit_requests"]) >= 300
    assert len({a["region"] for a in accounts.values()}) == 8
    assert all(a["credit_vnd"] <= CAPS[a["segment"]] for a in accounts.values())
    assert all(o["account_id"] in accounts for o in data["orders"] + data["credit_requests"])


def test_gold_counts_only_confirmed_orders(system):
    assert system.serving["C-1"]["confirmed_total_vnd"] == 5_000_000
    assert system.serving["C-1"]["confirmed_orders"] == 1
    assert system.serving["C-1"]["open_credit_requests"] == 1
    assert system.serving["C-2"]["confirmed_total_vnd"] == 0


def test_replay_keeps_bronze_rows_and_gold_version(system):
    rows = system.lake.table("bronze/cdc").count()
    assert system.dag() == "skipped"
    for name in ("silver", "contract", "gold", "publish"):
        system.step(name)
    # Mất file offset: đọc lại toàn bộ topic nhưng không nhân đôi dòng
    system.lake.put_json("state/offsets.json", {})
    system.step("bronze")
    assert system.lake.table("bronze/cdc").count() == rows
    assert system.manifest["gold_version"] == 0


def test_update_and_delete_reach_gold(system):
    system.account("C-1", 150_000_000, "u")
    system.send(A, "C-2", "d")
    system.raw(A, b'{"id": "C-2"}', None)
    assert system.dag() == 1
    assert set(system.serving) == {"C-1"} and system.serving["C-1"]["credit_vnd"] == 150_000_000


def test_over_cap_blocks_publish_until_source_is_fixed(system):
    before = system.manifest
    system.account("C-1", CAPS["sme"] + 1, "u")
    with pytest.raises(StepError) as error:
        system.dag()
    assert error.value.status == 422
    assert error.value.detail["failed"][0]["check"] == "accounts_credit_within_segment_cap"
    quarantined = system.lake.get_json(error.value.detail["quarantine"])
    assert quarantined["failed"][0]["sample"][0]["id"] == "C-1"
    with pytest.raises(StepError):
        system.step("gold")  # gọi thẳng cũng không vượt được contract
    assert system.manifest == before and system.dag() == "skipped"
    assert lineage.recent(system.lake, 1)[0]["eventType"] == "FAIL"
    system.account("C-1", 120_000_000, "u")
    assert system.dag() == 1 and system.serving["C-1"]["credit_vnd"] == 120_000_000


def test_next_run_resumes_when_a_later_step_crashed(system):
    system.account("C-1", 130_000_000, "u")
    system.step("bronze")  # Silver hỏng hạ tầng ở lượt này
    assert system.dag() == 1 and system.serving["C-1"]["credit_vnd"] == 130_000_000


@pytest.mark.parametrize("key, value", [
    (None, b"{}"), (b'{"id": "X-1"}', None), (b'{"id": "C-1"}', b"rac"), (b'{"id": "C-1"}', b"[]"),
    (b'{"id": "C-1"}', b'{"op": "z", "source": {"ts_ms": 1}}'),
    (b'{"id": "C-1"}', b'{"op": "u", "after": {"id": "C-2"}, "source": {"ts_ms": 1}}')])
def test_bad_envelope_is_quarantined_once(system, key, value):
    rows = system.lake.table("bronze/cdc").count()
    system.raw(A, key, value)
    assert system.step("bronze")["quarantined"] == 1
    assert system.step("bronze")["quarantined"] == 0
    assert system.lake.table("bronze/cdc").count() == rows
    assert system.lake.table("quarantine/cdc").count() == 1


def test_contract_has_enough_checks_and_catches_orphan_order(system):
    assert contract.evaluate(contract.load("silver")[0], silver.snapshot(system.lake)[1])[0] >= 15
    system.order("O-9", "C-404", 1, "confirmed")
    with pytest.raises(StepError) as error:
        system.dag()
    assert [f["check"] for f in error.value.detail["failed"]] == ["orders_account_exists"]


def test_lineage_events_carry_row_counts(system):
    events = lineage.recent(system.lake, 50)
    assert [e["eventType"] for e in events[:2]] == ["COMPLETE", "START"]
    complete = {e["job"]["name"]: e for e in events if e["eventType"] == "COMPLETE"}
    assert len(complete) == 5
    assert all(o["outputFacets"]["outputStatistics"]["rowCount"] for e in complete.values() for o in e["outputs"])


def test_documents_add_change_revert_remove_and_reject(tmp_path, monkeypatch):
    lake, source = Lake(str(tmp_path / "lake")), tmp_path / "documents.json"
    monkeypatch.setenv("DOCUMENTS_PATH", str(source))

    def doc(key, content="nội dung", role="viewer"):
        return {"id": key, "title": "t", "category": "credit", "min_role": role, "content": content}

    def ingest(*docs):
        source.write_text(json.dumps(docs), encoding="utf-8")
        run = SimpleNamespace(outputs={}, discard=False)
        result = documents.bronze(lake, run, metrics)
        documents.silver(lake, run, metrics)
        return result, {r["doc_id"]: r["content"] for r in lake.read("silver/documents").to_pylist()}, run

    one, two = doc("DOC-G3-01"), doc("DOC-G3-02")
    assert ingest(one, two)[0]["rows"] == 2
    assert ingest(doc("DOC-G3-01", "mới"), two)[1]["DOC-G3-01"] == "mới"
    assert ingest(one, two)[1]["DOC-G3-01"] == "nội dung"
    result, current, run = ingest(one)
    assert result["rows"] == 1 and set(current) == {"DOC-G3-01"}
    assert documents.check(lake, run, metrics)["ok"]
    assert ingest(one)[0]["resumed"]  # chưa embed xong nên lượt sau vẫn phải chạy
    _, _, run = ingest(one, one, doc("DOC-G3-03", role="boss"), {"title": "không có id"})
    with pytest.raises(StepError) as error:
        documents.check(lake, run, metrics)
    assert {f["check"] for f in error.value.detail["failed"]} >= {"documents_id_format", "documents_min_role_valid"}


def test_seed_ids_match_envelope_rule():
    data = generate(28)
    for topic, name in zip(bronze.TOPICS, data):
        assert all(re.fullmatch(rf"{bronze.PREFIX[topic]}-\d+", row["id"]) for row in data[name])
