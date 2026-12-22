import shutil
from datetime import date
from pathlib import Path

import pytest

from rideflow import config, pipeline, source, weather
from rideflow.warehouse import connect
from tests.builder import FakeBucket

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture
def settings(tmp_path, monkeypatch):
    """A private copy of the project with its own empty warehouse."""
    shutil.copytree(REPO / "config", tmp_path / "config")
    shutil.copytree(REPO / "dbt", tmp_path / "dbt", ignore=shutil.ignore_patterns("target", "logs"))
    monkeypatch.setenv("RIDEFLOW_HOME", str(tmp_path))
    for name in ("RIDEFLOW_DATA", "RIDEFLOW_DUCKDB", "RIDEFLOW_TARGET", "RIDEFLOW_RUN_ID",
                 "SLACK_WEBHOOK_URL", "SMTP_HOST"):  # fmt: skip
        monkeypatch.delenv(name, raising=False)
    return config.load()


@pytest.fixture
def bucket(tmp_path, monkeypatch):
    fake = FakeBucket(tmp_path / "bucket")
    monkeypatch.setattr(source, "download", fake.download)
    return fake


@pytest.fixture
def ingest(settings, bucket):
    def run(city="chicago", **kwargs):
        return pipeline.ingest_city(settings, city, lister=bucket.list, **kwargs)

    return run


def load_weather(settings, tmp_path, start=date(2025, 1, 1), days=400):
    """Mild, dry weather for every station."""
    from datetime import timedelta

    header = "ID,DATE,ELEMENT,DATA_VALUE,M_FLAG,Q_FLAG,S_FLAG,OBS_TIME\n"
    csvs = []
    for city in settings.cities.values():
        path = tmp_path / f"{city.weather_station}.csv"
        lines = [
            f"{city.weather_station},{start + timedelta(days=i):%Y%m%d},{element},{value},,,W,\n"
            for i in range(days)
            for element, value in (("TMAX", 200), ("TMIN", 100), ("PRCP", 0))
        ]
        # a reading NOAA itself flagged as wrong must not get through
        lines.append(f"{city.weather_station},{start:%Y%m%d},SNOW,9999,,X,W,\n")
        path.write_text(header + "".join(lines))
        csvs.append(path)
    out = tmp_path / "weather.parquet"
    weather.to_parquet(csvs, out, start)
    with connect(settings) as wh:
        wh.ensure(list(settings.cities))
        wh.replace_weather(out)
