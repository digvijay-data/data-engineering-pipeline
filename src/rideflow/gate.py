"""The gate every monthly file passes before it may touch the warehouse.

`profile()` measures a file, `run_checks()` compares it with fixed rules and with earlier
months of the same city. A `block` keeps the file out; a `warn` lets it in and tells someone.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

import duckdb

from .config import City, add_months

PASS, WARN, BLOCK = "pass", "warn", "block"
BIKES = ("classic_bike", "electric_bike", "docked_bike", "electric_scooter")
RIDERS = ("member", "casual")


@dataclass(frozen=True)
class Check:
    name: str
    status: str
    observed: str
    expected: str
    message: str = ""


def profile(parquet: Path, city: City, month: date) -> dict:
    """Everything the checks need, in one small JSON-friendly dict."""
    south, west, north, east = city.bbox
    con = duckdb.connect()
    try:
        con.execute(
            """
            create temp view t as
            select *, try_cast(started_at as timestamp) as s, try_cast(ended_at as timestamp) as e,
                try_cast(start_lat as double) as lat, try_cast(start_lng as double) as lng
            from read_parquet(?)
            """.replace("?", "'" + str(parquet).replace("'", "''") + "'")
        )
        cursor = con.execute(
            f"""
            select
                count(*) as row_count,
                count(*) filter (ride_id is null) as null_ids,
                count(ride_id) - count(distinct ride_id) as duplicate_ids,
                count(*) filter (s is null or e is null) as bad_timestamps,
                -- clocks go back at 2am, so a trip may legally "end before it starts" at 1am
                count(*) filter (e < s and not (hour(s) = 1 and month(s) = 11 and day(s) <= 7
                    and dayofweek(s) = 0)) as negative_durations,
                count(*) filter (date_trunc('month', s) = $month
                    or date_trunc('month', e) = $month) as in_month,
                count(*) filter (lat not between {south} and {north}
                    or lng not between {west} and {east}) as outside_city,
                count(*) filter (rideable_type is null
                    or lower(rideable_type) not in {BIKES}) as unknown_bikes,
                count(*) filter (member_casual is null
                    or lower(member_casual) not in {RIDERS}) as unknown_riders,
                count(*) filter (start_station_id is null) as no_start_station,
                count(*) filter (regexp_full_match(ride_id, '[0-9]+')) as numeric_ids,
                median(date_diff('second', s, e)) as median_seconds,
                count(*) filter (s < $month and e >= $month) as crosses_in,
                count(*) filter (s < $next and e >= $next) as crosses_out
            from t
            """,
            {"month": month, "next": add_months(month, 1)},
        )
        names = [d[0] for d in cursor.description]
        result = dict(zip(names, cursor.fetchone(), strict=True))
        days = {
            r[0]
            for r in con.execute(
                "select distinct day(s) from t where date_trunc('month', s) = ?", [month]
            ).fetchall()
        }
        n_days = (add_months(month, 1) - month).days
        result["missing_days"] = [d for d in range(1, n_days + 1) if d not in days]
        hours = dict(
            con.execute("select hour(s), count(*) from t where s is not null group by 1").fetchall()
        )
        total = sum(hours.values()) or 1
        result["hour_share"] = [round(hours.get(h, 0) / total, 5) for h in range(24)]
        result["station_ids"] = [
            r[0]
            for r in con.execute(
                "select distinct start_station_id from t "
                "where start_station_id is not null order by 1"
            ).fetchall()
        ]
        return result
    finally:
        con.close()


def _share(part: float, whole: float) -> float:
    return part / whole if whole else 0.0


def _limit(name: str, share: float, limit: float, message: str, status: str = BLOCK) -> Check:
    bad = share > limit
    return Check(name, status if bad else PASS, f"{share:.3%}", f"at most {limit:.3%}",
                 message if bad else "")  # fmt: skip


def clock_shift(now: list[float], before: list[float]) -> tuple[int, float]:
    """How many hours to move `now` so that it fits `before` best, and how much better it then fits.

    Seasons stretch a day but do not slide it, so a file whose day fits better after sliding it has
    the wrong clock. A plain distance misses one hour: summer and winter differ by nearly as much.
    """
    miss = {}
    for hours in range(-11, 13):
        moved = [now[(h + hours) % 24] for h in range(24)]
        miss[hours] = sum(abs(a - b) for a, b in zip(moved, before, strict=True)) / 2
    best = min(miss, key=lambda h: (miss[h], abs(h)))
    return best, miss[0] / max(miss[best], 1e-9)


def convention(p: dict) -> str | None:
    """Is a trip that runs past midnight on the last day filed under its start or end month?"""
    if p["crosses_in"] and not p["crosses_out"]:
        return "end month"
    if p["crosses_out"] and not p["crosses_in"]:
        return "start month"
    return None


def run_checks(
    current: dict,
    rules: dict,
    previous: dict | None = None,
    last_year: dict | None = None,
    last_year_previous: dict | None = None,
) -> list[Check]:
    n = current["row_count"]
    if n == 0:
        return [Check("row_count", BLOCK, "0", "more than 0", "The file has no trips")]
    out = [
        _limit("ride_id_present", _share(current["null_ids"], n), rules["max_null_id_share"],
               "Trips without an id cannot be de-duplicated"),
        _limit("ride_id_unique", _share(current["duplicate_ids"], n),
               rules["max_duplicate_share"], "The file repeats the same trips"),
        _limit("timestamps_valid", _share(current["bad_timestamps"], n),
               rules["max_bad_timestamp_share"], "Start or end times cannot be read"),
        _limit("trip_direction", _share(current["negative_durations"], n),
               rules["max_negative_duration_share"], "Trips end before they start"),
        _limit("inside_city", _share(current["outside_city"], n),
               rules["max_outside_city_share"], "Trips start outside the city's area"),
        _limit("bike_types_known", _share(current["unknown_bikes"], n),
               rules["max_unknown_category_share"], "New or missing bike type", WARN),
        _limit("rider_types_known", _share(current["unknown_riders"], n),
               rules["max_unknown_category_share"], "New or missing rider type", BLOCK),
    ]  # fmt: skip

    in_month = _share(current["in_month"], n)
    bad = in_month < rules["min_in_month_share"]
    out.append(
        Check("right_month", BLOCK if bad else PASS, f"{in_month:.1%}",
              f"at least {rules['min_in_month_share']:.0%}",
              "Most trips belong to a different month than the file name says" if bad else "")
    )  # fmt: skip
    missing = current["missing_days"]
    # One empty day can be real: Jersey City shut down for the blizzard of 23 Feb 2026.
    status = PASS if not missing else WARN if len(missing) <= rules["max_missing_days"] else BLOCK
    out.append(
        Check("all_days_present", status,
              "none missing" if not missing else f"missing days {missing[:10]}", "every day",
              f"No trips at all on day {', '.join(map(str, missing[:10]))} of the month"
              if missing else "")
    )  # fmt: skip
    if previous is None:
        return out

    # Volume. Winter is a third of summer, so compare with last year once there is one.
    if last_year and last_year_previous:
        growth = previous["row_count"] / last_year_previous["row_count"]
        expected, (low, high) = last_year["row_count"] * growth, rules["seasonal_row_ratio"]
        basis = "last year, adjusted for growth"
    else:
        expected, (low, high) = previous["row_count"], rules["previous_row_ratio"]
        basis = "last month"
    ratio = n / expected
    bad = not low <= ratio <= high
    out.append(
        Check("row_count", BLOCK if bad else PASS, f"{n:,} ({ratio:.2f}x expected)",
              f"{low}x to {high}x of {expected:,.0f} ({basis})",
              f"Trip count is {ratio:.0%} of what {basis} suggests" if bad else "")
    )  # fmt: skip

    shift = sum(
        abs(a - b)
        for a, b in zip(current["hour_share"], previous["hour_share"], strict=True)
    ) / 2  # fmt: skip
    limit = rules["max_hour_profile_shift"]
    out.append(
        Check("hour_of_day_pattern", BLOCK if shift > limit else PASS, f"{shift:.0%} moved",
              f"at most {limit:.0%}",
              "Trips moved to different hours of the day; the time zone may have changed"
              if shift > limit else "")
    )  # fmt: skip

    hours, better = clock_shift(current["hour_share"], previous["hour_share"])
    bad = hours != 0 and better > rules["max_clock_fit_gain"]
    out.append(
        Check("clock", BLOCK if bad else PASS,
              f"fits {better:.1f}x better moved by {abs(hours)} h" if hours else "fits as it is",
              "the same clock as last month",
              f"All times look {abs(hours)} hour{'s' if abs(hours) > 1 else ''} "
              f"{'late' if hours > 0 else 'early'}; the time zone may have changed" if bad else "")
    )  # fmt: skip

    ratio = (current["median_seconds"] or 0) / (previous["median_seconds"] or 1)
    low, high = rules["duration_ratio"]
    bad = not low <= ratio <= high
    out.append(
        Check("trip_length", BLOCK if bad else PASS,
              f"median {current['median_seconds'] or 0:.0f}s ({ratio:.2f}x last month)",
              f"{low}x to {high}x", "Typical trip length jumped" if bad else "")
    )  # fmt: skip

    now_null = _share(current["no_start_station"], n)
    was_null = _share(previous["no_start_station"], previous["row_count"])
    limit = rules["max_station_null_change"]
    bad = abs(now_null - was_null) > limit
    out.append(
        Check("station_coverage", WARN if bad else PASS, f"{now_null:.1%} without a station",
              f"within {limit * 100:.0f} points of {was_null:.1%}",
              f"Trips without a start station went from {was_null:.0%} to {now_null:.0%}. "
              "Station trends across this month are not comparable" if bad else "")
    )  # fmt: skip

    known = set(previous["station_ids"])
    ids = current["station_ids"]
    overlap = _share(sum(i in known for i in ids), len(ids))
    bad = overlap < rules["min_station_id_overlap"]
    out.append(
        Check("station_ids_stable", WARN if bad else PASS, f"{overlap:.0%} seen last month",
              f"at least {rules['min_station_id_overlap']:.0%}",
              f"{len(ids) - round(overlap * len(ids)):,} of {len(ids):,} station ids are new. The "
              "operator has probably renumbered its stations" if bad else "")
    )  # fmt: skip

    now_num = _share(current["numeric_ids"], n) > 0.5
    was_num = _share(previous["numeric_ids"], previous["row_count"]) > 0.5
    kind = {True: "all digits", False: "letters and digits"}
    out.append(
        Check("ride_id_format", WARN if now_num != was_num else PASS, kind[now_num],
              kind[was_num],
              f"Trip ids changed from {kind[was_num]} to {kind[now_num]}. Tools that guess types "
              "may round or reject them" if now_num != was_num else "")
    )  # fmt: skip

    now_conv, was_conv = convention(current), convention(previous)
    changed = bool(now_conv and was_conv and now_conv != was_conv)
    effect = (
        "trips running past midnight at the start of this month are in no file"
        if now_conv == "start month"
        else "trips running past midnight at the start of this month are in two files"
    )
    out.append(
        Check("month_boundary", WARN if changed else PASS, f"filed by {now_conv or 'unknown'}",
              f"filed by {was_conv or 'unknown'}",
              f"Overnight trips are now filed by {now_conv}: {effect}" if changed else "")
    )  # fmt: skip
    return out


def verdict(checks: list[Check]) -> str:
    statuses = {c.status for c in checks}
    return BLOCK if BLOCK in statuses else WARN if WARN in statuses else PASS


def to_rows(checks: list[Check], **common) -> list[dict]:
    return [
        {**common, "check_name": c.name, **{k: v for k, v in asdict(c).items() if k != "name"}}
        for c in checks
    ]


def dumps(p: dict) -> str:
    return json.dumps(p, separators=(",", ":"), default=float)
