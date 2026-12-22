"""Command line entry point: `rideflow <command>`."""

from __future__ import annotations

import argparse
import logging
import sys

from . import __version__, alerts, config, pipeline


def _months(args) -> dict:
    return {
        "start": config.parse_month(args.start) if args.start else None,
        "end": config.parse_month(args.end) if args.end else None,
    }


def cmd_ingest(args, settings) -> int:
    for city in args.city or list(settings.cities):
        r = pipeline.ingest_city(settings, city, force=args.force, **_months(args))
        print(
            f"{city}: {len(r.loaded)} file(s) loaded ({r.rows:,} trips), {r.skipped} unchanged, "
            f"{len(r.warned)} with warnings, {len(r.blocked)} blocked"
        )
    # Blocked files are reported by `notify`; they do not stop the good ones.
    return 0


def cmd_weather(args, settings) -> int:
    print(f"weather: {pipeline.refresh_weather(settings):,} readings")
    return 0


def cmd_transform(args, settings) -> int:
    return pipeline.run_dbt(settings, ["build"], full_refresh=args.full_refresh)


def cmd_notify(args, settings) -> int:
    sent = alerts.notify(settings)
    for a in sent:
        print(f"[{a.severity}] {a.title}: {a.detail}")
    print(f"{len(sent)} new alert(s)")
    return 0


def cmd_run(args, settings) -> int:
    cmd_ingest(args, settings)
    cmd_weather(args, settings)
    code = cmd_transform(args, settings)
    cmd_notify(args, settings)
    return code


def cmd_evaluate(args, settings) -> int:
    from .evaluate import main

    return main(settings)


def cmd_snapshot(args, settings) -> int:
    from .snapshot import export

    for name, rows in export(settings).items():
        print(f"{name}: {rows:,} rows")
    return 0


def cmd_dbt(args, settings) -> int:
    return pipeline.run_dbt(settings, args.args)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rideflow", description=__doc__)
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    def add(name, func, text):
        p = sub.add_parser(name, help=text)
        p.set_defaults(func=func)
        return p

    ingest = add("ingest", cmd_ingest, "download, check and load new trip files")
    run = add("run", cmd_run, "ingest + weather + transform + notify")
    for p in (ingest, run):
        p.add_argument("--city", action="append", help="repeatable; default is every city")
        p.add_argument("--start", help="first month, YYYY-MM")
        p.add_argument("--end", help="last month, YYYY-MM")
        p.add_argument("--force", action="store_true", help="reload unchanged files too")
    transform = add("transform", cmd_transform, "run dbt models and tests")
    for p in (run, transform):
        p.add_argument("--full-refresh", action="store_true", help="rebuild all history")
    add("weather", cmd_weather, "refresh NOAA weather")
    add("notify", cmd_notify, "send new alerts")
    add("evaluate", cmd_evaluate, "inject faults into real files and score the gate")
    add("snapshot", cmd_snapshot, "export the small tables the dashboard demo uses")
    dbt = sub.add_parser("dbt", help="any dbt command, e.g. rideflow dbt -- test")
    dbt.add_argument("args", nargs=argparse.REMAINDER)
    dbt.set_defaults(func=cmd_dbt)
    return parser


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    args = build_parser().parse_args(argv)
    settings = config.load()
    unknown = set(getattr(args, "city", None) or []) - set(settings.cities)
    if unknown:
        print(f"Unknown city: {', '.join(sorted(unknown))}", file=sys.stderr)
        return 2
    return args.func(args, settings)


if __name__ == "__main__":
    raise SystemExit(main())
