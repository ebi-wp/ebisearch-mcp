"""Part 4: writing the page.

The page is a fixed template (web/index.html) with the summary placed in it as
data; web/dashboard.js draws the tables and charts from that data in the
browser, with Chart.js (web/vendor/, a fixed version served with the page, so
nothing is loaded from other sites).
"""

import shutil
from pathlib import Path

from benchmarks.dashboard.summary import Dashboard

WEB = Path(__file__).parent / "web"
DATA_MARKER = "__DASHBOARD_DATA__"


def data_json(dashboard: Dashboard) -> str:
    """The summary as JSON that is safe inside the page's <script> element:
    text from result files can never close the element or start HTML."""
    text = dashboard.model_dump_json()
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def write_page(dashboard: Dashboard, out: Path) -> Path:
    """Write index.html and its files into `out` (emptied first); return the page."""
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(WEB, out, ignore=shutil.ignore_patterns("index.html"))
    template = (WEB / "index.html").read_text()
    if template.count(DATA_MARKER) != 1:
        raise ValueError(f"web/index.html must contain {DATA_MARKER} exactly once")
    page = out / "index.html"
    page.write_text(template.replace(DATA_MARKER, data_json(dashboard)))
    return page
