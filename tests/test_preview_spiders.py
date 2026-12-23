import importlib.util
import json
from datetime import datetime
from pathlib import Path

SCRIPT = Path(__file__).parent.parent / ".github" / "scripts" / "preview_spiders.py"
spec = importlib.util.spec_from_file_location("preview_spiders", SCRIPT)
preview = importlib.util.module_from_spec(spec)
spec.loader.exec_module(preview)

NOW = datetime(2026, 12, 23, 12, 0)


def meeting(**kwargs):
    item = {
        "id": "test_spider/202701051800/x/city_council",
        "title": "City Council",
        "status": "tentative",
        "classification": "City Council",
        "start": "2027-01-05T18:00:00",
        "location": {"name": "City Hall", "address": "1 Main St"},
        "links": [{"href": "https://example.com/agenda.pdf", "title": "Agenda"}],
        "source": "https://example.com/meetings",
    }
    item.update(kwargs)
    return item


def test_check_items_counts_upcoming_and_flags_nothing():
    items = [meeting(), meeting(id="b", start="2026-12-01T18:00:00")]
    summary = preview.check_items(items, NOW)
    assert summary["total"] == 2
    assert summary["upcoming"] == 1
    assert summary["flags"] == []


def test_check_items_flags_problems():
    items = [
        meeting(location={}),
        meeting(title=""),
        meeting(start=None, id="c"),
    ]
    flags = " ".join(preview.check_items(items, NOW)["flags"])
    assert "no readable start time" in flags
    assert "no title" in flags
    assert "no location" in flags
    assert "duplicate meeting ID" in flags


def test_check_items_flags_empty_and_no_upcoming():
    assert preview.check_items([], NOW)["flags"] == ["No meetings found"]
    past = [meeting(start="2026-01-01T18:00:00")]
    assert preview.check_items(past, NOW)["flags"] == ["No upcoming meetings"]


def test_spider_names_rejects_unsafe_names(tmp_path):
    data = {
        "files": [
            {
                "path": "city_scrapers/spiders/x.py",
                "spiders": [
                    {"name": "good_spider"},
                    {"name": "bad; rm -rf /"},
                    {"name": "good_spider"},
                    {"name": None},
                ],
            }
        ]
    }
    path = tmp_path / "spiders.json"
    path.write_text(json.dumps(data))
    assert preview.spider_names(path) == ["good_spider"]


def test_render_escapes_and_writes_pages(tmp_path):
    crawl = tmp_path / "test_spider.json"
    crawl.write_text(
        json.dumps(
            [
                meeting(
                    title="<script>alert(1)</script>",
                    links=[{"href": "javascript:alert(1)", "title": "Bad"}],
                )
            ]
        )
    )
    out = tmp_path / "preview"
    results = preview.render(out, [crawl], now=NOW)
    assert results[0][0] == "test_spider"
    page = (out / "test_spider.html").read_text()
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;" in page
    assert "javascript:" not in page
    assert 'href="test_spider.html"' in (out / "index.html").read_text()
    assert "| `test_spider` | 1 | 1 | None |" in (out / "summary.md").read_text()


def test_render_skips_bad_file_names(tmp_path):
    bad = tmp_path / "Bad Name.json"
    bad.write_text("[]")
    assert preview.render(tmp_path / "out", [bad], now=NOW) == []


def test_render_flags_crawl_error(tmp_path):
    crawl = tmp_path / "test_spider.json"
    crawl.write_text("[]")
    (tmp_path / "test_spider.error").write_text("1")
    results = preview.render(tmp_path / "out", [crawl], now=NOW)
    assert results[0][1]["flags"][0] == "The spider stopped with an error"
