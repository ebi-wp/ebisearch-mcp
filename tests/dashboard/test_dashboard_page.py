"""Part 4: the page is the template plus the summary, safely embedded."""

import json
import re
from datetime import UTC, datetime
from pathlib import Path

from dashboard_factories import conformance, result_file

from benchmarks.dashboard.page import data_json, write_page
from benchmarks.dashboard.results import check_all
from benchmarks.dashboard.summary import summarise


def dashboard_with_warning(warning: str):
    checked, _ = check_all([result_file("conformance", conformance())])
    return summarise(
        checked,
        [warning],
        questions_json=None,
        sources={"kept": "main @ abc", "saved": "results @ def"},
        built_at=datetime(2026, 11, 24, tzinfo=UTC),
    )


def embedded(page: str) -> str:
    match = re.search(
        r'<script type="application/json" id="dashboard-data">(.*?)</script>',
        page,
        re.S,
    )
    assert match is not None
    return match.group(1)


def test_the_page_holds_the_summary_and_its_files(tmp_path: Path) -> None:
    page = write_page(dashboard_with_warning("none"), tmp_path / "site")

    html = page.read_text()
    data = json.loads(embedded(html))
    assert data["conformance"][0]["result"] == "OK"
    for name in (
        "dashboard.js",
        "dashboard.css",
        "vendor/chart.umd.js",
        "vendor/LICENSE.md",
    ):
        assert (page.parent / name).is_file()
    assert "__DASHBOARD_DATA__" not in html


def test_text_from_result_files_cannot_break_out_of_the_data(tmp_path: Path) -> None:
    attack = "</script><script>alert(1)</script>"
    page = write_page(dashboard_with_warning(attack), tmp_path / "site")

    html = page.read_text()
    assert "<script>alert(1)" not in html
    assert json.loads(embedded(html))["warnings"] == [attack]
    assert "<" not in data_json(dashboard_with_warning(attack))


def test_the_output_folder_is_replaced_not_mixed(tmp_path: Path) -> None:
    out = tmp_path / "site"
    out.mkdir()
    (out / "stale.html").write_text("old")

    write_page(dashboard_with_warning("none"), out)

    assert not (out / "stale.html").exists()
