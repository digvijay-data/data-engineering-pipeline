"""BigQuery adapter.

Trips go in with load jobs, which are free and atomic: writing to the partition decorator
`table$YYYYMM` with WRITE_TRUNCATE replaces that month or leaves it untouched.
"""

from __future__ import annotations

import io
import json
import os
from datetime import date, datetime
from pathlib import Path

from google.api_core.exceptions import NotFound
from google.cloud import bigquery

from ..source import COLUMNS
from .base import OPS_TABLES, Warehouse

TYPES = {"string": "STRING", "int": "INT64", "date": "DATE", "timestamp": "DATETIME"}


class BigQueryWarehouse(Warehouse):
    def __init__(self, emulator: bool = False):
        self.emulator = emulator
        self.project = os.environ.get("GCP_PROJECT", "demo" if emulator else None)
        self.location = os.environ.get("BQ_LOCATION", "US")
        if not self.project:
            raise RuntimeError("Set GCP_PROJECT to use the BigQuery target")
        if emulator:
            from google.auth.credentials import AnonymousCredentials

            host = os.environ.get("BIGQUERY_EMULATOR_HOST", "http://localhost:9050")
            self.client = bigquery.Client(
                self.project,
                credentials=AnonymousCredentials(),
                client_options={"api_endpoint": host},
            )
        else:
            self.client = bigquery.Client(self.project, location=self.location)

    def _table(self, dataset: str, name: str) -> str:
        return f"{self.project}.{dataset}.{name}"

    def _create(self, table: bigquery.Table) -> None:
        try:
            self.client.get_table(table.reference)
        except NotFound:
            self.client.create_table(table, exists_ok=True)

    def ensure(self, cities: list[str]) -> None:
        have = {d.dataset_id for d in self.client.list_datasets()}
        wanted = {"raw", "ops"}
        if self.emulator:  # it has no CREATE SCHEMA, so dbt cannot make these itself
            wanted |= {"analytics", "staging", "intermediate", "marts"}
        for name in wanted - have:
            dataset = bigquery.Dataset(f"{self.project}.{name}")
            dataset.location = self.location
            self.client.create_dataset(dataset, exists_ok=True)
        fields = [bigquery.SchemaField(c, "STRING") for c in COLUMNS] + [
            bigquery.SchemaField("_file_month", "DATE"),
            bigquery.SchemaField("_source_file", "STRING"),
            bigquery.SchemaField("_row_number", "INT64"),
            bigquery.SchemaField("_loaded_at", "DATETIME"),
        ]
        for city in cities:
            table = bigquery.Table(self._table("raw", f"trips_{city}"), schema=fields)
            if not self.emulator:
                table.time_partitioning = bigquery.TimePartitioning(
                    type_=bigquery.TimePartitioningType.MONTH, field="_file_month"
                )
            self._create(table)
        weather = [
            bigquery.SchemaField("station_id", "STRING"),
            bigquery.SchemaField("observed_on", "DATE"),
            bigquery.SchemaField("element", "STRING"),
            bigquery.SchemaField("value", "FLOAT64"),
            bigquery.SchemaField("quality_flag", "STRING"),
            bigquery.SchemaField("_loaded_at", "DATETIME"),
        ]
        self._create(bigquery.Table(self._table("raw", "weather"), schema=weather))
        for name, columns in OPS_TABLES.items():
            schema = [bigquery.SchemaField(c, TYPES[t]) for c, t in columns.items()]
            self._create(bigquery.Table(self._table("ops", name), schema=schema))

    def _load(self, table: str, parquet: Path, disposition: str) -> None:
        if self.emulator:
            self._load_as_json(table, parquet, disposition)
            return
        config = bigquery.LoadJobConfig(
            source_format=bigquery.SourceFormat.PARQUET, write_disposition=disposition
        )
        with parquet.open("rb") as f:
            self.client.load_table_from_file(f, table, job_config=config).result()

    def _load_as_json(self, table: str, parquet: Path, disposition: str) -> None:
        """The emulator crashes on Parquet uploads, so small test files go in as JSON."""
        import duckdb

        cursor = duckdb.connect().execute("select * from read_parquet(?)", [str(parquet)])
        names = [d[0] for d in cursor.description]
        rows = [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]
        self._insert_json(table, self.client.get_table(table).schema, rows, disposition)

    def _insert_json(self, table: str, schema: list, rows: list[dict], disposition: str) -> None:
        def plain(value):
            if isinstance(value, datetime):
                return value.isoformat(timespec="microseconds")
            return value.isoformat() if isinstance(value, date) else value

        names = [f.name for f in schema]
        body = "\n".join(json.dumps({n: plain(row.get(n)) for n in names}) for row in rows)
        config = bigquery.LoadJobConfig(
            source_format=bigquery.SourceFormat.NEWLINE_DELIMITED_JSON,
            write_disposition=disposition,
            schema=schema,
        )
        self.client.load_table_from_file(
            io.BytesIO(body.encode()), table, job_config=config
        ).result()

    def replace_month(self, city: str, month: date, parquet: Path) -> None:
        table = self._table("raw", f"trips_{city}")
        if self.emulator:  # the emulator has no partitions
            self.query(f"delete from `{table}` where _file_month = date '{month}'")
            self._load(table, parquet, "WRITE_APPEND")
        else:
            self._load(f"{table}${month:%Y%m}", parquet, "WRITE_TRUNCATE")

    def replace_weather(self, parquet: Path) -> None:
        self._load(self._table("raw", "weather"), parquet, "WRITE_TRUNCATE")

    def append(self, table: str, rows: list[dict]) -> None:
        if rows:
            schema = [bigquery.SchemaField(c, TYPES[t]) for c, t in OPS_TABLES[table].items()]
            self._insert_json(self._table("ops", table), schema, rows, "WRITE_APPEND")

    def query(self, sql: str) -> list[dict]:
        # The emulator reports SQL errors as 500, which the client would retry for minutes.
        options = {"retry": None, "job_retry": None} if self.emulator else {}
        return [dict(row) for row in self.client.query(sql, **options).result()]

    def has_table(self, schema: str, name: str) -> bool:
        try:
            self.client.get_table(self._table(schema, name))
        except NotFound:
            return False
        return True

    def close(self) -> None:
        self.client.close()
