"""Find, download and unpack the published trip files."""

from __future__ import annotations

import hashlib
import shutil
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import duckdb
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .config import City

S3 = "https://s3.amazonaws.com"
NS = {"s3": "http://s3.amazonaws.com/doc/2006-03-01/"}

COLUMNS = [
    "ride_id",
    "rideable_type",
    "started_at",
    "ended_at",
    "start_station_name",
    "start_station_id",
    "end_station_name",
    "end_station_id",
    "start_lat",
    "start_lng",
    "end_lat",
    "end_lng",
    "member_casual",
]


class SourceError(Exception):
    """The file itself is unusable: broken archive, wrong checksum or wrong columns."""

    def __init__(self, check: str, message: str):
        super().__init__(message)
        self.check = check


@dataclass(frozen=True)
class RemoteFile:
    city: str
    month: date
    key: str
    etag: str
    size: int
    last_modified: str
    url: str


def session() -> requests.Session:
    s = requests.Session()
    retry = Retry(total=5, backoff_factor=1, status_forcelist=(429, 500, 502, 503, 504))
    s.mount("https://", HTTPAdapter(max_retries=retry))
    return s


def list_files(city: City, http: requests.Session | None = None) -> list[RemoteFile]:
    """Every trip file the operator has published, oldest first."""
    http = http or session()
    found, token = [], None
    while True:
        params = {"list-type": "2", "prefix": city.key_prefix}
        if token:
            params["continuation-token"] = token
        response = http.get(f"{S3}/{city.bucket}", params=params, timeout=60)
        response.raise_for_status()
        page = ET.fromstring(response.content)
        for item in page.findall("s3:Contents", NS):
            key = item.findtext("s3:Key", namespaces=NS)
            month = city.month_of(key)
            if month is None:
                continue
            found.append(
                RemoteFile(
                    city=city.key,
                    month=month,
                    key=key,
                    etag=item.findtext("s3:ETag", namespaces=NS).strip('"'),
                    size=int(item.findtext("s3:Size", namespaces=NS)),
                    last_modified=item.findtext("s3:LastModified", namespaces=NS),
                    url=f"{S3}/{city.bucket}/{key}",
                )
            )
        token = page.findtext("s3:NextContinuationToken", namespaces=NS)
        if not token:
            break
    return sorted(found, key=lambda f: f.month)


def download(remote: RemoteFile, landing: Path, http: requests.Session | None = None) -> Path:
    """Save the file unchanged. The ETag is part of the path, so revisions never overwrite."""
    target = landing / remote.city / f"{remote.month:%Y-%m}" / remote.etag[:12] / remote.key
    if target.exists() and target.stat().st_size == remote.size:
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".part")
    digest = hashlib.md5(usedforsecurity=False)
    with (http or session()).get(remote.url, stream=True, timeout=120) as response:
        response.raise_for_status()
        with partial.open("wb") as out:
            for chunk in response.iter_content(1 << 20):
                out.write(chunk)
                digest.update(chunk)
    size = partial.stat().st_size
    if size != remote.size:
        partial.unlink()
        raise SourceError("download", f"got {size:,} bytes, the source lists {remote.size:,}")
    # A single-part S3 upload has the MD5 as its ETag; multi-part ETags contain a dash.
    if "-" not in remote.etag and digest.hexdigest() != remote.etag:
        partial.unlink()
        raise SourceError("download", "checksum does not match the source")
    partial.rename(target)
    return target


def unpack(archive: Path, workdir: Path) -> list[Path]:
    """Extract the data CSVs, skipping the macOS metadata files some archives carry."""
    workdir.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(archive) as zf:
            names = [n for n in zf.namelist() if n.lower().endswith(".csv") and "__MACOSX" not in n]
            paths = []
            for i, name in enumerate(sorted(names)):
                out = workdir / f"{i:02d}.csv"  # never trust names inside an archive
                with zf.open(name) as src, out.open("wb") as dst:
                    shutil.copyfileobj(src, dst, 1 << 20)
                paths.append(out)
    except (zipfile.BadZipFile, EOFError, OSError) as exc:
        raise SourceError("archive", f"the zip file cannot be read ({exc})") from exc
    if not paths:
        raise SourceError("archive", "the zip file has no CSV inside")
    return paths


def check_header(path: Path) -> list[str]:
    """Return unexpected extra columns; raise if a required one is missing."""
    with path.open(encoding="utf-8-sig") as f:
        header = [c.strip().strip('"').lower() for c in f.readline().strip().split(",")]
    missing = [c for c in COLUMNS if c not in header]
    extra = [c for c in header if c not in COLUMNS]
    if missing:
        raise SourceError(
            "columns",
            f"missing column(s) {', '.join(missing)}"
            + (f"; new column(s) {', '.join(extra)}" if extra else ""),
        )
    return extra


def to_parquet(csvs: list[Path], out: Path, month: date, source_file: str) -> list[str]:
    """Typed-as-text Parquet plus lineage columns. Types are decided later, in SQL.

    Reading everything as text matters: from October 2026 ride ids are all digits, so a
    type-guessing loader would flip the column from text to a number half way through history.
    """
    extra = sorted({c for p in csvs for c in check_header(p)})
    out.parent.mkdir(parents=True, exist_ok=True)
    columns = ", ".join(f"nullif(trim({c}), '') as {c}" for c in COLUMNS)
    con = duckdb.connect()
    try:
        con.execute(
            f"""
            copy (
                select {columns},
                    cast(? as date) as _file_month,
                    cast(? as varchar) as _source_file,
                    row_number() over () as _row_number,
                    cast(now() at time zone 'UTC' as timestamp) as _loaded_at
                from read_csv(?, header = true, all_varchar = true, union_by_name = true,
                              normalize_names = false)
            ) to '{str(out).replace("'", "''")}' (format parquet, compression zstd)
            """,
            [month, source_file, [str(p) for p in csvs]],
        )
    except duckdb.Error as exc:
        raise SourceError("parse", f"the CSV cannot be parsed ({str(exc)[:200]})") from exc
    finally:
        con.close()
    return extra
