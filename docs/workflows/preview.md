# Previewing spider output on pull requests

## Why

Today the first time anyone sees what a new or changed scraper finds is on staging, after the pull request is merged. The preview moves that check earlier: each pull request builds a page of the meetings its spiders find, so QA can review the content while the code is still in review.

## What it does today

1. A pull request changes one or more files in `city_scrapers/spiders/`.
2. The workflow finds the spiders in those files with the same parser the Airtable sync uses (`.github/scripts/spiders_to_json.py`).
3. It runs each spider with `scrapy crawl` against the live agency site, using the repo's base (development) settings, so nothing is written to staging or production feeds.
4. `.github/scripts/preview_spiders.py` renders the output:
   - `index.html`: one row per spider with meetings found, upcoming meetings and checks.
   - `spiders/<spider>.html`: every meeting with start, title, status, classification, location, links and source.
   - `summary.md`: the same table, added to the run's summary page on GitHub.
5. The pages are uploaded as the `spider-preview` artifact for 14 days.

A crawl is flagged when Scrapy exits with an error, logs any errors, or stops for a reason other than finishing (such as the timeout), since Scrapy can exit cleanly in those cases. Meetings found before the problem are still shown. "Upcoming" is judged by the current time in the spider's own `timezone`, since meeting start times are local.

The workflow runs with read-only permissions and no secrets, like the existing parse workflow. Spider names from the pull request are checked against `^[a-z0-9_]+$` and passed to `scrapy` as list arguments, never through a shell. Every value from crawl output is HTML-escaped, and only `http` and `https` links are rendered.

## Turning it on in a city repo

Add `.github/workflows/preview.yml`:

```yaml
name: Preview spiders

on:
  pull_request:
    paths:
      - "city_scrapers/spiders/**.py"

jobs:
  preview:
    uses: City-Bureau/city-scrapers-core/.github/workflows/preview-spiders.yml@main
```

Optional inputs: `python-version` (default `3.12`), `crawl-timeout` in seconds per spider (default `600`) and `core-ref`.

## Running it locally

From a city repo, inside its environment:

```bash
CHANGED_FILES="city_scrapers/spiders/colgo_dalles_city.py" \
  python ../city-scrapers-core/.github/scripts/spiders_to_json.py preview/spiders.json
python ../city-scrapers-core/.github/scripts/preview_spiders.py run preview/spiders.json preview/site
open preview/site/index.html
```

To render crawl output you already have: `python preview_spiders.py render preview/site my_spider.json`.

## Not built yet

These need a decision first, because they publish pages or write to Airtable:

- **A link anyone on QA can open without GitHub.** A GitHub artifact needs a GitHub login. Options are GitHub Pages per repo or the storage the scrapers already write feeds to. The page would live at a stable path per pull request.
- **The link on the scraper's Airtable row.** A second workflow, triggered by `workflow_run` like the Airtable sync, would set a Preview link field on the Engineering Backlog row and leave a pull request comment. It needs a Preview link field and a Preview review field (Waiting, Approved, Changes needed) in Airtable.
