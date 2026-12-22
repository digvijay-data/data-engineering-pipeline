"""What the pipeline needs from a warehouse. DuckDB and BigQuery implement it."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date
from pathlib import Path

# name -> {column: portable type}
OPS_TABLES: dict[str, dict[str, str]] = {
    "file_log": {
        "run_id": "string",
        "city": "string",
        "file_month": "date",
        "source_file": "string",
        "etag": "string",
        "size_bytes": "int",
        "published_at": "string",
        "status": "string",  # loaded | blocked
        "row_count": "int",
        "logged_at": "timestamp",
    },
    "file_profile": {
        "city": "string",
        "file_month": "date",
        "etag": "string",
        "profile": "string",  # JSON
        "logged_at": "timestamp",
    },
    "check_results": {
        "run_id": "string",
        "city": "string",
        "file_month": "date",
        "check_name": "string",
        "status": "string",  # pass | warn | block
        "observed": "string",
        "expected": "string",
        "message": "string",
        "logged_at": "timestamp",
    },
    "alerts": {
        "alert_key": "string",
        "run_id": "string",
        "severity": "string",
        "title": "string",
        "detail": "string",
        "logged_at": "timestamp",
    },
}


class Warehouse(ABC):
    @abstractmethod
    def ensure(self, cities: list[str]) -> None:
        """Create schemas, raw tables and ops tables if they do not exist."""

    @abstractmethod
    def replace_month(self, city: str, month: date, parquet: Path) -> None:
        """Swap one city-month in a single atomic step, so a rerun can never double count."""

    @abstractmethod
    def replace_weather(self, parquet: Path) -> None: ...

    @abstractmethod
    def append(self, table: str, rows: list[dict]) -> None:
        """Append rows to an ops table."""

    @abstractmethod
    def query(self, sql: str) -> list[dict]: ...

    @abstractmethod
    def has_table(self, schema: str, name: str) -> bool: ...

    @abstractmethod
    def close(self) -> None: ...

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
