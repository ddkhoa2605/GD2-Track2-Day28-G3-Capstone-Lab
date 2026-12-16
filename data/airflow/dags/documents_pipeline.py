"""Tài liệu chính sách -> Qdrant, mỗi 10 phút."""
from datetime import datetime, timedelta, timezone

from airflow import DAG
from airflow.operators.python import PythonOperator, ShortCircuitOperator

from pipeline_client import run_step

with DAG(
    "documents_pipeline", schedule="*/10 * * * *", start_date=datetime(2026, 1, 1, tzinfo=timezone.utc),
    catchup=False, max_active_runs=1, tags=["day28"],
    default_args={"retries": 2, "retry_delay": timedelta(seconds=10)},
) as dag:
    bronze = ShortCircuitOperator(task_id="docs_bronze", python_callable=run_step, op_args=["docs_bronze"])
    silver = PythonOperator(task_id="docs_silver", python_callable=run_step, op_args=["docs_silver"])
    contract = PythonOperator(task_id="docs_contract", python_callable=run_step, op_args=["docs_contract"])
    embed = PythonOperator(task_id="docs_embed", python_callable=run_step, op_args=["docs_embed"],
                           retries=30)  # make up đăng ký virtual key LiteLLM sau khi DAG đã chạy lượt đầu
    bronze >> silver >> contract >> embed
