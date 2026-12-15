# Changelog

## Unreleased

- Added an optional `closed_to_public` boolean to `Meeting` for closed or executive sessions. It defaults to `False` and is exported as `extras["cityscrapers/closed_to_public"]` in the Open Civic Data output
- `CityScrapersSpider._get_status` no longer treats `Rescheduled from <date>` in a meeting title or the `text` argument as cancelled, since that phrase marks the new, active meeting. Bare "rescheduled", "postponed" and "cancel" still return `CANCELLED`, as do `Rescheduled from X to Y` and any of these words in the description. Meeting IDs are unchanged
- `DiffPipeline` (and so `AzureDiffPipeline`, `S3DiffPipeline` and `GCSDiffPipeline`) now has a guard against broken scrapes. When a run scrapes zero meetings, zero upcoming meetings, or under `CITY_SCRAPERS_DIFF_GUARD_MIN_RATIO` (0.5) times the previous feed's upcoming meetings (once it had at least `CITY_SCRAPERS_DIFF_GUARD_MIN_PREVIOUS`, 3; meetings already marked cancelled don't count), it re-emits the previous feed unchanged instead of marking its upcoming meetings cancelled, logs a warning, sets `diff_guard/*` stats and marks the status badge failing. Set `CITY_SCRAPERS_DIFF_GUARD_ENABLED = False` to turn it off. The guard is sticky: a tripped run's output is the next run's baseline, so a real mass removal of meetings keeps being held back until enough of them have passed or the guard is turned off for that spider. Healthy runs diff as before
- The diff guard reports each real problem once. It sends `spider_error` with a `DiffGuardTripped` whose message is only `Diff guard tripped for <spider>: <reason>`, so repeat trips group into one error report. Its own log line is a warning, so Sentry's logging integration no longer files a second issue. The counts are in that warning and in the `diff_guard/scraped`, `diff_guard/scraped_upcoming`, `diff_guard/previous`, `diff_guard/previous_upcoming` and `diff_guard/previous_upcoming_cancelled` stats, with the reason in `diff_guard/reason`. It holds the feed without sending `spider_error` when the previous feed has no upcoming meetings at all (`diff_guard/held_without_upcoming`) or when this spider's crawl already logged an error or raised a spider exception (`diff_guard/held_after_error`). Only errors logged for this spider count, so another crawler's errors in the same process (as with `scrapy runall`) don't hold its report. A previous feed whose upcoming meetings are all already cancelled is still reported, with its own reason. A failure of the guard check is always reported, with the original exception as its cause. `diff_guard/reported` is set when `spider_error` is sent
- `StatusExtension` marks a spider failing when the diff guard held its feed (`diff_guard/tripped`), even without a `spider_error`, since the held items count as scraped
- `DiffPipeline` now injects the previous feed only on a quiet `spider_idle` pass (engine idle, nothing scheduled or scraped since the previous idle call), so requests another `spider_idle` receiver schedules are diffed first. This adds about 5 seconds to each crawl
- `DiffPipeline` re-injects previous items with the `Scraper._process_spidermw_output` signature of newer Scrapy releases too. With Scrapy 2.19 it raised `TypeError` on idle and dropped the previous feed
- `LegistarSpider` now sends a browser `User-Agent` (`BROWSER_USER_AGENT`), since Legistar answers 403 to requests that identify as a scraper. It overrides the project's `USER_AGENT`; a spider that sets `USER_AGENT` in its own `custom_settings` keeps it

## [v0.10.0](https://github.com/City-Bureau/city-scrapers-core/releases/tag/v0.10.0)

- Added support for Google Cloud Storage

## [v0.9.0](https://github.com/City-Bureau/city-scrapers-core/releases/tag/v0.9.0)

- Replaced Legistar scraper from [`python-legistar-scraper`](https://github.com/opencivicdata/python-legistar-scraper) with scrapy-based implementation
