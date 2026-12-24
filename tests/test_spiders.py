import json
from datetime import datetime, timedelta
from urllib.parse import parse_qs

import pytest
from freezegun import freeze_time
from scrapy.http import HtmlResponse
from scrapy.utils.test import get_crawler

from city_scrapers_core.constants import CANCELLED, PASSED, TENTATIVE
from city_scrapers_core.spiders import CityScrapersSpider, LegistarSpider
from city_scrapers_core.spiders.legistar import BROWSER_USER_AGENT


@pytest.fixture
def spider():
    return CityScrapersSpider(name="city_scrapers")


def test_spider_clean_title(spider):
    assert spider._clean_title(" | Test 12 : Canceledd - ") == "Test 12"


def test_spider_get_id(spider):
    item = {"start": datetime(2000, 1, 1, 0, 0, 0), "title": "Test 1 : Canceled"}
    assert spider._get_id(item) == "city_scrapers/200001010000/x/test_1"
    assert (
        spider._get_id(item, identifier="test")
        == "city_scrapers/200001010000/test/test_1"
    )


def test_spider_get_status(spider):
    now = datetime.now()
    yesterday = now - timedelta(days=1)
    tomorrow = now + timedelta(days=1)
    assert spider._get_status({"start": yesterday}) == PASSED
    assert spider._get_status({"start": tomorrow}) == TENTATIVE
    assert (
        spider._get_status({"start": tomorrow, "description": "Canceled"}) == CANCELLED
    )
    assert spider._get_status({"start": yesterday}, text="rescheduled") == CANCELLED


@pytest.mark.parametrize(
    "title,expected_future,expected_past",
    [
        ("Board Meeting – Rescheduled from September 10, 2026", TENTATIVE, PASSED),
        ("RESCHEDULED FROM 9/10: Board Meeting", TENTATIVE, PASSED),
        ("Board Meeting - Cancelled", CANCELLED, CANCELLED),
        ("Board Meeting Rescheduled", CANCELLED, CANCELLED),
        ("Board Meeting - Postponed", CANCELLED, CANCELLED),
        ("Board Meeting - Rescheduled from Sept 10 - CANCELLED", CANCELLED, CANCELLED),
        ("Board Meeting - Rescheduled from Oct 1 to Oct 15", CANCELLED, CANCELLED),
    ],
)
def test_spider_get_status_rescheduled_from(
    spider, title, expected_future, expected_past
):
    now = datetime.now()
    tomorrow = now + timedelta(days=1)
    yesterday = now - timedelta(days=1)
    assert spider._get_status({"start": tomorrow, "title": title}) == expected_future
    assert spider._get_status({"start": yesterday, "title": title}) == expected_past


def test_spider_get_status_rescheduled_from_other_cancel_signal(spider):
    tomorrow = datetime.now() + timedelta(days=1)
    item = {"start": tomorrow, "title": "Board Meeting - Rescheduled from Sept 10"}
    assert spider._get_status({**item, "description": "Canceled"}) == CANCELLED
    assert spider._get_status(item, text="Meeting postponed") == CANCELLED


def test_spider_get_status_rescheduled_from_text_and_description(spider):
    tomorrow = datetime.now() + timedelta(days=1)
    item = {"start": tomorrow, "title": "Board Meeting"}
    assert (
        spider._get_status(item, text="Board Meeting - Rescheduled from 9/10")
        == TENTATIVE
    )
    assert spider._get_status(item, text="Rescheduled from 9/10\nto 10/21") == CANCELLED
    assert (
        spider._get_status({**item, "description": "Rescheduled from 9/10"})
        == CANCELLED
    )


def test_spider_get_id_rescheduled_from_unchanged(spider):
    # A changed ID would duplicate meetings downstream.
    item = {
        "start": datetime(2026, 10, 21, 17, 0),
        "title": "Board Meeting - Rescheduled from September 10, 2026",
    }
    assert (
        spider._get_id(item)
        == "city_scrapers/202610211700/x/board_meetingfrom_september_10_2026"
    )


def test_legistar_spider_links():
    class PatchedLegistarSpider(LegistarSpider):
        link_types = ["Fixture"]

    TEST_ITEM = {
        "Agenda": {"url": "https://example.com"},
        "Fixture": {"url": "https://example.org"},
    }
    spider = LegistarSpider(name="city_scrapers")
    patched_spider = PatchedLegistarSpider(name="city_scrapers")
    assert spider.legistar_links(TEST_ITEM) == [
        {"href": "https://example.com", "title": "Agenda"}
    ]
    assert patched_spider.legistar_links(TEST_ITEM) == [
        {"href": "https://example.com", "title": "Agenda"},
        {"href": "https://example.org", "title": "Fixture"},
    ]


def test_legistar_spider_browser_user_agent():
    class RobotsLegistarSpider(LegistarSpider):
        name = "robots"
        custom_settings = {"ROBOTSTXT_OBEY": False}

    class OwnAgentLegistarSpider(LegistarSpider):
        name = "own_agent"
        custom_settings = {"USER_AGENT": "Own Agent"}

    class PlainSpider(CityScrapersSpider):
        name = "plain"

    def agent(spidercls):
        crawler = get_crawler(spidercls, {"USER_AGENT": "City Scrapers"})
        return crawler.settings["USER_AGENT"]

    assert agent(RobotsLegistarSpider) == BROWSER_USER_AGENT
    assert get_crawler(RobotsLegistarSpider).settings["ROBOTSTXT_OBEY"] is False
    assert agent(OwnAgentLegistarSpider) == "Own Agent"
    assert agent(PlainSpider) == "City Scrapers"


@freeze_time("2026-12-16")
def test_legistar_parse_requests_each_year_and_next_year():
    url = "https://cityscrapers.legistar.com/Calendar.aspx"
    response = HtmlResponse(
        url=url,
        body=b'<input name="__VIEWSTATE" value="state">',
        encoding="utf-8",
    )
    spider = LegistarSpider(name="city_scrapers", start_urls=[url])

    values = [
        json.loads(
            parse_qs(request.body.decode())[
                "ctl00_ContentPlaceHolder1_lstYears_ClientState"
            ][0]
        )["value"]
        for request in spider.parse(response)
    ]

    assert values == ["2025", "2026", "Next Year"]


SORT_BUTTONS = '<input type="button" value=" "><input type="button" value=" ">'


@pytest.mark.parametrize(
    "calendar_header",
    [
        "ics",
        '<img alt="">',
        '<img alt="ics">',
        '<img alt="Export to Calendar">',
        f'<img alt="ics">{SORT_BUTTONS}',
        f'<img alt="Export to Calendar">{SORT_BUTTONS}',
    ],
)
def test_legistar_events_any_calendar_header(calendar_header):
    class EventSpider(LegistarSpider):
        def parse_legistar(self, events):
            yield from events

    url = "https://cityscrapers.legistar.com/Calendar.aspx"
    response = HtmlResponse(
        url=url,
        body=f"""
        <input name="__VIEWSTATE" value="state">
        <table class="rgMasterTable">
          <tr>
            <th class="rgHeader">Name</th>
            <th class="rgHeader">Meeting Date</th>
            <th class="rgHeader">{calendar_header}</th>
          </tr>
          <tr class="rgRow">
            <td><a href="DepartmentDetail.aspx?ID=1">City Council</a></td>
            <td>10/7/2026</td>
            <td><a href="View.ashx?M=IC&amp;ID=11"><img></a></td>
          </tr>
          <tr class="rgAltRow">
            <td>Zoning Board</td>
            <td>10/8/2026</td>
            <td><a href="View.ashx?M=IC&amp;ID=12"><img></a></td>
          </tr>
        </table>
        """,
        encoding="utf-8",
    )
    spider = EventSpider(name="city_scrapers", start_urls=[url])
    first, second, *_ = spider.parse(response)
    base = "https://cityscrapers.legistar.com"

    assert list(first.callback(response)) == [
        {
            "Name": {
                "label": "City Council",
                "url": f"{base}/DepartmentDetail.aspx?ID=1",
            },
            "Meeting Date": "10/7/2026",
            "iCalendar": {"url": f"{base}/View.ashx?M=IC&ID=11"},
        },
        {
            "Name": "Zoning Board",
            "Meeting Date": "10/8/2026",
            "iCalendar": {"url": f"{base}/View.ashx?M=IC&ID=12"},
        },
    ]
    # Meetings already returned for one request aren't repeated for the next
    assert list(second.callback(response)) == []


def test_legistar_start():
    spider = LegistarSpider(name="city_scrapers")
    assert spider.legistar_start(
        {"Meeting Date": "1/1/2019", "Meeting Time": "12:00 PM"}
    ) == datetime(2019, 1, 1, 12)
    assert spider.legistar_start(
        {"Meeting Date": "1/1/2019", "Meeting Time": "Cancelled"}
    ) == datetime(2019, 1, 1)


def test_legistar_source():
    DEFAULT = "https://cityscrapers.legistar.com/Calendar.aspx"
    EXAMPLE = "https://example.com"
    spider = LegistarSpider(name="city_scrapers", start_urls=[DEFAULT])
    assert spider.legistar_source({"Name": {"url": EXAMPLE}}) == EXAMPLE
    assert (
        spider.legistar_source({"Meeting Details": {"url": EXAMPLE}, "Name": ""})
        == EXAMPLE
    )
    assert spider.legistar_source({"Meeting Details": ""}) == DEFAULT
