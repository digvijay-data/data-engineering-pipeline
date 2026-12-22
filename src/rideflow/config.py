"""Settings from config/cities.yml and environment variables."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import yaml


def root() -> Path:
    return Path(os.environ.get("RIDEFLOW_HOME", Path.cwd())).resolve()


@dataclass(frozen=True)
class City:
    key: str
    label: str
    operator: str
    bucket: str
    key_pattern: str
    timezone: str
    weather_station: str
    bbox: tuple[float, float, float, float]
    key_prefix: str = ""

    def month_of(self, key: str) -> date | None:
        match = re.match(self.key_pattern, key)
        if not match:
            return None
        ym = match["ym"]
        return date(int(ym[:4]), int(ym[4:]), 1)


@dataclass(frozen=True)
class Settings:
    home: Path
    cities: dict[str, City]
    start_month: date
    gate: dict
    freshness: dict

    @property
    def data_dir(self) -> Path:
        return Path(os.environ.get("RIDEFLOW_DATA", self.home / "data"))

    @property
    def dbt_dir(self) -> Path:
        return self.home / "dbt"

    @property
    def target(self) -> str:
        return os.environ.get("RIDEFLOW_TARGET", "duckdb")

    @property
    def duckdb_path(self) -> Path:
        return Path(os.environ.get("RIDEFLOW_DUCKDB", self.data_dir / "warehouse.duckdb"))

    def dbt_vars(self) -> dict:
        """The city list lives in one place (cities.yml) and is handed to dbt from here."""
        return {
            "cities": [
                {
                    "key": c.key,
                    "label": c.label,
                    "timezone": c.timezone,
                    "weather_station": c.weather_station,
                    "bbox": list(c.bbox),
                }
                for c in self.cities.values()
            ]
        }


def parse_month(value: str) -> date:
    year, month = value.split("-")[:2]
    return date(int(year), int(month), 1)


def add_months(month: date, n: int) -> date:
    index = month.year * 12 + month.month - 1 + n
    return date(index // 12, index % 12 + 1, 1)


def load(home: Path | None = None) -> Settings:
    home = home or root()
    raw = yaml.safe_load((home / "config" / "cities.yml").read_text())
    cities = {
        key: City(key=key, **{**spec, "bbox": tuple(spec["bbox"])})
        for key, spec in raw["cities"].items()
    }
    for key in cities:
        if not re.fullmatch(r"[a-z][a-z0-9_]*", key):
            raise ValueError(f"City key {key!r} must be snake_case: it becomes a table name")
    return Settings(home, cities, parse_month(raw["start_month"]), raw["gate"], raw["freshness"])
