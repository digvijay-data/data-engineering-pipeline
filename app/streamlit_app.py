"""Pipeline dashboard: is the data healthy, what did the pipeline catch, and what does it say?

Reads the small summary tables in data/demo (made by `rideflow snapshot`).
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
CITY = {"chicago": "Chicago", "washington_dc": "Washington DC", "jersey_city": "Jersey City"}
COLOR = {"chicago": "#257de0", "washington_dc": "#f47230", "jersey_city": "#00b894"}
INK, MUTED, GRID = "#191919", "#666666", "#e8e8e8"
GOOD, WARN, BAD = "#0ca30c", "#fab219", "#d03b3b"
VERDICT = {"pass": ("Loaded", "✓", "#dcefdc"), "warn": ("Loaded, with a warning", "!", "#fde8b8"),
           "block": ("Blocked", "✕", "#f3c6c6")}  # fmt: skip
CHECK = {
    "station_ids_stable": "Station ids replaced",
    "station_coverage": "Station coverage jumped",
    "month_boundary": "Overnight trips filed differently",
    "ride_id_format": "Trip id format changed",
    "all_days_present": "Day without trips",
}

st.set_page_config(page_title="Rideflow data pipeline", page_icon="🚲", layout="wide")
st.markdown(
    "<style>.block-container{padding-top:2.6rem;max-width:1240px}"
    "[data-testid=stMetricValue]{font-size:1.7rem}</style>",
    unsafe_allow_html=True,
)


@st.cache_data
def table(name: str) -> pd.DataFrame:
    df = pd.read_parquet(ROOT / "data" / "demo" / f"{name}.parquet")
    for col in ("trip_month", "trip_date", "file_month", "first_month", "last_month"):
        if col in df:
            df[col] = pd.to_datetime(df[col])
    return df


@st.cache_data
def gate_scores() -> dict:
    return json.loads((ROOT / "docs" / "gate_evaluation.json").read_text())


def style(fig: go.Figure, height: int = 340, legend: bool = True) -> go.Figure:
    fig.update_layout(
        height=height, margin=dict(l=8, r=8, t=36 if legend else 12, b=8), plot_bgcolor="#fff",
        paper_bgcolor="#fff", font=dict(color=MUTED, size=13), showlegend=legend,
        legend=dict(orientation="h", y=1.13, x=0, font=dict(color=INK)), bargap=0.25,
        bargroupgap=0.06, hoverlabel=dict(bgcolor="#fff", font_color=INK),
    )  # fmt: skip
    fig.update_xaxes(showgrid=False, linecolor=GRID)
    fig.update_yaxes(gridcolor=GRID, zeroline=False, rangemode="tozero")
    return fig


def show(fig: go.Figure) -> None:
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})


def latest_checks() -> pd.DataFrame:
    checks = table("check_results")
    newest = checks.groupby(["city", "file_month"])["logged_at"].transform("max")
    return checks[checks["logged_at"] == newest]


def page_health() -> None:
    st.title("Pipeline health")
    files = table("file_log").sort_values("logged_at").groupby(["city", "file_month"]).tail(1)
    loaded, quality = files[files.status == "loaded"], table("data_quality")
    checks = latest_checks()
    rank = checks["status"].map({"pass": 0, "warn": 1, "block": 2})
    worst = checks.assign(rank=rank).groupby(["city", "file_month"])["rank"].max().reset_index()

    cols = st.columns(5)
    cols[0].metric("Trips in the warehouse", f"{loaded.row_count.sum() / 1e6:.1f} M")
    cols[1].metric("Files loaded", f"{len(loaded)} of {len(files)}")
    cols[2].metric("Checks run", f"{len(checks):,}")
    cols[3].metric("Duplicates removed", f"{int(quality.duplicates.sum()):,}")
    cols[4].metric("Newest month", f"{loaded.file_month.max():%b %Y}")

    st.subheader("Every file, by month")
    months = sorted(worst.file_month.unique())
    keys = list(VERDICT)
    fig = go.Figure()
    for i, key in enumerate(keys):  # invisible points give the grid a legend
        label, icon, color = VERDICT[key]
        fig.add_scatter(x=[None], y=[None], mode="markers", name=f"{icon} {label}",
                        marker=dict(symbol="square", size=13, color=color,
                                    line=dict(color=[GOOD, WARN, BAD][i], width=1)))  # fmt: skip
    z, text, hover = [], [], []
    for city in CITY:
        mine = worst[worst.city == city].set_index("file_month")["rank"]
        z.append([mine.get(m) for m in months])
        text.append([VERDICT[keys[int(mine[m])]][1] if m in mine else "" for m in months])
        row = []
        for m in months:
            bad = checks[
                (checks.city == city) & (checks.file_month == m) & (checks.status != "pass")
            ]
            notes = "<br>".join(CHECK.get(c, c) for c in bad.check_name) or "All checks passed"
            row.append(f"<b>{CITY[city]}, {pd.Timestamp(m):%b %Y}</b><br>{notes}")
        hover.append(row)
    fig.add_heatmap(
        x=[f"{pd.Timestamp(m):%b<br>%Y}" if pd.Timestamp(m).month in (1, 7) or i == 0
           else f"{pd.Timestamp(m):%b}<br>{' ' * i}" for i, m in enumerate(months)],
        y=list(CITY.values()), z=z, text=text, customdata=hover, texttemplate="%{text}",
        textfont=dict(color=INK, size=14), zmin=0, zmax=2, showscale=False, xgap=3, ygap=3,
        colorscale=[[0, VERDICT["pass"][2]], [0.5, VERDICT["warn"][2]], [1, VERDICT["block"][2]]],
        hovertemplate="%{customdata}<extra></extra>",
    )  # fmt: skip
    fig = style(fig, 250)
    fig.update_layout(legend=dict(y=1.35), margin=dict(t=52))
    fig.update_xaxes(type="category", tickangle=0)
    fig.update_yaxes(
        type="category", autorange="reversed", showgrid=False, tickfont=dict(color=INK)
    )
    show(fig)

    st.subheader("Alerts sent")
    alerts = table("alerts").sort_values("logged_at", kind="stable")
    alerts["Severity"] = alerts.severity.map({"critical": "🔴 Critical", "warning": "🟡 Warning"})
    st.table(
        alerts.rename(columns={"title": "File or city", "detail": "What it means"})[
            ["Severity", "File or city", "What it means"]
        ].set_index("Severity")
    )


def page_findings() -> None:
    st.title("What a direct load would get wrong")
    st.write("Real problems in the published files. None of them causes an error message.")
    churn, dq = table("station_churn"), table("data_quality")
    chi = churn[(churn.city == "chicago")].sort_values("trip_month")
    june = chi[chi.trip_month == "2025-06-01"].iloc[0]

    st.subheader("1. Chicago replaced every station id in June 2025")
    st.write(
        f"Counted on raw ids, **{int(june.raw_closed):,} stations closed and "
        f"{int(june.raw_opened):,} opened** in one month. After matching ids by name and "
        f"position, it was {int(june.closed)} and {int(june.opened)}."
    )
    fig = go.Figure()
    for column, name, color in (("raw_opened", "Raw ids", "#f47230"),
                                ("opened", "After matching", "#257de0")):  # fmt: skip
        fig.add_bar(x=chi.trip_month, y=chi[column], name=name, marker_color=color,
                    hovertemplate="%{x|%b %Y}: %{y:,}<extra>" + name + "</extra>")  # fmt: skip
    fig.update_yaxes(title="Stations opened")
    show(style(fig, 300))

    left, right = st.columns(2)
    with left:
        st.subheader("2. Washington's station gaps halved")
        st.write(
            "Trips without a start station fell from 29% to 14% in August 2025. Station totals "
            "jump that month because more trips name a station, not because more people rode."
        )
        fig = go.Figure()
        for city in CITY:
            d = dq[(dq.city == city) & (dq.trip_month >= "2025-01-01")].sort_values("trip_month")
            fig.add_scatter(x=d.trip_month, y=d.no_start_station / d.valid_trips, name=CITY[city],
                            mode="lines", line=dict(color=COLOR[city], width=2),
                            hovertemplate="%{x|%b %Y}: %{y:.0%}<extra>" + CITY[city] + "</extra>")  # fmt: skip
        fig.update_yaxes(tickformat=".0%")
        fig.update_layout(hovermode="x")
        show(style(fig, 300))
    with right:
        st.subheader("3. Some rides end before they start")
        fixed = int(dq.clock_corrected.sum())
        st.write(
            f"Times are local, with no time zone. When clocks change, some trips get the wrong "
            f"length. The pipeline corrected {fixed:,} and flagged "
            f"{int(dq.clock_ambiguous.sum()):,} that cannot be settled from the file."
        )
        st.dataframe(
            pd.DataFrame(
                [["1:50 → 1:10, clocks go back", "−40 min", "20 min"],
                 ["0:30 → 2:15, clocks go back", "1 h 45", "2 h 45"],
                 ["1:55 → 3:05, clocks go forward", "1 h 10", "10 min"]],
                columns=["Trip in the file", "Simple subtraction", "Real length"],
            ), hide_index=True, width="stretch",
        )  # fmt: skip
    st.subheader("4. Overnight trips are filed differently from month to month")
    st.write(
        f"A ride across midnight on the last day used to go in the later month's file. In April "
        f"2026 that flipped, then flipped back. {int(dq.duplicates.sum())} trips were in two files "
        "(removed), and the overnight rides of 31 March and 30 September 2026 are in no file at "
        "all. They cannot be recovered, so the pipeline reports the gap."
    )


def page_gate() -> None:
    st.title("Testing the gate with broken files")
    scores = gate_scores()
    st.write(
        f"Real monthly files were broken in {len(scores['faults'])} ways, then checked exactly as "
        f"the pipeline checks them. **{scores['caught']} of {scores['broken_files']} broken files "
        "were caught.** What slips through is trips missing evenly across the month."
    )
    df = pd.DataFrame(scores["faults"]).iloc[::-1]
    fig = go.Figure()
    for column, name, color in (("blocked", "Blocked", "#257de0"), ("warned", "Loaded with a warning", "#f2a600"),
                                ("missed", "Missed", "#c9ccd1")):  # fmt: skip
        fig.add_bar(y=df.story, x=df[column], name=name, orientation="h", marker_color=color,
                    marker_line=dict(color="#fff", width=2),
                    text=[v or "" for v in df[column]], textposition="inside", insidetextanchor="middle", textangle=0,
                    textfont=dict(color=INK if column != "blocked" else "#fff"),
                    hovertemplate="%{y}<br>%{x} file(s)<extra>" + name + "</extra>")  # fmt: skip
    fig.update_layout(barmode="stack")
    fig = style(fig, 620)
    fig.update_layout(legend=dict(y=1.06))
    fig.update_xaxes(title="Files", dtick=3)
    fig.update_yaxes(tickfont=dict(color=INK), showgrid=False)
    show(fig)
    real = {r["verdict"]: r["files"] for r in scores["real_files"]}
    st.caption(
        f"The {sum(real.values())} untouched files: {real.get('pass', 0)} passed, "
        f"{real.get('warn', 0)} loaded with a warning, {real.get('block', 0)} blocked."
    )


def page_ridership() -> None:
    st.title("Ridership and weather")
    daily = table("daily_city").sort_values("trip_date")
    col, _ = st.columns([1, 2])
    city = col.selectbox("City", list(CITY), format_func=CITY.get)
    d = daily[daily.city == city]
    year = d[d.trip_date > d.trip_date.max() - pd.Timedelta(days=365)]
    cols = st.columns(4)
    cols[0].metric("Trips, last 12 months", f"{year.trips.sum() / 1e6:.2f} M")
    cols[1].metric("By members", f"{year.member_trips.sum() / year.trips.sum():.0%}")
    cols[2].metric("On electric bikes", f"{year.electric_trips.sum() / year.trips.sum():.0%}")
    cols[3].metric("Typical trip", f"{year.median_minutes.median():.0f} min")
    names = {"snow": "Snow", "rain": "Rain", "holiday": "Holiday", "cold": "Cold",
             "check data": "Unexplained"}  # fmt: skip
    fig = go.Figure()
    fig.add_scatter(x=d.trip_date, y=d.trips, name="Trips per day", mode="lines",
                    line=dict(color="#257de0", width=1.6),
                    hovertemplate="%{x|%a %d %b %Y}: %{y:,}<extra></extra>")  # fmt: skip
    dips = d[d.day_type.isin(names)]
    explained, open_days = dips[dips.day_type != "check data"], dips[dips.day_type == "check data"]
    for rows, name, color, symbol in (
        (explained, "Quiet day, explained", MUTED, "circle"),
        (open_days, "Quiet day, unexplained", BAD, "diamond"),
    ):
        fig.add_scatter(x=rows.trip_date, y=rows.trips, name=name, mode="markers",
                        marker=dict(color=color, size=8, symbol=symbol,
                                    line=dict(color="#fff", width=1.5)),
                        customdata=rows.day_type.map(names),
                        hovertemplate="%{x|%a %d %b %Y}: %{y:,}<br>%{customdata}<extra></extra>")  # fmt: skip
    show(style(fig, 400))
    st.subheader("Quietest days compared with a normal same weekday")
    low = dips.nsmallest(12, "trips_vs_expected")
    st.dataframe(
        pd.DataFrame({
            "Day": low.trip_date.dt.strftime("%a %d %b %Y"),
            "Trips": low.trips.map("{:,}".format),
            "Normal": low.expected_trips.map("{:,.0f}".format),
            "Why": low.day_type.map(names),
            "High °C": low.temp_max_c,
            "Rain mm": low.rain_mm,
            "Snow cm": low.snowfall_mm / 10,
        }), hide_index=True, width="stretch",
    )  # fmt: skip


def page_stations() -> None:
    st.title("Stations")
    stations, flows = table("stations"), table("station_month")
    col, mid, _ = st.columns([1, 1, 1])
    city = col.selectbox("City", list(CITY), format_func=CITY.get)
    months = sorted(flows.trip_month.unique(), reverse=True)
    month = mid.selectbox("Month", months, format_func=lambda m: f"{pd.Timestamp(m):%B %Y}")
    f = flows[(flows.city == city) & (flows.trip_month == month)].merge(
        stations[["station_key", "station_name"]], on="station_key"
    )
    f["net"] = f.arrivals - f.departures
    ends = pd.concat([f.nsmallest(8, "net"), f.nlargest(8, "net").iloc[::-1]]).iloc[::-1]
    st.subheader("Where bikes run out and pile up")
    fig = go.Figure()
    for rows, name, color in ((ends[ends.net < 0], "More rides leave than arrive", "#f47230"),
                              (ends[ends.net >= 0], "More rides arrive than leave", "#257de0")):  # fmt: skip
        fig.add_bar(y=rows.station_name, x=rows.net, name=name, orientation="h", marker_color=color,
                    text=rows.net.map("{:+,}".format), textposition="outside",
                    textfont=dict(color=INK), cliponaxis=False,
                    customdata=rows[["departures", "arrivals"]],
                    hovertemplate="%{y}<br>%{customdata[0]:,} left, %{customdata[1]:,} arrived<extra></extra>")  # fmt: skip
    fig = style(fig, 480)
    fig.update_xaxes(title="Arrivals minus departures in the month", rangemode="normal")
    fig.update_yaxes(tickfont=dict(color=INK), showgrid=False, categoryorder="array",
                     categoryarray=ends.station_name.tolist())  # fmt: skip
    show(fig)
    st.subheader("Find a station by any id it ever had")
    text = st.text_input("Name or id", placeholder="e.g. Navy Pier or TA1308000001")
    s = stations[stations.city == city].sort_values("visits", ascending=False)
    if text:
        hit = s[["station_name", "station_id", "former_id"]].fillna("").agg(" ".join, axis=1)
        s = s[hit.str.contains(text, case=False, regex=False)]
    st.dataframe(
        pd.DataFrame({
            "Station": s.station_name, "Current id": s.station_id,
            "Former id": s.former_id.fillna("–"),
            "First seen": s.first_month.dt.strftime("%b %Y"),
            "Last seen": s.last_month.dt.strftime("%b %Y"),
            "Rides from or to": s.visits.map("{:,}".format),
        }).head(200), hide_index=True, width="stretch", height=320,
    )  # fmt: skip


st.navigation(
    [
        st.Page(
            page_health, title="Pipeline health", icon=":material/monitor_heart:", default=True
        ),
        st.Page(page_findings, title="What it caught", icon=":material/troubleshoot:"),
        st.Page(page_gate, title="Gate test", icon=":material/fact_check:"),
        st.Page(page_ridership, title="Ridership", icon=":material/show_chart:"),
        st.Page(page_stations, title="Stations", icon=":material/location_on:"),
    ]
).run()
st.sidebar.caption(
    "Data: Divvy, Capital Bikeshare and Citi Bike public trip files; NOAA GHCN-Daily weather. "
    "Not affiliated with the operators."
)
