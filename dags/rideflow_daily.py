"""Daily pipeline: ingest every city, refresh weather, build and test the models, send alerts.

The files are monthly but the DAG runs daily, because publish dates move and old files are
sometimes replaced. A day with nothing new costs one listing request per city.

rideflow runs from its own virtual environment (RIDEFLOW_BIN), so dbt and Airflow never have to
agree on dependency versions.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta
from pathlib import Path

import yaml
from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG, TriggerRule, task

HOME = Path(os.environ.get("RIDEFLOW_HOME", Path(__file__).resolve().parents[1]))
BIN = os.environ.get("RIDEFLOW_BIN", "rideflow")
CITIES = list(yaml.safe_load((HOME / "config" / "cities.yml").read_text())["cities"])
ON_DUCKDB = os.environ.get("RIDEFLOW_TARGET", "duckdb") == "duckdb"


def step(task_id: str, command: str, **kwargs) -> BashOperator:
    return BashOperator(
        task_id=task_id,
        bash_command=f'cd "{HOME}" && "{BIN}" {command}',
        env={"RIDEFLOW_HOME": str(HOME), "RIDEFLOW_RUN_ID": "{{ run_id }}"},
        append_env=True,
        **kwargs,
    )


with DAG(
    dag_id="rideflow_daily",
    description="Trip files + weather -> tested analytics tables",
    schedule="0 6 * * *",
    start_date=datetime(2026, 12, 1),
    catchup=False,
    max_active_runs=1,
    # a DuckDB file has a single writer; BigQuery can take every city at once
    max_active_tasks=1 if ON_DUCKDB else 8,
    default_args={
        "retries": 3,
        "retry_delay": timedelta(minutes=5),
        "retry_exponential_backoff": True,
        "execution_timeout": timedelta(hours=1),
    },
    doc_md=__doc__,
    tags=["rideflow"],
) as dag:
    ingest = [step(f"ingest_{city}", f"ingest --city {city}") for city in CITIES]
    weather = step("refresh_weather", "weather")

    # One city's outage must not hold back the others, so this needs one success, not all.
    # dbt failures are data problems: retrying the same data three times does not help.
    transform = step(
        "dbt_build", "transform", retries=0, trigger_rule=TriggerRule.ALL_DONE_MIN_ONE_SUCCESS
    )
    # Alerts go out even if something above failed; that is when they matter.
    notify = step("notify", "notify", trigger_rule=TriggerRule.ALL_DONE)

    @task(trigger_rule=TriggerRule.ONE_FAILED, retries=0)
    def mark_failed():
        """`notify` succeeds after a failure, so without this the run would show green."""
        raise RuntimeError("At least one step failed; see the red task above")

    [*ingest, weather] >> transform >> notify
    [*ingest, weather, transform, notify] >> mark_failed()
