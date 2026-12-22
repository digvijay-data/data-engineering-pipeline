"""Take the README screenshots of the running dashboard (http://localhost:8501).

Needs `pip install playwright` and a Chromium browser.
"""

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parents[1] / "docs" / "screenshots"
PAGES = [
    ("", "01_pipeline_health", 900),
    ("page_findings", "02_what_it_caught", 1330),
    ("page_gate", "03_gate_test", 900),
    ("page_ridership", "04_ridership", 1060),
    ("page_stations", "05_stations", 1130),
]


def main(base: str = "http://localhost:8501") -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for path, name, height in PAGES:
            page = browser.new_page(
                viewport={"width": 1400, "height": height}, device_scale_factor=2
            )
            page.goto(f"{base}/{path}")
            page.wait_for_selector("h1")
            page.wait_for_selector(".js-plotly-plot .main-svg")
            page.wait_for_timeout(1500)
            page.screenshot(path=OUT / f"{name}.png")
            page.close()
        browser.close()


if __name__ == "__main__":
    main(*sys.argv[1:])
