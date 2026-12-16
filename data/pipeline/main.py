"""API pipeline (cổng nội bộ 8000, host 28116). Airflow gọi /steps/*, mcp-data đọc các GET."""
import logging
import os
import secrets
import threading
from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel

from pipeline import bronze, contract, documents, gold, lineage, metrics, publish, silver
from pipeline.lake import Lake, StepError

log = logging.getLogger("uvicorn.error")
TOKEN = os.environ["PIPELINE_TOKEN"]
if not TOKEN:
    raise RuntimeError("PIPELINE_TOKEN rỗng: chạy make env")
TABLES = ("bronze/cdc", "bronze/documents", "silver/accounts", "silver/orders", "silver/credit_requests",
          "silver/documents", "gold/account_facts", "gold/region_summary", "quarantine/cdc")
STEPS = {
    "bronze": lambda lake, run: bronze.run(lake, run, contract.load("silver")[1], metrics),
    "silver": silver.run,
    "contract": lambda lake, run: contract.run(lake, run, metrics),
    "gold": gold.run,
    "publish": publish.run,
    "docs_bronze": lambda lake, run: documents.bronze(lake, run, metrics),
    "docs_silver": lambda lake, run: documents.silver(lake, run, metrics),
    "docs_contract": lambda lake, run: documents.check(lake, run, metrics),
    "docs_embed": lambda lake, run: documents.embed(lake, run, metrics),
}
# Một tiến trình ghi duy nhất: hai lượt gọi chồng nhau (retry, gọi tay) phải xếp hàng.
locks = {"cdc": threading.Lock(), "docs": threading.Lock()}


def refresh_gauges(manifest):
    if manifest:
        metrics.gold_version.set(manifest["gold_version"])
        metrics.published.set(datetime.fromisoformat(manifest["published_at"]).timestamp())
        metrics.cdc_delay.set(manifest["cdc_delay_seconds"])


@asynccontextmanager
async def lifespan(app):
    app.state.lake = Lake(os.environ.get("LAKE_URI", "s3://lake"))
    refresh_gauges(app.state.lake.get_json("manifests/latest.json"))
    yield


def authorize(credentials: HTTPAuthorizationCredentials | None = Depends(HTTPBearer(auto_error=False))):
    given = credentials.credentials if credentials else ""
    if not secrets.compare_digest(given.encode(), TOKEN.encode()):
        raise HTTPException(401, "thiếu hoặc sai PIPELINE_TOKEN", {"WWW-Authenticate": "Bearer"})


app = FastAPI(title="day28 pipeline", lifespan=lifespan)
secured = [Depends(authorize)]


class StepRequest(BaseModel):
    airflow_run_id: str = "manual"


def get_lake(request: Request):
    return request.app.state.lake


def get_manifest(lake: Lake = Depends(get_lake)):
    manifest = lake.get_json("manifests/latest.json")
    if manifest is None:
        raise HTTPException(404, "Gold chưa được công bố lần nào")
    return manifest


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/metrics", dependencies=secured)
def read_metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/steps/{step}", dependencies=secured)
def run_step(step: str, body: StepRequest, lake: Lake = Depends(get_lake)):
    if step not in STEPS:
        raise HTTPException(404, f"không có bước {step}")
    with locks["docs" if step.startswith("docs_") else "cdc"]:
        try:
            with lineage.track(lake, step, body.airflow_run_id) as run:
                result = STEPS[step](lake, run)
        except StepError as error:
            metrics.steps.labels(step, "failed" if error.status == 422 else "error").inc()
            log.warning("bước %s dừng (%s): %s", step, error.status, error)
            return JSONResponse(error.detail, error.status)
        except Exception as error:
            metrics.steps.labels(step, "error").inc()
            log.exception("bước %s lỗi", step)
            return JSONResponse({"message": f"{step}: {type(error).__name__}"}, 500)
        metrics.steps.labels(step, "ok").inc()
        if step == "publish":
            refresh_gauges(lake.get_json("manifests/latest.json"))
        return {"step": step, **result}


@app.get("/publication", dependencies=secured)
def publication(manifest: dict = Depends(get_manifest)):
    return manifest


@app.get("/facts/{account_id}", dependencies=secured)
def facts(account_id: str, manifest: dict = Depends(get_manifest), lake: Lake = Depends(get_lake)):
    version = manifest["gold_version"]
    rows = lake.table("gold/account_facts", version).to_pyarrow_table(
        filters=[("account_id", "=", account_id)]).to_pylist()
    if not rows:
        raise HTTPException(404, f"{account_id} không có trong Gold version {version}")
    return {**rows[0], "gold_version": version, "published_at": manifest["published_at"]}


@app.get("/gold/region_summary", dependencies=secured)
def region_summary(manifest: dict = Depends(get_manifest), lake: Lake = Depends(get_lake)):
    rows = lake.read("gold/region_summary", manifest["region_summary_version"])
    return {"gold_version": manifest["gold_version"], "published_at": manifest["published_at"],
            "rows": rows.sort_by("region").to_pylist()}


@app.get("/tables", dependencies=secured)
def tables(lake: Lake = Depends(get_lake)):
    found = {name: lake.table(name) for name in TABLES}
    return {"tables": {name: {"version": table.version(), "rows": table.count()}
                       for name, table in found.items() if table is not None}}


@app.get("/lineage/events", dependencies=secured)
def lineage_events(limit: int = Query(20, ge=1, le=200), lake: Lake = Depends(get_lake)):
    manifest = lake.get_json("manifests/latest.json", {})
    return {"gold_version": manifest.get("gold_version"), "events": lineage.recent(lake, limit)}
