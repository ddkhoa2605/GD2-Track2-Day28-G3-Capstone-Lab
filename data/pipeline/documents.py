"""Tài liệu chính sách: file JSON -> bronze/silver/contract -> embed qua LiteLLM -> Qdrant `docs`."""
import hashlib
import json
import math
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pyarrow as pa

from pipeline import contract
from pipeline.lake import StepError, query

COLLECTION, DIMENSIONS, BATCH = "docs", 384, 16
RECIPE = "mean(title, content)"  # đổi cách tạo vector thì đổi tên này để mọi tài liệu được embed lại
FIELDS = ("title", "category", "min_role", "content")
BRONZE = pa.schema([("seq", pa.int64()), ("doc_id", pa.string()), ("op", pa.string()),
                    ("revision", pa.string()), ("document_json", pa.string()), ("ingested_at", pa.string())])
LATEST = """SELECT * EXCLUDE n FROM (
    SELECT *, row_number() OVER (PARTITION BY doc_id ORDER BY seq DESC) AS n FROM docs) WHERE n = 1 AND op <> 'd'"""


def read_source():
    path = Path(os.environ["DOCUMENTS_PATH"])
    if not path.is_file():
        raise StepError(503, f"thiếu {path.name}: chạy data/generator/documents.py (Khánh)")
    try:
        documents = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        raise StepError(422, f"{path.name} không phải JSON hợp lệ") from error
    if not isinstance(documents, list) or not all(isinstance(d, dict) for d in documents):
        raise StepError(422, f"{path.name} phải là mảng các tài liệu")
    source = {}
    for index, document in enumerate(documents):
        doc_id = str(document.get("id") or f"(thiếu id, vị trí {index})")
        while doc_id in source:
            doc_id += "#trùng"  # không âm thầm ghi đè: contract sẽ từ chối id này
        source[doc_id] = json.dumps(document, ensure_ascii=False, sort_keys=True)
    return source


def revision(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def fingerprint(revisions):
    return revision(json.dumps(sorted(revisions)))


def bronze(lake, lineage, metrics):
    source = read_source()
    table = lake.read("bronze/documents")
    current, seq = {}, 0
    if table is not None:
        current = {row["doc_id"]: row["revision"] for row in query(LATEST, docs=table).to_pylist()}
        seq = max(table["seq"].to_pylist())
    new = [{"doc_id": doc_id, "op": "u", "revision": revision(text), "document_json": text}
           for doc_id, text in source.items() if current.get(doc_id) != revision(text)]
    new += [{"doc_id": doc_id, "op": "d", "revision": "", "document_json": None}
            for doc_id in sorted(current.keys() - source.keys())]
    if new:
        now = datetime.now(timezone.utc).isoformat()
        rows = [{"seq": seq + i, "ingested_at": now, **row} for i, row in enumerate(new, 1)]
        lake.append("bronze/documents", pa.Table.from_pylist(rows, BRONZE))

    # Như bronze CDC: embed lỗi ở lượt trước thì lượt này chạy tiếp dù tài liệu không đổi.
    mark = fingerprint(map(revision, source.values()))
    verdict = lake.get_json("contracts/documents-latest.json", {})
    rejected = verdict.get("ok") is False and verdict["fingerprint"] == mark \
        and verdict["contract_sha"] == contract.load("documents")[1]
    state = lake.get_json("state/documents.json", {})
    indexed = (state.get("fingerprint"), state.get("recipe")) == (mark, RECIPE)
    resumed = not new and not rejected and not indexed
    lineage.discard = not new and not resumed
    lineage.outputs["bronze/documents"] = {"rows": len(new)}
    return {"changed": bool(new) or resumed, "rows": len(new), "resumed": resumed}


def silver(lake, lineage, metrics):
    table = lake.read("bronze/documents")
    if table is None:
        raise StepError(409, "bronze/documents chưa có dữ liệu")
    fields = ", ".join(f"json_extract_string(document_json, '$.{f}') AS {f}" for f in FIELDS)
    data = query(f"SELECT doc_id, {fields}, revision FROM ({LATEST})", docs=table)
    version = lake.overwrite("silver/documents", data, "doc_id")
    lineage.outputs["silver/documents"] = {"rows": data.num_rows, "version": version}
    return {"changed": True, "rows": data.num_rows, "version": version}


def read_silver(lake):
    data = lake.read("silver/documents")
    if data is None:
        raise StepError(409, "silver/documents chưa có dữ liệu")
    return data, fingerprint(data["revision"].to_pylist())


def check(lake, lineage, metrics):
    data, mark = read_silver(lake)
    result = contract.enforce(lake, "documents", {"documents": data}, {"fingerprint": mark}, metrics,
                              "contracts/documents-latest.json")
    lineage.outputs["contracts/documents"] = {"rows": result["checks"]}
    return result


def call(client, method, path, ok=(200,), **kwargs):
    try:
        response = client.request(method, path, **kwargs)
    except httpx.HTTPError as error:
        raise StepError(503, f"{client.base_url.host}: {type(error).__name__}") from error
    if response.status_code not in ok:
        raise StepError(502, f"{client.base_url.host} {method} {path} trả {response.status_code}")
    return response


def embed_texts(texts):
    headers = {"Authorization": f"Bearer {os.environ['LITELLM_KEY']}"}
    vectors = []
    with httpx.Client(base_url=os.environ["LITELLM_URL"], headers=headers, timeout=120) as client:
        for start in range(0, len(texts), BATCH):
            data = call(client, "POST", "/v1/embeddings",
                        json={"model": "embed", "input": texts[start:start + BATCH]}).json()["data"]
            vectors += [item["embedding"] for item in sorted(data, key=lambda item: item["index"])]
    if len(vectors) != len(texts) or any(len(v) != DIMENSIONS for v in vectors):
        raise StepError(502, f"alias embed phải trả {len(texts)} vector {DIMENSIONS} chiều")
    return vectors


def document_vectors(rows):
    """Trung bình vector tiêu đề và nội dung: nội dung dài không lấn át tiêu đề khớp với câu hỏi."""
    vectors = embed_texts([row["title"] for row in rows] + [row["content"] for row in rows])
    units = [[x / math.hypot(*vector) for x in vector] for vector in vectors]
    return [[(a + b) / 2 for a, b in zip(title, content)]
            for title, content in zip(units[:len(rows)], units[len(rows):])]


def embed(lake, lineage, metrics):
    data, mark = read_silver(lake)
    verdict = lake.get_json("contracts/documents-latest.json", {})
    if not verdict.get("ok") or verdict["fingerprint"] != mark:
        raise StepError(409, "tài liệu hiện tại chưa đạt contract, không embed")
    rows = data.to_pylist()
    points = [{"id": str(uuid.uuid5(uuid.NAMESPACE_URL, row["doc_id"])), "vector": vector, "payload": row}
              for row, vector in zip(rows, document_vectors(rows))]
    with httpx.Client(base_url=os.environ["QDRANT_URL"], timeout=60,
                      headers={"api-key": os.environ["QDRANT_API_KEY"]}) as client:
        path = f"/collections/{COLLECTION}"
        found = call(client, "GET", path, ok=(200, 404))
        if found.status_code == 404:
            call(client, "PUT", path, json={"vectors": {"size": DIMENSIONS, "distance": "Cosine"}})
        elif found.json()["result"]["config"]["params"]["vectors"].get("size") != DIMENSIONS:
            raise StepError(500, f"collection {COLLECTION} đang có số chiều khác {DIMENSIONS}")
        for field in ("doc_id", "category", "min_role"):
            call(client, "PUT", f"{path}/index?wait=true", json={"field_name": field, "field_schema": "keyword"})
        call(client, "PUT", f"{path}/points?wait=true", json={"points": points})
        call(client, "POST", f"{path}/points/delete?wait=true",
             json={"filter": {"must_not": [{"has_id": [point["id"] for point in points]}]}})
    lake.put_json("state/documents.json", {"fingerprint": mark, "recipe": RECIPE, "documents": len(points),
                                           "embedded_at": datetime.now(timezone.utc).isoformat()})
    lineage.outputs["qdrant/docs"] = {"rows": len(points)}
    return {"changed": True, "rows": len(points)}
