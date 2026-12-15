"""Engine-level tests for the DiffPipeline guard: each runs a real crawl with canned
responses in a subprocess (see tests/diff_guard_crawl.py)."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from city_scrapers_core.constants import CANCELLED, TENTATIVE

SCRIPT = Path(__file__).parent / "diff_guard_crawl.py"


def crawl(tmp_path, guard, fallback, previous_status=TENTATIVE):
    output = tmp_path / f"{guard}_{fallback}_{previous_status}.json"
    subprocess.run(
        [sys.executable, str(SCRIPT), guard, fallback, str(output), previous_status],
        check=True,
        timeout=60,
    )
    return json.loads(output.read_text())


@pytest.mark.parametrize("guard", ["on", "off"])
@pytest.mark.parametrize("fallback", ["before", "after"])
def test_requests_scheduled_on_idle_are_diffed_before_previous_feed(
    tmp_path, guard, fallback
):
    result = crawl(tmp_path, guard, fallback)
    assert result["finish_reason"] == "finished"
    assert result["errors"] == []
    # Every fresh meeting is published once, with the previous _id, none cancelled
    assert sorted(item["_id"] for item in result["items"]) == sorted(
        item["_id"] for item in result["previous"]
    )
    assert not any(item["status"] == CANCELLED for item in result["items"])
    assert all(
        item["updated_at"] != "2026-01-01T00:00:00-08:00" for item in result["items"]
    )


def test_zero_scrape_crawl_trips_and_finishes(tmp_path):
    result = crawl(tmp_path, "on", "none")
    assert result["finish_reason"] == "finished"
    assert result["errors"] == [
        "Diff guard tripped for diff_guard_test: scraped zero meetings"
    ]
    # The guard itself logs no error, so error reporting gets only the spider_error
    assert "log_count/ERROR" not in result["stats"]
    assert result["stats"]["diff_guard/reported"] == 1
    assert result["items"] == result["previous"]
    # Waiting for a quiet idle pass costs about one extra 5 second idle cycle
    assert result["elapsed"] < 20


def test_blocked_crawl_with_cancelled_previous_feed_reports_once(tmp_path):
    """daltx_city_council and losca_Board_of_ed: the site answers 403 and the previous
    feed's upcoming meetings were already published as cancelled before the guard.
    HttpErrorMiddleware logs the 403 at INFO, so nothing else reported it and the
    guard must."""
    result = crawl(tmp_path, "on", "403", CANCELLED)
    assert result["finish_reason"] == "finished"
    assert result["stats"]["httperror/response_ignored_count"] == 1
    assert "log_count/ERROR" not in result["stats"]
    assert result["errors"] == [
        "Diff guard tripped for diff_guard_test: scraped zero meetings; upcoming "
        "meetings in the previous feed are already marked cancelled"
    ]
    assert result["stats"]["diff_guard/previous_upcoming"] == 0
    assert result["stats"]["diff_guard/previous_upcoming_cancelled"] == 3
    assert result["items"] == result["previous"]


def test_crawl_whose_spider_raised_is_held_without_a_second_report(tmp_path):
    result = crawl(tmp_path, "on", "raise")
    assert result["finish_reason"] == "finished"
    # Only the spider's own exception, which Scrapy also logged as an error
    assert result["errors"] == ["source changed"]
    assert result["stats"]["log_count/ERROR"] == 1
    assert result["stats"]["diff_guard/held_after_error"] == 1
    assert "diff_guard/reported" not in result["stats"]
    assert result["items"] == result["previous"]


def test_zero_scrape_crawl_with_guard_off_cancels_upcoming(tmp_path):
    result = crawl(tmp_path, "off", "none")
    assert result["finish_reason"] == "finished"
    assert result["errors"] == []
    # The 3 upcoming meetings come back cancelled, the past one is dropped
    assert [item["status"] for item in result["items"]] == [CANCELLED] * 3
