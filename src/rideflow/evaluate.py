"""Score the gate: break real files in known ways and see what it notices.

Uses the files already in the landing folder and the profiles in the warehouse. Each broken file
is judged exactly as the pipeline would judge it, but nothing is written to the warehouse.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from pathlib import Path

import duckdb

from . import gate, source
from .config import City, Settings, add_months
from .faults import FAULTS, apply_sql
from .pipeline import comparisons, loaded_profiles
from .warehouse import connect

MONTHS = [date(2026, 3, 1), date(2026, 7, 1), date(2026, 11, 1)]


def _archive(settings: Settings, city: str, month: date) -> Path:
    found = sorted((settings.data_dir / "landing" / city / f"{month:%Y-%m}").glob("*/*.zip"))
    if not found:
        raise FileNotFoundError(f"No landed file for {city} {month:%Y-%m}; run `rideflow ingest`")
    return found[-1]


def _judge(parquet: Path, city: City, month: date, history: dict, rules: dict) -> list[gate.Check]:
    measured = gate.profile(parquet, city, month)
    return gate.run_checks(measured, rules, **comparisons(history, month))


def score_file(settings: Settings, city: City, month: date, history: dict) -> list[dict]:
    work = Path(tempfile.mkdtemp(prefix="rideflow-eval-"))
    con = duckdb.connect(config={"threads": 1})
    try:
        paths = {}
        for name, m in (("clean", month), ("other", add_months(month, -1))):
            paths[name] = work / f"{name}.parquet"
            csvs = source.unpack(_archive(settings, city.key, m), work / name)
            source.to_parquet(csvs, paths[name], m, name)
            shutil.rmtree(work / name)
        already = {
            c.name
            for c in _judge(paths["clean"], city, month, history, settings.gate)
            if c.status != gate.PASS
        }
        measured = gate.profile(paths["clean"], city, month)
        numeric = measured["numeric_ids"] > measured["row_count"] / 2
        rows = []
        for fault in FAULTS:
            if fault.only_numeric_ids and not numeric:
                continue
            try:
                if fault.damage:
                    broken = work / "broken.zip"
                    fault.damage(_archive(settings, city.key, month), broken)
                    source.to_parquet(
                        source.unpack(broken, work / "csv"), work / "b.parquet", month, "broken"
                    )
                    checks = _judge(work / "b.parquet", city, month, history, settings.gate)
                else:
                    apply_sql(con, fault, paths["clean"], paths["other"], work / "b.parquet", city)
                    checks = _judge(work / "b.parquet", city, month, history, settings.gate)
            except source.SourceError as exc:
                checks = [gate.Check(f"file_{exc.check}", gate.BLOCK, "", "", str(exc))]
            # only count checks the clean file did not already trigger
            hits = [c for c in checks if c.status != gate.PASS and c.name not in already]
            rows.append(
                {
                    "city": city.key,
                    "month": f"{month:%Y-%m}",
                    "fault": fault.name,
                    "verdict": gate.verdict(hits),
                    "checks": sorted(c.name for c in hits),
                }
            )
        return rows
    finally:
        con.close()
        shutil.rmtree(work, ignore_errors=True)


def summarise(rows: list[dict], real: list[dict]) -> dict:
    faults = []
    for fault in FAULTS:
        mine = [r for r in rows if r["fault"] == fault.name]
        if not mine:
            continue
        faults.append(
            {
                "fault": fault.name,
                "story": fault.story,
                "files": len(mine),
                "blocked": sum(r["verdict"] == gate.BLOCK for r in mine),
                "warned": sum(r["verdict"] == gate.WARN for r in mine),
                "missed": sum(r["verdict"] == gate.PASS for r in mine),
                "caught_by": sorted({c for r in mine for c in r["checks"]}),
            }
        )
    return {
        "broken_files": len(rows),
        "caught": sum(f["blocked"] + f["warned"] for f in faults),
        "faults": faults,
        "real_files": real,
    }


def main(settings: Settings) -> int:
    with connect(settings, read_only=True) as wh:
        histories = {c: loaded_profiles(wh, c) for c in settings.cities}
        real = wh.query(
            "select status, count(*) as files from (select city, file_month, "
            "max(case status when 'block' then 2 when 'warn' then 1 else 0 end) as status "
            "from (select *, max(logged_at) over (partition by city, file_month) as latest "
            "from ops.check_results) as x where logged_at = latest group by 1, 2) as y "
            "group by 1 order by 1"
        )
    jobs = [(c, m) for m in MONTHS for c in settings.cities.values()]
    with ProcessPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(score_file, settings, c, m, histories[c.key]) for c, m in jobs]
        rows = [r for f in futures for r in f.result()]
    names = ["pass", "warn", "block"]
    result = summarise(
        rows,
        [{"verdict": names[r["status"]], "files": r["files"]} for r in real],
    )
    out = settings.home / "docs" / "gate_evaluation.json"
    out.write_text(json.dumps(result, indent=2) + "\n")
    print(f"{'fault':22}{'files':>6}{'blocked':>9}{'warned':>8}{'missed':>8}  caught by")
    for f in result["faults"]:
        print(
            f"{f['fault']:22}{f['files']:>6}{f['blocked']:>9}{f['warned']:>8}{f['missed']:>8}  "
            f"{', '.join(f['caught_by'])}"
        )
    print(f"\n{result['caught']} of {result['broken_files']} broken files caught")
    print("Real files:", ", ".join(f"{r['files']} {r['verdict']}" for r in result["real_files"]))
    return 0
