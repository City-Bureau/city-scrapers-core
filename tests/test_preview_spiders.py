import importlib.util
import json
from datetime import datetime, timezone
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
    page = (out / "spiders" / "test_spider.html").read_text()
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;" in page
    assert "javascript:" not in page
    assert 'href="spiders/test_spider.html"' in (out / "index.html").read_text()
    assert "| `test_spider` | 1 | 1 | None |" in (out / "summary.md").read_text()


def test_render_skips_bad_file_names(tmp_path):
    bad = tmp_path / "Bad Name.json"
    bad.write_text("[]")
    assert preview.render(tmp_path / "out", [bad], now=NOW) == []


def test_render_flags_crawl_errors_from_meta(tmp_path):
    crawl = tmp_path / "test_spider.json"
    crawl.write_text(json.dumps([meeting()]))
    meta = {"timezone": None, "errors": ["The crawl logged 2 error(s)"]}
    (tmp_path / "test_spider.meta.json").write_text(json.dumps(meta))
    results = preview.render(tmp_path / "out", [crawl], now=NOW)
    summary = results[0][1]
    assert summary["flags"] == ["The crawl logged 2 error(s)"]
    assert summary["total"] == 1


def test_render_flags_unreadable_output(tmp_path):
    crawl = tmp_path / "test_spider.json"
    crawl.write_text("[{not json")
    results = preview.render(tmp_path / "out", [crawl], now=NOW)
    assert results[0][1]["flags"][0] == "The crawl output could not be read"


def test_crawl_errors_reads_scrapy_stats():
    healthy = "'finish_reason': 'finished',\n 'item_scraped_count': 3,"
    assert preview.crawl_errors(0, healthy) == []
    timed_out = "'finish_reason': 'closespider_timeout',\n 'log_count/ERROR': 1,"
    errors = preview.crawl_errors(0, timed_out)
    assert "The crawl did not finish normally (closespider_timeout)" in errors
    assert "The crawl logged 1 error(s)" in errors
    assert preview.crawl_errors(1, "")[0].startswith("The spider stopped")


def test_local_now_uses_spider_timezone():
    chicago = preview.local_now("America/Chicago")
    utc = preview.local_now("UTC")
    assert chicago.tzinfo is None
    assert 4 <= (utc - chicago).total_seconds() / 3600 <= 7


def test_spider_named_index_does_not_overwrite_index(tmp_path):
    crawl = tmp_path / "index.json"
    crawl.write_text(json.dumps([meeting()]))
    out = tmp_path / "out"
    preview.render(out, [crawl], now=NOW)
    assert "<h1>Scraper preview</h1>" in (out / "index.html").read_text()
    assert "<h1>index</h1>" in (out / "spiders" / "index.html").read_text()


def test_crawl_clears_stale_output(tmp_path, monkeypatch):
    (tmp_path / "test_spider.json").write_text(json.dumps([meeting()]))
    (tmp_path / "test_spider.meta.json").write_text('{"errors": ["old"]}')

    class Result:
        returncode = 1
        stdout = ""
        stderr = ""

    monkeypatch.setattr(preview.subprocess, "run", lambda *a, **k: Result())
    monkeypatch.setattr(preview, "spider_timezone", lambda name: None)
    out_path = preview.crawl("test_spider", tmp_path)
    assert json.loads(out_path.read_text()) == []
    meta = json.loads((tmp_path / "test_spider.meta.json").read_text())
    assert meta["errors"] == ["The spider stopped with an error (exit code 1)"]


def test_class_timezone_uses_base_spider_default():
    from city_scrapers_core.spiders import CityScrapersSpider

    class NoTimezone(CityScrapersSpider):
        name = "no_tz"

    class WithTimezone(CityScrapersSpider):
        name = "with_tz"
        timezone = "America/Los_Angeles"

    assert preview.class_timezone(NoTimezone) == "America/Chicago"
    assert preview.class_timezone(WithTimezone) == "America/Los_Angeles"


def test_render_judges_upcoming_in_spider_timezone(tmp_path):
    # 18:00 UTC on Dec 23 is 12:00 in Chicago, so a 15:00 meeting that day
    # is still upcoming there, though it is past on a UTC clock.
    crawl = tmp_path / "test_spider.json"
    crawl.write_text(json.dumps([meeting(start="2026-12-23T15:00:00")]))
    (tmp_path / "test_spider.meta.json").write_text(
        json.dumps({"timezone": "America/Chicago", "errors": []})
    )
    out = tmp_path / "out"
    now = datetime(2026, 12, 23, 18, 0, tzinfo=timezone.utc)
    results = preview.render(out, [crawl], now=now)
    assert results[0][1]["upcoming"] == 1
    assert results[0][1]["flags"] == []
    page = (out / "spiders" / "test_spider.html").read_text()
    assert '<tr class="past">' not in page
