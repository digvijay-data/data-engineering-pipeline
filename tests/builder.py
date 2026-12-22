"""Small made-up trip files in the published format, with known oddities planted in them.

Tests and CI use these, so they need no network and no licensed data.
"""

from __future__ import annotations

import csv
import hashlib
import io
import random
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path

from rideflow.config import City, add_months
from rideflow.source import COLUMNS, RemoteFile

HOURS = [1, 1, 1, 0, 0, 1, 3, 7, 10, 6, 5, 6, 7, 7, 7, 9, 12, 14, 11, 8, 5, 4, 3, 2]
RENUMBERED = date(2025, 6, 1)


def rows_for(city: City, month: date, per_day: int = 40, numeric_ids: bool = False) -> list[dict]:
    rng = random.Random(f"{city.key}{month}")
    south, west, north, east = city.bbox
    lat0, lng0 = (south + north) / 2, (west + east) / 2
    out, day = [], datetime(month.year, month.month, 1)
    end = add_months(month, 1)
    while day.date() < end:
        for _ in range(per_day):
            start = day + timedelta(
                hours=rng.choices(range(24), HOURS)[0], seconds=rng.randrange(3600)
            )
            finish = min(
                start + timedelta(seconds=rng.randint(120, 1500)),
                datetime(end.year, end.month, 1) - timedelta(seconds=1),
            )
            a, b = rng.randrange(20), rng.randrange(20)
            digits = str(rng.randrange(10**18, 9 * 10**18))
            row = {
                "ride_id": digits if numeric_ids else f"{rng.getrandbits(64):016X}",
                "rideable_type": rng.choice(["classic_bike", "electric_bike"]),
                "started_at": f"{start:%Y-%m-%d %H:%M:%S}.120",
                "ended_at": f"{finish:%Y-%m-%d %H:%M:%S}.450",
                "member_casual": rng.choices(["member", "casual"], [3, 1])[0],
            }
            for side, n in (("start", a), ("end", b)):
                row |= {
                    f"{side}_station_id": station_id(city, n, month),
                    f"{side}_station_name": f"Station {n}, North",
                    f"{side}_lat": lat0 + n * 0.005,
                    f"{side}_lng": lng0,
                }
            out.append(row)
        day += timedelta(days=1)
    return out


def station_id(city: City, n: int, month: date) -> str:
    """Chicago renumbers its stations in June 2025, as it did in reality."""
    if city.key == "chicago":
        return f"CHI{n:05d}" if month >= RENUMBERED else f"TA{n:04d}"
    return f"S{n:03d}"


def write_zip(path: Path, rows: list[dict], columns: list[str] = COLUMNS) -> Path:
    text = io.StringIO()
    writer = csv.DictWriter(text, columns, quoting=csv.QUOTE_ALL, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"{path.stem}.csv", text.getvalue())
        zf.writestr(f"__MACOSX/._{path.stem}.csv", "metadata, not data")
    return path


class FakeBucket:
    """Stands in for the operators' S3 buckets."""

    def __init__(self, folder: Path):
        self.folder, self.files = folder, {}

    def put(self, city: City, month: date, rows: list[dict] | None = None, **kwargs) -> RemoteFile:
        rows = rows_for(city, month) if rows is None else rows
        path = write_zip(self.folder / city.key / f"{month:%Y%m}.zip", rows, **kwargs)
        return self.put_raw(city, month, path)

    def put_raw(self, city: City, month: date, path: Path) -> RemoteFile:
        body = path.read_bytes()
        remote = RemoteFile(
            city=city.key,
            month=month,
            key=path.name,
            etag=hashlib.md5(body, usedforsecurity=False).hexdigest(),
            size=len(body),
            last_modified="2026-01-01T00:00:00Z",
            url=path.as_uri(),
        )
        self.files[city.key, month] = (remote, path)
        return remote

    def list(self, city: City) -> list[RemoteFile]:
        return sorted(
            (r for (c, _), (r, _) in self.files.items() if c == city.key), key=lambda r: r.month
        )

    def download(self, remote: RemoteFile, landing: Path, http=None) -> Path:
        return self.files[remote.city, remote.month][1]
