"""Kafka -> bronze/cdc. Chỉ nối thêm; offset đã xử lý nằm trong lake nên chạy lại không trùng."""
import json
import os
import re
import time

import pyarrow as pa

from pipeline.lake import StepError

PREFIX = {"vin.crm.accounts": "C", "vin.erp.orders": "O", "vin.erp.credit_requests": "R"}
TOPICS = tuple(PREFIX)
CDC = pa.schema([("topic", pa.string()), ("offset_id", pa.int64()), ("key_id", pa.string()),
                 ("op", pa.string()), ("after_json", pa.string()), ("source_ms", pa.int64())])
REJECTED = pa.schema([("topic", pa.string()), ("offset_id", pa.int64()), ("reason", pa.string()),
                      ("key_raw", pa.string()), ("value_raw", pa.string())])
TOMBSTONE = "t"


def parse(topic, offset, key, value):
    """Trả (dòng bronze, None) hoặc (None, dòng quarantine) khi envelope sai."""
    try:
        key_id = json.loads(key)["id"]
        if not re.fullmatch(rf"{PREFIX[topic]}-\d+", key_id):
            raise ValueError(f"id sai dạng: {key_id}")
        row = {"topic": topic, "offset_id": offset, "key_id": key_id,
               "op": TOMBSTONE, "after_json": None, "source_ms": None}
        if value is None:
            return row, None
        envelope = json.loads(value)
        op, after = envelope["op"], envelope.get("after")
        if op not in ("c", "u", "d", "r"):
            raise ValueError(f"op không hợp lệ: {op}")
        if op != "d" and after["id"] != key_id:
            raise ValueError("after.id khác khóa")
        row.update(op=op, source_ms=int(envelope["source"]["ts_ms"]),
                   after_json=None if op == "d" else json.dumps(after, ensure_ascii=False))
        return row, None
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raw = [None if x is None else x.decode("utf-8", "replace") for x in (key, value)]
        return None, {"topic": topic, "offset_id": offset, "reason": f"{type(error).__name__}: {error}",
                      "key_raw": raw[0], "value_raw": raw[1]}


def read_kafka(done, timeout=120):
    """Đọc từ done+1 tới cuối mọi topic. Trả (messages, offset cuối) hoặc None nếu chưa đủ topic."""
    from confluent_kafka import Consumer, TopicPartition

    consumer = Consumer({"bootstrap.servers": os.environ["KAFKA_BOOTSTRAP"], "group.id": "day28-pipeline",
                         "enable.auto.commit": False, "auto.offset.reset": "error",
                         "allow.auto.create.topics": False})
    try:
        existing = consumer.list_topics(timeout=20).topics
        if any(topic not in existing for topic in TOPICS):
            return None
        for topic in TOPICS:
            if len(existing[topic].partitions) != 1:
                raise StepError(500, f"{topic} phải có đúng 1 partition để offset_id là duy nhất")

        def ends():
            return {t: consumer.get_watermark_offsets(TopicPartition(t, 0), timeout=20) for t in TOPICS}

        # Ba topic không có mốc chung. Chờ chúng đứng yên 1 giây để không bắt gặp đơn hàng
        # mà khách của nó còn đang trên đường tới (contract sẽ báo sai khóa ngoại).
        deadline = time.monotonic() + timeout
        marks = ends()
        for _ in range(10):
            time.sleep(1)
            previous, marks = marks, ends()
            if marks == previous:
                break

        start, last = [], {}
        for topic, (low, high) in marks.items():
            position = max(done.get(topic, -1) + 1, low)
            if high < position:
                raise StepError(500, f"{topic}: Kafka kết thúc ở offset {high} nhưng lake đã xử lý tới "
                                     f"{position - 1}. Volume Kafka bị tạo lại thì phải xóa cả bucket lake.")
            last[topic] = high - 1
            if position < high:
                start.append(TopicPartition(topic, 0, position))

        messages, waiting = [], {tp.topic for tp in start}
        if start:
            consumer.assign(start)
        while waiting:
            if time.monotonic() > deadline:
                raise StepError(503, "đọc Kafka quá hạn, lượt sau đọc lại từ offset cũ")
            for message in consumer.consume(1000, timeout=2):
                if message.error():
                    raise StepError(503, f"Kafka: {message.error()}")
                topic, offset = message.topic(), message.offset()
                if offset <= last[topic]:
                    messages.append((topic, offset, message.key(), message.value()))
                if offset >= last[topic]:
                    waiting.discard(topic)
        return messages, last
    finally:
        consumer.close()


def pending(lake, offsets, contract_sha):
    """Có dữ liệu đã vào Bronze nhưng chưa được công bố, cũng chưa bị contract từ chối?

    Cần cho trường hợp bước sau hỏng hạ tầng: lượt kế tiếp không có sự kiện mới vẫn phải chạy tiếp.
    """
    if offsets == lake.get_json("manifests/latest.json", {}).get("offsets"):
        return False
    verdict = lake.get_json("contracts/latest.json", {})
    rejected = verdict.get("ok") is False and verdict["offsets"] == offsets \
        and verdict["contract_sha"] == contract_sha
    return not rejected


def run(lake, lineage, contract_sha, metrics, read=read_kafka):
    done = lake.get_json("state/offsets.json", {})
    batch = read(done)
    if batch is None:
        lineage.discard = True
        return {"changed": False, "rows": 0, "reason": "chưa đủ 3 topic vin.*"}
    messages, last = batch

    # Lượt trước có thể đã ghi bảng nhưng chết trước khi ghi offsets.json: bỏ dòng đã có.
    seen = set()
    if messages:
        for name in ("bronze/cdc", "quarantine/cdc"):
            table = lake.read(name)
            if table is not None:
                seen |= set(zip(table["topic"].to_pylist(), table["offset_id"].to_pylist()))
    good, bad = [], []
    for topic, offset, key, value in messages:
        if (topic, offset) not in seen:
            row, rejected = parse(topic, offset, key, value)
            good.append(row) if row else bad.append(rejected)
    if bad:
        lake.append("quarantine/cdc", pa.Table.from_pylist(bad, REJECTED))
        metrics.contract_failure.labels("cdc_envelope").inc(len(bad))
    if good:
        lake.append("bronze/cdc", pa.Table.from_pylist(good, CDC))
    if last != done:
        lake.put_json("state/offsets.json", last)

    resumed = not good and lake.table("bronze/cdc") is not None and pending(lake, last, contract_sha)
    changed = bool(good) or resumed
    lineage.discard = not changed and not bad
    lineage.outputs["bronze/cdc"] = {"rows": len(good)}
    return {"changed": changed, "rows": len(good), "quarantined": len(bad), "resumed": resumed,
            "offsets": last}
