"""Turn check results into messages a person can act on, and send each one once."""

from __future__ import annotations

import html
import logging
import os
import smtplib
from dataclasses import dataclass
from datetime import date, timedelta
from email.message import EmailMessage

import requests

from .config import Settings, add_months
from .pipeline import new_run_id, now
from .warehouse import Warehouse, connect

log = logging.getLogger("rideflow")
ORDER = {"critical": 0, "warning": 1}


@dataclass(frozen=True)
class Alert:
    key: str
    severity: str  # critical | warning
    title: str
    detail: str


def file_alerts(wh: Warehouse, settings: Settings) -> list[Alert]:
    rows = wh.query(
        "select c.city, c.file_month, c.check_name, c.status, c.message, l.etag "
        "from ops.check_results c join ops.file_log l on l.run_id = c.run_id "
        "and l.city = c.city and l.file_month = c.file_month "
        "where c.status in ('warn', 'block') order by c.file_month, c.city, c.check_name"
    )
    out = []
    for r in rows:
        label, month = settings.cities[r["city"]].label, f"{r['file_month']:%b %Y}"
        blocked = r["status"] == "block"
        out.append(
            Alert(
                key=f"file:{r['city']}:{r['file_month']}:{r['etag'][:12]}:{r['check_name']}",
                severity="critical" if blocked else "warning",
                title=f"{label}, {month}: " + ("file NOT loaded" if blocked else "file loaded"),
                detail=r["message"]
                + (". The previous data for this month, if any, is still in place." if blocked
                   else "."),
            )
        )  # fmt: skip
    return out


def freshness_alerts(wh: Warehouse, settings: Settings, today: date) -> list[Alert]:
    out, rule = [], settings.freshness
    due = add_months(today.replace(day=1), -1 if today.day >= rule["trips_due_day"] else -2)
    newest = {
        r["city"]: r["m"]
        for r in wh.query(
            "select city, max(file_month) as m from ops.file_log "
            "where status = 'loaded' group by city"
        )
    }
    for city in settings.cities.values():
        latest = newest.get(city.key)
        if latest is None or latest < due:
            have = f"{latest:%b %Y}" if latest else "nothing"
            out.append(
                Alert(f"late:{city.key}:{due}", "critical", f"{city.label}: data is late",
                      f"The {due:%b %Y} file should be loaded by now; the newest is {have}.")
            )  # fmt: skip
    weather = {
        r["station_id"]: r["d"]
        for r in wh.query(
            "select station_id, max(observed_on) as d from raw.weather group by station_id"
        )
    }
    limit = today - timedelta(days=rule["weather_max_lag_days"])
    for city in settings.cities.values():
        latest = weather.get(city.weather_station)
        if latest is None or latest < limit:
            out.append(
                Alert(f"weather:{city.key}:{latest}", "warning", f"{city.label}: weather is late",
                      f"The newest NOAA reading is from {latest or 'never'}.")
            )  # fmt: skip
    return out


def unusual_day_alerts(wh: Warehouse, settings: Settings) -> list[Alert]:
    """Recent days that weather and holidays do not explain (see mart_daily_city.day_type)."""
    if not wh.has_table("marts", "mart_daily_city"):  # dbt has never succeeded yet
        return []
    rows = wh.query(
        "select city, trip_date, trips, expected_trips, day_type, "
        "max(trip_date) over (partition by city) as newest "
        "from marts.mart_daily_city"
    )
    return [
        Alert(
            f"day:{r['city']}:{r['trip_date']}",
            "warning",
            f"{settings.cities[r['city']].label}, {r['trip_date']:%d %b %Y}: unusually quiet",
            f"{r['trips']:,} trips against about {r['expected_trips']:,.0f} on a normal "
            f"{r['trip_date']:%A}, with no snow, rain or holiday to explain it.",
        )
        for r in rows
        if r["day_type"] == "check data" and (r["newest"] - r["trip_date"]).days <= 35
    ]


def pending(wh: Warehouse, alerts: list[Alert]) -> list[Alert]:
    sent = {r["alert_key"] for r in wh.query("select distinct alert_key from ops.alerts")}
    fresh = {a.key: a for a in alerts if a.key not in sent}
    return sorted(fresh.values(), key=lambda a: ORDER[a.severity])


def slack_payload(alerts: list[Alert]) -> dict:
    icon = {"critical": ":red_circle:", "warning": ":large_yellow_circle:"}
    blocks = [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": f"Data pipeline: {len(alerts)} alert(s)"},
        }
    ]
    for a in alerts[:20]:  # Slack allows 50 blocks per message
        text = f"{icon[a.severity]} *{a.title}*\n{a.detail}"
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": text[:2900]}})
    if len(alerts) > 20:
        more = f"...and {len(alerts) - 20} more in ops.alerts"
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": more}]})
    return {"text": f"Data pipeline: {len(alerts)} alert(s)", "blocks": blocks}


def email_message(alerts: list[Alert]) -> EmailMessage:
    message = EmailMessage()
    critical = sum(a.severity == "critical" for a in alerts)
    message["Subject"] = f"[Data pipeline] {critical} critical, {len(alerts) - critical} warning"
    message.set_content("\n\n".join(f"[{a.severity}] {a.title}\n{a.detail}" for a in alerts))
    rows = "".join(
        f"<tr><td style='padding:8px;border-left:4px solid "
        f"{'#d03b3b' if a.severity == 'critical' else '#fab219'}'>"
        f"<b>{html.escape(a.title)}</b> ({a.severity})<br>{html.escape(a.detail)}</td></tr>"
        for a in alerts
    )
    message.add_alternative(
        f"<table style='font-family:sans-serif;border-spacing:0 8px'>{rows}</table>",
        subtype="html",
    )
    return message


def deliver(alerts: list[Alert], settings: Settings) -> list[str]:
    """Send to every configured channel. With none configured, write an .eml to the outbox."""
    channels = []
    if url := os.environ.get("SLACK_WEBHOOK_URL"):
        requests.post(url, json=slack_payload(alerts), timeout=30).raise_for_status()
        channels.append("slack")
    message = email_message(alerts)
    if (host := os.environ.get("SMTP_HOST")) and (to := os.environ.get("ALERT_EMAIL_TO")):
        message["From"] = os.environ.get("ALERT_EMAIL_FROM", to)
        message["To"] = to
        with smtplib.SMTP(host, int(os.environ.get("SMTP_PORT", "587")), timeout=30) as smtp:
            smtp.starttls()
            if user := os.environ.get("SMTP_USER"):
                smtp.login(user, os.environ["SMTP_PASSWORD"])
            smtp.send_message(message)
        channels.append("email")
    if not channels:
        outbox = settings.data_dir / "outbox"
        outbox.mkdir(parents=True, exist_ok=True)
        path = outbox / f"alerts-{now():%Y%m%dT%H%M%S%f}.eml"
        path.write_bytes(message.as_bytes())
        channels.append(str(path))
    return channels


def notify(settings: Settings, today: date | None = None, run_id: str | None = None) -> list[Alert]:
    run_id = run_id or new_run_id()
    with connect(settings) as wh:
        wh.ensure(list(settings.cities))
        alerts = [
            *file_alerts(wh, settings),
            *freshness_alerts(wh, settings, today or now().date()),
            *unusual_day_alerts(wh, settings),
        ]
        fresh = pending(wh, alerts)
        if fresh:
            log.info("alerts sent to %s", ", ".join(deliver(fresh, settings)))
            wh.append(
                "alerts",
                [
                    {
                        "alert_key": a.key,
                        "run_id": run_id,
                        "severity": a.severity,
                        "title": a.title,
                        "detail": a.detail,
                        "logged_at": now(),
                    }
                    for a in fresh
                ],
            )
    return fresh
