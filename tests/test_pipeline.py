"""Whole pipeline on small files: load, rerun, revise, block, transform, alert."""

from datetime import date

import pytest

from rideflow import alerts, pipeline
from rideflow.warehouse import connect
from tests.builder import rows_for
from tests.conftest import load_weather

APR, MAY, JUN, JUL = (date(2025, m, 1) for m in (4, 5, 6, 7))


def count(settings, sql):
    with connect(settings, read_only=True) as wh:
        return next(iter(wh.query(sql)[0].values()))


def test_rerun_loads_nothing_and_a_revision_replaces_its_month(settings, bucket, ingest):
    city = settings.cities["chicago"]
    for month in (APR, MAY):
        bucket.put(city, month)
    first = ingest()
    assert (first.loaded, first.blocked, first.skipped) == ([APR, MAY], [], 0)
    again = ingest()
    assert (again.loaded, again.skipped) == ([], 2)

    smaller = [r for i, r in enumerate(rows_for(city, MAY)) if i % 10]
    bucket.put(city, MAY, smaller)
    revised = ingest()
    assert (revised.loaded, revised.skipped) == ([MAY], 1)
    assert count(settings, "select count(*) from raw.trips_chicago") == 30 * 40 + len(smaller)


def test_a_blocked_file_leaves_the_old_data_alone_and_alerts_once(settings, bucket, ingest):
    city = settings.cities["chicago"]
    for month in (APR, MAY):
        bucket.put(city, month)
    ingest()
    broken = rows_for(city, MAY)
    for row in broken:
        row["started_at"], row["ended_at"] = row["ended_at"], row["started_at"]
    bucket.put(city, MAY, broken)
    result = ingest()
    assert result.blocked == [MAY]
    assert count(settings, "select count(*) from raw.trips_chicago") == (30 + 31) * 40
    assert count(
        settings, "select count(*) from raw.trips_chicago where ended_at < started_at"
    ) == 0  # fmt: skip

    sent = alerts.notify(settings, today=date(2025, 6, 20))
    critical = [a for a in sent if a.title.startswith("Chicago, May 2025: file NOT loaded")]
    assert "Trips end before they start" in {a.detail.split(".")[0] for a in critical}
    assert list((settings.data_dir / "outbox").glob("*.eml"))
    assert alerts.notify(settings, today=date(2025, 6, 20)) == []


def test_late_file_alert(settings, bucket, ingest):
    bucket.put(settings.cities["chicago"], APR)
    ingest()
    with connect(settings) as wh:
        early = alerts.freshness_alerts(wh, settings, date(2025, 6, 10))
        late = alerts.freshness_alerts(wh, settings, date(2025, 6, 15))
    assert "Chicago: data is late" not in {a.title for a in early}
    assert "Chicago: data is late" in {a.title for a in late}


@pytest.fixture
def two_cities(settings, bucket, ingest, tmp_path):
    chicago, dc = settings.cities["chicago"], settings.cities["washington_dc"]
    # an overnight trip that is published in both the May and the June file
    overnight = rows_for(chicago, MAY)[0] | {
        "ride_id": "OVERNIGHT",
        "started_at": "2025-05-31 23:50:00",
        "ended_at": "2025-06-01 00:10:00",
    }
    for month in (APR, MAY, JUN):
        rows = rows_for(chicago, month) + ([overnight] if month != APR else [])
        bucket.put(chicago, month, rows)
        bucket.put(dc, month)
    ingest("chicago")
    ingest("washington_dc")
    load_weather(settings, tmp_path)
    assert pipeline.run_dbt(settings, ["build", "--quiet"]) == 0
    return settings


def test_models_end_to_end(two_cities, bucket, ingest):
    s = two_cities
    assert count(s, "select sum(duplicates) from marts.mart_data_quality") == 1
    # 20 Chicago stations got new ids in June; they must still be 20 stations
    assert count(s, "select count(*) from marts.dim_station where city = 'chicago'") == 20
    assert count(s, "select min(id_count) from marts.dim_station where city = 'chicago'") == 2
    assert count(s, "select sum(raw_opened) from marts.mart_station_churn") == 20
    assert count(s, "select sum(opened) + sum(closed) from marts.mart_station_churn") == 0
    assert count(s, "select max(snowfall_mm) from marts.mart_daily_city") is None

    # adding a month incrementally must equal rebuilding everything
    bucket.put(s.cities["chicago"], JUL)
    ingest("chicago")
    assert pipeline.run_dbt(s, ["build", "--quiet"]) == 0
    checksum = (
        "select sum(hash(city, trip_date, trips, median_minutes, expected_trips, day_type)) "
        "from marts.mart_daily_city"
    )
    incremental = count(s, checksum)
    assert count(s, "select max(trip_month) from marts.fct_trips") == JUL
    assert pipeline.run_dbt(s, ["build", "--quiet"], full_refresh=True) == 0
    assert count(s, checksum) == incremental
