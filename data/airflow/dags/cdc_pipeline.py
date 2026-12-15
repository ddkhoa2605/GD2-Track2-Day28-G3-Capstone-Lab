"""CDC -> Bronze -> Silver -> contract -> Gold -> publish, mỗi phút."""
from datetime import datetime, timedelta, timezone

from airflow import DAG
from airflow.operators.python import PythonOperator, ShortCircuitOperator

from pipeline_client import run_step

with DAG(
    "cdc_pipeline", schedule="* * * * *", start_date=datetime(2026, 1, 1, tzinfo=timezone.utc),
    catchup=False, max_active_runs=1, tags=["day28"],
    default_args={"retries": 2, "retry_delay": timedelta(seconds=10)},
) as dag:
    bronze = ShortCircuitOperator(task_id="cdc_to_bronze", python_callable=run_step, op_args=["bronze"])
    silver = PythonOperator(task_id="bronze_to_silver", python_callable=run_step, op_args=["silver"])
    contract = PythonOperator(task_id="contract_check", python_callable=run_step, op_args=["contract"])
    gold = PythonOperator(task_id="silver_to_gold", python_callable=run_step, op_args=["gold"])
    publish = PythonOperator(task_id="publish", python_callable=run_step, op_args=["publish"])
    bronze >> silver >> contract >> gold >> publish
