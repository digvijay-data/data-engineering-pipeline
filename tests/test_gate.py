import copy
from datetime import date

import pytest

from rideflow import gate
from rideflow.config import load

RULES = load().gate
BASE = {
    "row_count": 10_000, "null_ids": 0, "duplicate_ids": 0, "bad_timestamps": 0,
    "negative_durations": 0, "in_month": 10_000, "outside_city": 0, "unknown_bikes": 0,
    "unknown_riders": 0, "no_start_station": 1_500, "numeric_ids": 0, "median_seconds": 600,
    "crosses_in": 5, "crosses_out": 0, "missing_days": [], "hour_share": [1 / 24] * 24,
    "station_ids": [str(i) for i in range(100)],
}  # fmt: skip


def verdicts(previous=BASE, **changes):
    current = copy.deepcopy(BASE) | changes
    checks = gate.run_checks(current, RULES, previous=previous)
    return {c.name: c.status for c in checks if c.status != gate.PASS}


def test_a_normal_file_passes():
    assert verdicts() == {}
    assert gate.verdict(gate.run_checks(BASE, RULES)) == gate.PASS


@pytest.mark.parametrize(
    ("change", "check", "status"),
    [
        ({"null_ids": 1}, "ride_id_present", "block"),
        ({"duplicate_ids": 11}, "ride_id_unique", "block"),
        ({"bad_timestamps": 11}, "timestamps_valid", "block"),
        ({"negative_durations": 6}, "trip_direction", "block"),
        ({"outside_city": 11}, "inside_city", "block"),
        ({"unknown_riders": 11}, "rider_types_known", "block"),
        ({"unknown_bikes": 11}, "bike_types_known", "warn"),
        ({"in_month": 9_000}, "right_month", "block"),
        ({"missing_days": [23]}, "all_days_present", "warn"),
        ({"missing_days": [23, 24]}, "all_days_present", "block"),
        ({"median_seconds": 10}, "trip_length", "block"),
        ({"hour_share": [1 / 12] * 12 + [0] * 12}, "hour_of_day_pattern", "block"),
        ({"no_start_station": 500}, "station_coverage", "warn"),
        ({"station_ids": ["new" + str(i) for i in range(100)]}, "station_ids_stable", "warn"),
        ({"numeric_ids": 10_000}, "ride_id_format", "warn"),
        ({"crosses_in": 0, "crosses_out": 5}, "month_boundary", "warn"),
    ],
)
def test_each_check(change, check, status):
    assert verdicts(**change) == {check: status}


def test_volume_uses_last_year_once_there_is_one():
    december = BASE | {"row_count": 4_000, "in_month": 4_000, "no_start_station": 600}
    year = {"last_year": BASE | {"row_count": 3_900}, "last_year_previous": BASE}
    checks = gate.run_checks(december, RULES, previous=BASE, **year)
    assert gate.verdict(checks) == gate.PASS
    halved = december | {"row_count": 2_000, "in_month": 2_000, "no_start_station": 300}
    failed = [
        c for c in gate.run_checks(halved, RULES, previous=BASE, **year) if c.status == "block"
    ]
    assert [c.name for c in failed] == ["row_count"]
    assert "last year" in failed[0].message


def test_empty_file_blocks():
    assert gate.verdict(gate.run_checks(BASE | {"row_count": 0}, RULES)) == gate.BLOCK


def test_comparison_steps_over_a_blocked_month():
    from rideflow.pipeline import comparisons

    history = {date(2026, 1, 1): {"n": 1}, date(2025, 1, 1): {"n": 2}, date(2025, 3, 1): {"n": 3}}
    found = comparisons(history, date(2026, 3, 1))  # February was blocked
    assert found == {"previous": {"n": 1}, "last_year": {"n": 3}, "last_year_previous": {"n": 2}}
