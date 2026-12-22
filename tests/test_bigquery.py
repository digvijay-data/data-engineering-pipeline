"""The same pipeline and models in BigQuery SQL, run through the open-source emulator.

The emulator uses Google's own SQL analyser, so syntax, functions and types are checked for real.
It lacks a few admin calls dbt needs, so dbt compiles the models and this test runs the SQL.
Its window functions slow down with the square of the rows, hence the tiny data set.
Not covered: the partition overwrite, because the emulator has no partitions.
"""

import json
import os
import re
from datetime import date

import pytest

from rideflow import pipeline, source
from rideflow.warehouse import connect
from tests.builder import rows_for, write_zip
from tests.conftest import load_weather

pytestmark = [
    pytest.mark.bigquery,
    pytest.mark.skipif(
        not os.environ.get("BIGQUERY_EMULATOR_HOST"), reason="BIGQUERY_EMULATOR_HOST not set"
    ),
]

ANSWERS = {
    "daily": "select city, trip_date, trips, member_trips, expected_trips, day_type "
    "from marts.mart_daily_city order by city, trip_date",
    "stations": "select station_key, station_name, id_count, former_id, visits "
    "from marts.dim_station order by station_key",
    "churn": "select * from marts.mart_station_churn order by city, trip_month",
    "clocks": "select ride_id, duration_seconds, clock_change from marts.fct_trips "
    "where trip_date = date '2025-11-02' order by ride_id",
    "quality": "select * from marts.mart_data_quality order by city, trip_month",
}


def compiled_nodes(settings) -> list[dict]:
    """Models and tests in dependency order, with their compiled BigQuery SQL."""
    args = ["compile", "--no-introspect", "--no-populate-cache", "--exclude", "test_type:unit"]
    assert pipeline.run_dbt(settings, args) == 0
    nodes = json.loads((settings.dbt_dir / "target" / "manifest.json").read_text())["nodes"]
    left = {k: n for k, n in nodes.items() if n["resource_type"] in ("model", "test")}
    ordered = []
    while left:
        ready = [k for k, n in left.items() if not left.keys() & set(n["depends_on"]["nodes"])]
        ordered += [left.pop(k) for k in ready]
    return ordered


def stages(name: str, sql: str) -> tuple[list[tuple[str, str]], str]:
    """Split `with a as (...), b as (...) select ...` into one statement per step.

    The emulator inlines CTEs, and the clock-change logic then grows until it never finishes.
    Each step still goes through the analyser unchanged.
    """
    sql = re.sub(r"--[^\n]*", "", sql).strip()
    steps, renamed = [], {}

    def rename(text: str) -> str:
        for old, new in renamed.items():
            text = re.sub(rf"\b(from|join)\s+{old}\b", rf"\1 {new}", text, flags=re.I)
        return text

    if not re.match(r"with\s", sql, re.I):
        return [], sql
    rest = sql[4:]
    while match := re.match(r"\s*,?\s*(\w+)\s+as\s*\(", rest, re.I):
        depth, end = 1, match.end()
        while depth:
            depth += {"(": 1, ")": -1}.get(rest[end], 0)
            end += 1
        table = f"scratch.{name}__{match[1]}"
        steps.append((table, rename(rest[match.end() : end - 1])))
        renamed[match[1]] = table
        rest = rest[end:]
    return steps, rename(rest)


def build_on_emulator(settings) -> None:
    holidays = (settings.dbt_dir / "seeds" / "us_holidays.csv").read_text().splitlines()[1:]
    rows = ", ".join(
        f'struct(date "{day}" as holiday_date, "{name}" as holiday_name)'
        for day, name in (line.split(",", 1) for line in holidays)
    )
    with connect(settings) as wh:
        wh.query(f"create or replace table staging.us_holidays as select * from unnest([{rows}])")
        for node in compiled_nodes(settings):
            sql = node["compiled_code"]
            if node["resource_type"] == "test":
                if node["config"]["severity"].lower() == "error":
                    assert wh.query(sql) == [], node["name"]
                continue
            steps, sql = stages(node["name"], sql)
            for table, step in steps:
                wh.query(f"create or replace table {table} as {step}")
            kind = "view" if node["config"]["materialized"] == "view" else "table"
            wh.query(f"create or replace {kind} {node['schema']}.{node['name']} as {sql}")


@pytest.fixture
def few_trips(settings, tmp_path):
    """About a hundred trips that still contain every oddity the models handle."""
    chicago, dc = settings.cities["chicago"], settings.cities["washington_dc"]
    may, june, november = date(2025, 5, 1), date(2025, 6, 1), date(2025, 11, 1)
    files = {(chicago, m): rows_for(chicago, m, per_day=1) for m in (may, june)}
    files[dc, june] = rows_for(dc, june, per_day=1)
    base = files[chicago, june][0]
    shared = base | {
        "ride_id": "OVERNIGHT",
        "started_at": "2025-05-31 23:50:00",
        "ended_at": "2025-06-01 00:10:00",
    }
    files[chicago, may].append(shared)
    files[chicago, june] += [
        shared,
        base | {"ride_id": "OCEAN", "start_lat": 0, "start_lng": 0},
        base | {"ride_id": "NOTIME", "started_at": "yesterday"},
        base | {"ride_id": None},
        base | {"ride_id": "SHORT", "ended_at": base["started_at"]},
    ]
    clocks = [("01:50", "01:10"), ("00:30", "02:15"), ("01:10", "01:20"), ("01:50", "02:10")]
    files[chicago, november] = [
        base | {"ride_id": f"C{i}", "started_at": f"2025-11-02 {a}:00",
                "ended_at": f"2025-11-02 {b}:00"}
        for i, (a, b) in enumerate(clocks)
    ]  # fmt: skip
    out = []
    for (city, month), rows in files.items():
        archive = write_zip(tmp_path / f"{city.key}{month:%Y%m}.zip", rows)
        parquet = tmp_path / f"{city.key}{month:%Y%m}.parquet"
        source.to_parquet(source.unpack(archive, tmp_path / "w"), parquet, month, archive.name)
        out.append((city.key, month, parquet))
    return out


def test_same_answers_as_duckdb(settings, few_trips, tmp_path, monkeypatch):
    answers = {}
    for target in ("duckdb", "bigquery_emulator"):
        monkeypatch.setenv("RIDEFLOW_TARGET", target)
        with connect(settings) as wh:
            wh.ensure(list(settings.cities))
            for city, month, parquet in few_trips:
                wh.replace_month(city, month, parquet)
                wh.replace_month(city, month, parquet)  # a retry must not double anything
        load_weather(settings, tmp_path, start=date(2025, 5, 1), days=45)
        if target == "duckdb":
            assert pipeline.run_dbt(settings, ["build", "--quiet"]) == 0
        else:
            build_on_emulator(settings)
        with connect(settings) as wh:
            answers[target] = {name: wh.query(sql) for name, sql in ANSWERS.items()}
    durations = [r["duration_seconds"] for r in answers["duckdb"]["clocks"]]
    assert durations == [1200, 9900, 600, 1200]
    for name in ANSWERS:
        assert answers["bigquery_emulator"][name] == answers["duckdb"][name], name


def test_ops_log_round_trip(settings, bucket, ingest, monkeypatch):
    """Discovery, gate and log also work against BigQuery, and a rerun skips known files."""
    monkeypatch.setenv("RIDEFLOW_TARGET", "bigquery_emulator")
    city = settings.cities["jersey_city"]
    bucket.put(city, date(2025, 5, 1), rows_for(city, date(2025, 5, 1), per_day=3))
    assert ingest("jersey_city").loaded == [date(2025, 5, 1)]
    again = ingest("jersey_city")
    assert (again.loaded, again.skipped) == ([], 1)
