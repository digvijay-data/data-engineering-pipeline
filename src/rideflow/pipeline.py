"""The steps an orchestrator calls: ingest a city, refresh weather, run dbt, send alerts."""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path

from . import gate, source, weather
from .config import City, Settings, add_months
from .warehouse import Warehouse, connect

log = logging.getLogger("rideflow")


def now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def new_run_id() -> str:
    # Airflow sets this for every task, so all steps of one DAG run share an id.
    return os.environ.get("RIDEFLOW_RUN_ID") or f"{now():%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:6]}"


@dataclass
class IngestResult:
    city: str
    loaded: list[date] = field(default_factory=list)
    blocked: list[date] = field(default_factory=list)
    warned: list[date] = field(default_factory=list)
    skipped: int = 0
    rows: int = 0


def latest_files(wh: Warehouse, city: str) -> dict[date, dict]:
    """The newest log entry per month: tells us which version of a file we last handled."""
    rows = wh.query(
        "select file_month, etag, status from ("
        "select *, row_number() over (partition by file_month order by logged_at desc) as rn "
        f"from ops.file_log where city = '{city}') as ranked where rn = 1"
    )
    return {r["file_month"]: r for r in rows}


def loaded_profiles(wh: Warehouse, city: str) -> dict[date, dict]:
    """Profiles of the file versions that made it into the warehouse, for comparisons."""
    rows = wh.query(
        "select file_month, profile from ("
        "select p.*, row_number() over (partition by p.file_month order by p.logged_at desc) "
        "as rn from ops.file_profile p join ops.file_log l on l.city = p.city "
        "and l.file_month = p.file_month and l.etag = p.etag and l.status = 'loaded' "
        f"where p.city = '{city}') as ranked where rn = 1"
    )
    return {r["file_month"]: json.loads(r["profile"]) for r in rows}


def comparisons(history: dict[date, dict], month: date) -> dict:
    """The earlier months a file is compared with. A blocked month is stepped over."""
    before = next((m for k in (1, 2, 3) if (m := add_months(month, -k)) in history), None)
    return {
        "previous": history.get(before),
        "last_year": history.get(add_months(month, -12)),
        "last_year_previous": history.get(add_months(before, -12)) if before else None,
    }


def ingest_file(
    wh: Warehouse,
    settings: Settings,
    city: City,
    remote: source.RemoteFile,
    history: dict[date, dict],
    run_id: str,
    archive: Path | None = None,
) -> tuple[str, dict | None]:
    """Download, check and (only if the gate allows) load one file. Returns (verdict, profile)."""
    month = remote.month
    workdir = settings.data_dir / "work" / f"{city.key}-{month:%Y%m}-{uuid.uuid4().hex[:6]}"
    measured, extra = None, []
    try:
        try:
            archive = archive or source.download(remote, settings.data_dir / "landing")
            parquet = workdir / "trips.parquet"
            extra = source.to_parquet(
                source.unpack(archive, workdir / "csv"), parquet, month, remote.key
            )
            measured = gate.profile(parquet, city, month)
            checks = gate.run_checks(measured, settings.gate, **comparisons(history, month))
        except source.SourceError as exc:
            checks = [gate.Check(f"file_{exc.check}", gate.BLOCK, "failed", "readable", str(exc))]
        if extra:
            checks.append(
                gate.Check("new_columns", gate.WARN, ", ".join(extra), "known columns only",
                           f"New column(s) ignored for now: {', '.join(extra)}")
            )  # fmt: skip
        result = gate.verdict(checks)
        if result != gate.BLOCK:
            wh.replace_month(city.key, month, parquet)
        common = {"city": city.key, "file_month": month, "logged_at": now()}
        wh.append("check_results", gate.to_rows(checks, run_id=run_id, **common))
        if measured:
            wh.append(
                "file_profile", [{**common, "etag": remote.etag, "profile": gate.dumps(measured)}]
            )
        # Written last: if anything above fails, the next run simply does this file again.
        wh.append(
            "file_log",
            [
                {
                    **common,
                    "run_id": run_id,
                    "source_file": remote.key,
                    "etag": remote.etag,
                    "size_bytes": remote.size,
                    "published_at": remote.last_modified,
                    "status": "blocked" if result == gate.BLOCK else "loaded",
                    "row_count": measured["row_count"] if measured else 0,
                }
            ],
        )
        return result, measured
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def ingest_city(
    settings: Settings,
    city_key: str,
    start: date | None = None,
    end: date | None = None,
    force: bool = False,
    run_id: str | None = None,
    lister: Callable[[City], list[source.RemoteFile]] = source.list_files,
) -> IngestResult:
    """Load every new or re-published file for a city, oldest first.

    Months go in order because each file is compared with the ones before it.
    """
    city, run_id = settings.cities[city_key], run_id or new_run_id()
    result = IngestResult(city_key)
    files = [
        f
        for f in lister(city)
        if f.month >= (start or settings.start_month) and (end is None or f.month <= end)
    ]
    with connect(settings) as wh:
        wh.ensure(list(settings.cities))
        seen, history = latest_files(wh, city_key), loaded_profiles(wh, city_key)
        for remote in files:
            before = seen.get(remote.month)
            if before and before["etag"] == remote.etag and not force:
                result.skipped += 1
                continue
            status, measured = ingest_file(wh, settings, city, remote, history, run_id)
            log.info("%s %s: %s", city_key, f"{remote.month:%Y-%m}", status)
            if status == gate.BLOCK:
                result.blocked.append(remote.month)
                continue
            history[remote.month] = measured
            result.loaded.append(remote.month)
            result.rows += measured["row_count"]
            if status == gate.WARN:
                result.warned.append(remote.month)
    return result


def refresh_weather(settings: Settings) -> int:
    landing = settings.data_dir / "landing"
    stations = sorted({c.weather_station for c in settings.cities.values()})
    http = source.session()
    csvs = [weather.fetch(s, landing, http) for s in stations]
    out = settings.data_dir / "work" / "weather.parquet"
    rows = weather.to_parquet(csvs, out, settings.start_month)
    with connect(settings) as wh:
        wh.ensure(list(settings.cities))
        wh.replace_weather(out)
    out.unlink()
    return rows


def run_dbt(settings: Settings, args: list[str], full_refresh: bool = False) -> int:
    """Run dbt with the city list from cities.yml. Returns dbt's exit code."""
    exe = Path(sys.executable).with_name("dbt")
    command = [
        str(exe) if exe.exists() else "dbt",
        *args,
        "--project-dir", str(settings.dbt_dir),
        "--profiles-dir", str(settings.dbt_dir),
        "--target", settings.target,
        "--vars", json.dumps(settings.dbt_vars()),
    ]  # fmt: skip
    if full_refresh:
        command.append("--full-refresh")
    env = {**os.environ, "RIDEFLOW_DUCKDB": str(settings.duckdb_path)}
    return subprocess.run(command, env=env, check=False).returncode
