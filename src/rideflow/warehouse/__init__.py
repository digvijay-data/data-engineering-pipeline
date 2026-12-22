from ..config import Settings
from .base import Warehouse


def connect(settings: Settings, read_only: bool = False) -> Warehouse:
    if settings.target == "duckdb":
        from .duckdb_wh import DuckDBWarehouse

        return DuckDBWarehouse(settings.duckdb_path, read_only=read_only)
    if settings.target in ("bigquery", "bigquery_emulator"):
        from .bigquery_wh import BigQueryWarehouse

        return BigQueryWarehouse(emulator=settings.target == "bigquery_emulator")
    raise ValueError(f"Unknown RIDEFLOW_TARGET {settings.target!r}")


__all__ = ["Warehouse", "connect"]
