from pathlib import Path

import pytest

pytest.importorskip("airflow.sdk")


def test_dag_loads_with_the_intended_order(monkeypatch):
    import importlib.util

    path = Path(__file__).resolve().parents[1] / "dags" / "rideflow_daily.py"
    spec = importlib.util.spec_from_file_location("rideflow_daily", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    dag = module.dag
    ingest = {f"ingest_{c}" for c in ("chicago", "washington_dc", "jersey_city")}
    assert dag.get_task("dbt_build").upstream_task_ids == ingest | {"refresh_weather"}
    # one city failing must not stop the others, and alerts must go out regardless
    assert dag.get_task("dbt_build").trigger_rule == "all_done_min_one_success"
    assert dag.get_task("notify").trigger_rule == "all_done"
    assert dag.get_task("mark_failed").trigger_rule == "one_failed"
