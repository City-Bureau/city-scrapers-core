# City Scrapers Core

[![Build status](https://github.com/City-Bureau/city-scrapers-core/workflows/CI/badge.svg)](https://github.com/City-Bureau/city-scrapers-core/actions)
[![Documentation Status](https://readthedocs.org/projects/city-scrapers-core/badge/?version=latest)](https://city-scrapers-core.readthedocs.io/en/latest/?badge=latest)
[![pypi](https://img.shields.io/pypi/v/city-scrapers-core)](https://pypi.org/project/city-scrapers-core/)

Core functionality for creating public meetings web scrapers for the [City Scrapers](https://city-scrapers.org/) project.

See the [documentation](https://city-scrapers-core.readthedocs.io/) for more details.

## Installation

```bash
# To install base package
pip install city-scrapers-core
# To install with AWS, Azure, or GCS dependencies
pip install 'city-scrapers-core[aws]'
pip install 'city-scrapers-core[azure]'
pip install 'city-scrapers-core[gcs]'
```

## Previewing spider output on pull requests

The reusable [Preview spiders](.github/workflows/preview-spiders.yml) workflow runs the spiders a pull request changes and renders the meetings they find as a static HTML page, with simple checks (no meetings, no upcoming meetings, missing titles, start times or locations, duplicates, a spider that stops with an error). QA can review that page before the scraper reaches staging. See [docs/workflows/preview.md](docs/workflows/preview.md).
