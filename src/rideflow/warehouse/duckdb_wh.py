from __future__ import annotations

from datetime import date
from pathlib import Path

import duckdb

from ..source import COLUMNS
from .base import OPS_TABLES, Warehouse

TYPES = {"string": "varchar", "int": "bigint", "date": "date", "timestamp": "timestamp"}


class DuckDBWarehouse(Warehouse):
    def __init__(self, path: Path, read_only: bool = False):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.con = duckdb.connect(str(path), read_only=read_only)

    def ensure(self, cities: list[str]) -> None:
        self.con.execute("create schema if not exists raw; create schema if not exists ops")
        text = ", ".join(f"{c} varchar" for c in COLUMNS)
        for city in cities:
            self.con.execute(
                f"create table if not exists raw.trips_{city} ({text}, _file_month date, "
                "_source_file varchar, _row_number bigint, _loaded_at timestamp)"
            )
        self.con.execute(
            "create table if not exists raw.weather (station_id varchar, observed_on date, "
            "element varchar, value double, quality_flag varchar, _loaded_at timestamp)"
        )
        for table, columns in OPS_TABLES.items():
            spec = ", ".join(f"{name} {TYPES[kind]}" for name, kind in columns.items())
            self.con.execute(f"create table if not exists ops.{table} ({spec})")

    def replace_month(self, city: str, month: date, parquet: Path) -> None:
        self._swap(f"raw.trips_{city}", "_file_month = ?", [month], parquet)

    def replace_weather(self, parquet: Path) -> None:
        self._swap("raw.weather", "true", [], parquet)

    def _swap(self, table: str, where: str, params: list, parquet: Path) -> None:
        self.con.execute("begin")
        try:
            self.con.execute(f"delete from {table} where {where}", params)
            self.con.execute(
                f"insert into {table} by name select * from read_parquet(?)", [str(parquet)]
            )
            self.con.execute("commit")
        except Exception:
            self.con.execute("rollback")
            raise

    def append(self, table: str, rows: list[dict]) -> None:
        if not rows:
            return
        names = list(OPS_TABLES[table])
        self.con.executemany(
            f"insert into ops.{table} ({', '.join(names)}) "
            f"values ({', '.join('?' for _ in names)})",
            [[row.get(n) for n in names] for row in rows],
        )

    def query(self, sql: str) -> list[dict]:
        cursor = self.con.execute(sql)
        names = [d[0] for d in cursor.description]
        return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]

    def has_table(self, schema: str, name: str) -> bool:
        return bool(
            self.con.execute(
                "select 1 from information_schema.tables where table_schema = ? and table_name = ?",
                [schema, name],
            ).fetchall()
        )

    def close(self) -> None:
        self.con.close()
