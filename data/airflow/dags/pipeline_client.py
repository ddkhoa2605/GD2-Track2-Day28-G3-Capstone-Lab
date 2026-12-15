"""Gọi một bước của pipeline qua HTTP. Dữ liệu không đi qua Airflow."""
import os

import requests
from airflow.exceptions import AirflowException, AirflowFailException


def run_step(step, run_id, **_):
    response = requests.post(
        f"{os.environ['PIPELINE_URL']}/steps/{step}", json={"airflow_run_id": run_id},
        headers={"Authorization": f"Bearer {os.environ['PIPELINE_TOKEN']}"}, timeout=300)
    print(step, response.status_code, response.text[:4000])
    if response.status_code == 422:
        raise AirflowFailException(f"{step}: dữ liệu vi phạm contract, không retry")
    if not response.ok:
        raise AirflowException(f"{step}: HTTP {response.status_code}")
    return response.json()["changed"]
