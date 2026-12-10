"""DAG du pipeline : Bronze (batch + flux) -> Silver (qualite) -> Gold -> modele -> export PostgreSQL."""
from datetime import datetime

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG

with DAG(
    dag_id="pipeline_process_industriel",
    description="Chaine BigData : ingestion, Lakehouse Delta, qualite, analytics, modele MLlib, export",
    start_date=datetime(2026, 12, 1),
    schedule=None,          # declenchement manuel (peut etre planifie, ex. '@daily')
    catchup=False,
    default_args={"retries": 1},
    tags=["bigdata", "projet37"],
) as dag:
    bronze_batch = BashOperator(
        task_id="bronze_batch",
        bash_command="cd /app && /usr/local/bin/python src/ingestion/load_batch_bronze.py",
    )
    bronze_flux = BashOperator(
        task_id="bronze_flux_kafka",
        bash_command="cd /app && /usr/local/bin/python src/ingestion/stream_kafka_bronze.py",
    )
    silver = BashOperator(
        task_id="silver_et_qualite",
        bash_command="cd /app && /usr/local/bin/python src/transform/build_silver.py",
    )
    gold = BashOperator(
        task_id="gold_analytics",
        bash_command="cd /app && /usr/local/bin/python src/analytics/build_gold.py",
    )
    modele = BashOperator(
        task_id="entrainement_modele_mlflow",
        bash_command="cd /app && /usr/local/bin/python src/ml/train_model.py",
    )
    export = BashOperator(
        task_id="export_postgres",
        bash_command="cd /app && /usr/local/bin/python src/serving/export_to_postgres.py",
    )

    bronze_batch >> bronze_flux >> silver >> gold >> modele >> export