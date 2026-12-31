"""Realistic ways a monthly file goes wrong, applied to real files to test the gate.

Each data fault is a SELECT over the clean rows. File faults damage the archive itself.
"""

from __future__ import annotations

import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .config import City
from .source import COLUMNS


@dataclass(frozen=True)
class Fault:
    name: str
    story: str
    sql: str | None = None  # {t} = clean rows, {tz} = city time zone, {other} = another month
    damage: Callable[[Path, Path], None] | None = None
    only_numeric_ids: bool = False


def _cut_short(clean: Path, out: Path) -> None:
    data = clean.read_bytes()
    out.write_bytes(data[: int(len(data) * 0.7)])


def _error_page(clean: Path, out: Path) -> None:
    out.write_bytes(b"<html><body><h1>503 Service Unavailable</h1></body></html>")


def _rename_column(clean: Path, out: Path) -> None:
    header = ",".join("rider_type" if c == "member_casual" else c for c in COLUMNS)
    row = "A1,classic_bike,2026-03-01 10:00:00,2026-03-01 10:10:00,,,,,41.9,-87.6,41.9,-87.6,member"
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr("trips.csv", f"{header}\n{row}\n")


FAULTS = [
    Fault("cut_download", "The download stopped at 70%", damage=_cut_short),
    Fault("error_page", "The server returned an error page instead of the file",
          damage=_error_page),
    Fault("renamed_column", "member_casual was renamed to rider_type", damage=_rename_column),
    Fault("half_missing", "Half of the trips are missing, spread evenly",
          "select * from {t} where hash(_row_number) % 2 = 0"),
    Fault("last_days_missing", "The export stopped five days before the month ended",
          "select * from {t} where try_cast(started_at as timestamp) "
          "< (last_day(_file_month) - interval 4 day)"),
    Fault("repeated_rows", "5% of the trips were exported twice",
          "select * from {t} union all select * from {t} where hash(_row_number) % 20 = 0"),
    Fault("wrong_month", "Last month's file was uploaded under this month's name",
          "select * replace ((select any_value(_file_month) from {t}) as _file_month) "
          "from {other}"),
    Fault("times_in_utc", "Times switched from local to UTC", """
          select * replace (
            cast(((try_cast(started_at as timestamp) at time zone '{tz}') at time zone 'UTC')
                as varchar) as started_at,
            cast(((try_cast(ended_at as timestamp) at time zone '{tz}') at time zone 'UTC')
                as varchar) as ended_at)
          from {t}"""),
    Fault("date_format", "One in ten rows uses day-first dates", """
          select * replace (case when hash(_row_number) % 10 = 0
            then strftime(try_cast(started_at as timestamp), '%d/%m/%Y %H:%M')
            else started_at end as started_at) from {t}"""),
    Fault("swapped_coordinates", "Latitude and longitude are swapped",
          "select * replace (start_lng as start_lat, start_lat as start_lng) from {t}"),
    Fault("start_end_swapped", "Start and end times are swapped",
          "select * replace (ended_at as started_at, started_at as ended_at) from {t}"),
    Fault("rider_types_renamed", "member/casual became Subscriber/Customer", """
          select * replace (case member_casual when 'member' then 'Subscriber'
            else 'Customer' end as member_casual) from {t}"""),
    Fault("empty_end_times", "End time is empty on 1% of trips",
          "select * replace (case when hash(_row_number) % 100 <> 0 then ended_at end "
          "as ended_at) from {t}"),
    Fault("ids_rounded", "Someone opened the file in a spreadsheet and long ids were rounded",
          "select * replace (printf('%.5E', cast(ride_id as double)) as ride_id) from {t}",
          only_numeric_ids=True),
    Fault("stations_blanked", "Station is missing on an extra 20% of trips",
          "select * replace (case when hash(_row_number) % 5 <> 0 then start_station_id end "
          "as start_station_id) from {t}"),
    Fault("stations_renumbered", "Every station got a new id",
          "select * replace ('NEW-' || start_station_id as start_station_id) from {t}"),
    Fault("one_hour_off", "Times are one hour late",
          "select * replace ("
          "cast(try_cast(started_at as timestamp) + interval 1 hour as varchar) as started_at, "
          "cast(try_cast(ended_at as timestamp) + interval 1 hour as varchar) as ended_at) "
          "from {t}"),
    Fault("one_hour_early", "Times are one hour early",
          "select * replace ("
          "cast(try_cast(started_at as timestamp) - interval 1 hour as varchar) as started_at, "
          "cast(try_cast(ended_at as timestamp) - interval 1 hour as varchar) as ended_at) "
          "from {t}"),
    Fault("few_missing", "5% of the trips are missing, spread evenly",
          "select * from {t} where hash(_row_number) % 20 <> 0"),
]  # fmt: skip


def apply_sql(con, fault: Fault, clean: Path, other: Path, out: Path, city: City) -> None:
    def rel(path: Path) -> str:
        return "read_parquet('" + str(path).replace("'", "''") + "')"

    sql = fault.sql.format(t=rel(clean), other=rel(other), tz=city.timezone)
    con.execute(f"copy ({sql}) to '{str(out).replace(chr(39), chr(39) * 2)}' (format parquet)")


__all__ = ["FAULTS", "Fault", "apply_sql"]
