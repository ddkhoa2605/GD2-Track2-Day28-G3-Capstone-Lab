import os
from secrets import compare_digest
from threading import BoundedSemaphore
from typing import Annotated

import docker
from fastapi import Depends, FastAPI, HTTPException, Response, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest
from pydantic import BaseModel, StringConstraints
from requests.exceptions import RequestException

from runner import run_python

app = FastAPI()
bearer = HTTPBearer(auto_error=False)
runs = Counter("day28_sandbox_runs_total", "Sandbox executions", ["outcome"])
slots = BoundedSemaphore(2)


class Run(BaseModel):
    code: Annotated[str, StringConstraints(min_length=1, max_length=8000)]


def authorized(credentials: HTTPAuthorizationCredentials | None = Security(bearer)):
    token = os.getenv("SANDBOX_TOKEN")
    if not token or credentials is None or not compare_digest(credentials.credentials.encode(), token.encode()):
        raise HTTPException(401, "Sandbox token không hợp lệ")


def execute(code):
    if not slots.acquire(blocking=False):
        raise HTTPException(503, "Sandbox đang bận")
    try:
        return run_python(code)
    except (docker.errors.DockerException, RequestException) as exc:
        raise HTTPException(503, "Docker hoặc image sandbox chưa sẵn sàng") from exc
    finally:
        slots.release()


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/run", dependencies=[Depends(authorized)])
def run(body: Run):
    try:
        result = execute(body.code)
    except HTTPException:
        runs.labels("error").inc()
        raise
    outcome = "timeout" if result["timed_out"] else "ok" if result["exit_code"] == 0 else "error"
    runs.labels(outcome).inc()
    return result


@app.get("/probe", dependencies=[Depends(authorized)])
def probe():
    result = execute("import platform; print(platform.release())")
    if result["exit_code"] != 0:
        raise HTTPException(503, "Không đo được runtime sandbox")
    return {"kernel": result["stdout"].strip(), "runtime": result["runtime"]}


@app.get("/metrics", dependencies=[Depends(authorized)])
def metrics():
    return Response(generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST})
