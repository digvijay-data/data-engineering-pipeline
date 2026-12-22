from datetime import date

import duckdb
import pytest

from rideflow import source
from rideflow.config import add_months, load
from tests.builder import rows_for, write_zip

JAN = date(2025, 1, 1)


class Response:
    def __init__(self, body):
        self.content = body

    def raise_for_status(self):
        pass

    def iter_content(self, _):
        yield self.content

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass


class Http:
    def __init__(self, *bodies):
        self.bodies, self.calls = list(bodies), []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return Response(self.bodies.pop(0))


def page(keys, token=None):
    items = "".join(
        f"<Contents><Key>{k}</Key><ETag>&quot;abc&quot;</ETag><Size>5</Size>"
        f"<LastModified>2026-01-01T00:00:00Z</LastModified></Contents>"
        for k in keys
    )
    more = f"<NextContinuationToken>{token}</NextContinuationToken>" if token else ""
    ns = "http://s3.amazonaws.com/doc/2006-03-01/"
    return f"<ListBucketResult xmlns='{ns}'>{items}{more}</ListBucketResult>".encode()


def test_listing_handles_name_variants_and_paging():
    city = load().cities["jersey_city"]
    http = Http(
        page(["JC-202511-citibike-tripdata.csv.zip", "index.html"], token="t"),
        page(["JC-202510-citibike-tripdata.zip", "202510-citibike-tripdata.zip"]),
    )
    months = [f.month for f in source.list_files(city, http)]
    assert months == [date(2025, 10, 1), date(2025, 11, 1)]
    assert http.calls[1][1]["params"]["continuation-token"] == "t"


def remote(body, etag, size=None):
    return source.RemoteFile("chicago", JAN, "f.zip", etag, size or len(body), "", "https://x/f")


def test_download_rejects_wrong_size_and_checksum(tmp_path):
    with pytest.raises(source.SourceError, match="bytes"):
        source.download(remote(b"hello", "x-2", size=99), tmp_path, Http(b"hello"))
    with pytest.raises(source.SourceError, match="checksum"):
        source.download(remote(b"hello", "0" * 32), tmp_path, Http(b"hello"))
    assert not [p for p in tmp_path.rglob("*") if p.is_file()]
    good = remote(b"hello", "5d41402abc4b2a76b9719d911017c592")
    path = source.download(good, tmp_path, Http(b"hello"))
    assert path.read_bytes() == b"hello"
    assert source.download(good, tmp_path, Http()) == path  # second time: no request


def test_all_digit_ids_stay_text(tmp_path):
    city = load().cities["chicago"]
    archive = write_zip(tmp_path / "a.zip", rows_for(city, JAN, 2, numeric_ids=True))
    out = tmp_path / "a.parquet"
    assert source.to_parquet(source.unpack(archive, tmp_path / "w"), out, JAN, "a.zip") == []
    kind, longest = duckdb.sql(
        f"select any_value(typeof(ride_id)), max(length(ride_id)) from '{out}'"
    ).fetchall()[0]
    assert (kind, longest) == ("VARCHAR", 19)


def test_missing_column_is_named_in_the_error(tmp_path):
    columns = [c if c != "member_casual" else "rider_type" for c in source.COLUMNS]
    archive = write_zip(tmp_path / "a.zip", [{"rider_type": "member"}], columns=columns)
    with pytest.raises(source.SourceError, match="member_casual; new column.*rider_type"):
        source.to_parquet(source.unpack(archive, tmp_path / "w"), tmp_path / "o", JAN, "a")


def test_archive_that_is_not_a_zip(tmp_path):
    bad = tmp_path / "bad.zip"
    bad.write_bytes(b"<html>503</html>")
    with pytest.raises(source.SourceError, match="cannot be read"):
        source.unpack(bad, tmp_path / "w")


def test_add_months_crosses_years():
    assert add_months(date(2026, 1, 1), -1) == date(2025, 12, 1)
    assert add_months(date(2025, 11, 1), 14) == date(2027, 1, 1)
