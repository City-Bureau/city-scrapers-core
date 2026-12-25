"""
Run changed spiders and render their output as a static HTML preview.

Meant for the reusable "Preview spiders" workflow, which runs on
`pull_request` with read-only permissions and no secrets. It gives QA a
readable page of the meetings each changed spider finds, with simple checks,
before the pull request is merged and the scraper reaches staging.

Usage:
    # Run the spiders listed in a spiders_to_json.py artifact, then render:
    python preview_spiders.py run <spiders.json> <output_dir>

    # Render existing crawl output (one JSON array file per spider):
    python preview_spiders.py render <output_dir> <spider.json> [...]

`run` must be called from the consumer repo's root, inside its environment
(e.g. `pipenv run`), so `scrapy crawl` finds its spiders. Spider names come
from the pull request, so each is checked against a strict pattern and passed
to `scrapy` as a list argument, never through a shell.

Output:
    <output_dir>/index.html          one row per spider, linking to its page
    <output_dir>/spiders/<spider>.html  the meetings and checks for one spider
    <output_dir>/<spider>.json       the raw crawl output (`run` only)
    <output_dir>/<spider>.meta.json  the spider's timezone and crawl errors
    <output_dir>/summary.md          a Markdown table for the job summary
"""

import html
import json
import os
import re
import subprocess
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

SPIDER_NAME_RE = re.compile(r"^[a-z0-9_]{1,100}$")
DEFAULT_SPIDER_TIMEZONE = "America/Chicago"
DEFAULT_TIMEOUT = int(os.environ.get("PREVIEW_CRAWL_TIMEOUT", "600"))


def spider_names(spiders_json: Path) -> list[str]:
    """Return valid, unique spider names from a spiders_to_json.py artifact."""
    data = json.loads(spiders_json.read_text(encoding="utf-8"))
    names = []
    for file_entry in data.get("files", []):
        for spider in file_entry.get("spiders", []):
            name = spider.get("name")
            if not isinstance(name, str) or not SPIDER_NAME_RE.match(name):
                print(f"[WARN] skipping invalid spider name: {name!r}")
                continue
            if name not in names:
                names.append(name)
    return names


def spider_timezone(name: str):
    """Return the spider's `timezone` attribute, or None if it can't be loaded."""
    try:
        from scrapy.spiderloader import SpiderLoader
        from scrapy.utils.project import get_project_settings

        spider_cls = SpiderLoader.from_settings(get_project_settings()).load(name)
    except Exception as e:  # noqa: B902
        print(f"[WARN] could not load {name} to read its timezone: {e}")
        return None
    return class_timezone(spider_cls)


def class_timezone(spider_cls):
    """The timezone a spider runs in.

    CityScrapersSpider sets America/Chicago on the instance when the class
    has no `timezone`, so a class without one gets the same default here.
    """
    tz = getattr(spider_cls, "timezone", None)
    if isinstance(tz, str) and tz:
        return tz
    try:
        from city_scrapers_core.spiders import CityScrapersSpider

        if issubclass(spider_cls, CityScrapersSpider):
            return DEFAULT_SPIDER_TIMEZONE
    except ImportError:
        pass
    return None


def crawl_errors(returncode: int, log: str) -> list[str]:
    """Read a crawl's exit code and Scrapy stats log for signs of a bad crawl.

    Scrapy can exit 0 after a callback error or a timeout, so the stats are
    checked too.
    """
    errors = []
    if returncode != 0:
        errors.append(f"The spider stopped with an error (exit code {returncode})")
    reasons = re.findall(r"'finish_reason': '([^']*)'", log)
    if reasons and reasons[-1] != "finished":
        errors.append(f"The crawl did not finish normally ({reasons[-1]})")
    error_counts = re.findall(r"'log_count/ERROR': (\d+)", log)
    if error_counts and int(error_counts[-1]) > 0:
        errors.append(f"The crawl logged {error_counts[-1]} error(s)")
    return errors


def meta_path(output_dir: Path, name: str) -> Path:
    return output_dir / f"{name}.meta.json"


def crawl(name: str, output_dir: Path, timeout: int = DEFAULT_TIMEOUT) -> Path:
    """Run one spider with `scrapy crawl`, writing a JSON array of meetings.

    Also writes `<name>.meta.json` with the spider's timezone and any crawl
    errors, for `render`.
    """
    out_path = output_dir / f"{name}.json"
    # Clear what an earlier run left, so stale output is never shown as current.
    for old in (out_path, meta_path(output_dir, name)):
        old.unlink(missing_ok=True)
    cmd = [
        sys.executable,
        "-m",
        "scrapy",
        "crawl",
        name,
        "-O",
        str(out_path),
        "-s",
        f"CLOSESPIDER_TIMEOUT={timeout}",
        "-s",
        "LOG_LEVEL=INFO",
    ]
    print(f"[INFO] crawling {name}")
    result = subprocess.run(cmd, check=False, capture_output=True, text=True)
    sys.stdout.write(result.stdout)
    sys.stdout.write(result.stderr)
    errors = crawl_errors(result.returncode, result.stdout + result.stderr)
    for error in errors:
        print(f"[WARN] {name}: {error}")
    if not out_path.exists():
        out_path.write_text("[]", encoding="utf-8")
    meta = {"timezone": spider_timezone(name), "errors": errors}
    meta_path(output_dir, name).write_text(json.dumps(meta), encoding="utf-8")
    return out_path


def load_meta(path: Path) -> dict:
    meta_file = path.with_suffix(".meta.json")
    if not meta_file.exists():
        return {}
    try:
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    return meta if isinstance(meta, dict) else {}


def load_items(path: Path):
    """Return (meetings, readable). Unreadable output renders as no meetings."""
    try:
        data = json.loads(path.read_text(encoding="utf-8") or "[]")
    except json.JSONDecodeError as e:
        print(f"[WARN] {path} is not valid JSON: {e}")
        return [], False
    if not isinstance(data, list):
        return [], False
    return [item for item in data if isinstance(item, dict)], True


def local_now(timezone, now: datetime = None) -> datetime:
    """The current time as a naive datetime in the spider's timezone.

    Meeting start times are naive local times, so they are compared with the
    local time where the meetings happen, not the runner's clock.
    A naive `now` is taken as already local, as in tests. An aware `now` is
    converted to the spider's timezone.
    """
    if now is not None and now.tzinfo is None:
        return now
    if timezone:
        try:
            from zoneinfo import ZoneInfo

            zone = ZoneInfo(timezone)
            current = now.astimezone(zone) if now else datetime.now(zone)
            return current.replace(tzinfo=None)
        except Exception:  # noqa: B902
            print(f"[WARN] unknown timezone {timezone!r}, using the runner's clock")
    current = now.astimezone() if now else datetime.now()
    return current.replace(tzinfo=None)


def parse_dt(value):
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed.replace(tzinfo=None)


def check_items(items: list[dict], now: datetime) -> dict:
    """Summarize a spider's meetings and flag common problems."""
    starts = [parse_dt(item.get("start")) for item in items]
    upcoming = [s for s in starts if s and s >= now]
    ids = Counter(item.get("id") for item in items if item.get("id"))
    title_starts = Counter(
        (item.get("title"), item.get("start")) for item in items if item.get("start")
    )
    statuses = Counter(item.get("status") or "unknown" for item in items)

    flags = []
    if not items:
        flags.append("No meetings found")
    elif not upcoming:
        flags.append("No upcoming meetings")
    missing_start = sum(1 for s in starts if s is None)
    if missing_start:
        flags.append(f"{missing_start} meeting(s) with no readable start time")
    missing_title = sum(1 for item in items if not item.get("title"))
    if missing_title:
        flags.append(f"{missing_title} meeting(s) with no title")
    missing_location = sum(
        1
        for item in items
        if not ((item.get("location") or {}).get("address") or "").strip()
        and not ((item.get("location") or {}).get("name") or "").strip()
    )
    if missing_location:
        flags.append(f"{missing_location} meeting(s) with no location")
    dup_ids = sum(count - 1 for count in ids.values() if count > 1)
    if dup_ids:
        flags.append(f"{dup_ids} duplicate meeting ID(s)")
    dup_title_starts = sum(count - 1 for count in title_starts.values() if count > 1)
    if dup_title_starts:
        flags.append(f"{dup_title_starts} meeting(s) share a title and start time")

    return {
        "total": len(items),
        "upcoming": len(upcoming),
        "statuses": dict(statuses),
        "flags": flags,
    }


STYLE = """
:root{color-scheme:light dark;--bg:light-dark(#fff,#1a1a19);
--ink:light-dark(#141414,#f2f2ee);--mut:light-dark(#555,#b5b5ae);
--ln:light-dark(#d8d8d4,#3a3a37);--flag:light-dark(#fff3a8,#4a4200)}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 system-ui,sans-serif}
main{max-width:1240px;margin:0 auto;padding:24px 16px 48px}
h1{font-size:32px;line-height:1.1;margin:0 0 8px}
.mut{color:var(--mut)}
.stats{display:flex;flex-wrap:wrap;gap:24px;margin:16px 0}
.stats b{display:block;font-size:28px}
.flags{background:var(--flag);padding:12px 16px;margin:16px 0}
.flags ul{margin:4px 0 0;padding-left:20px}
.scroll{overflow-x:auto}
table{width:100%;border-collapse:collapse;font-size:15px}
th,td{text-align:left;padding:8px 6px;border-bottom:1px solid var(--ln);
vertical-align:top}
th{font-weight:600;color:var(--mut)}
tr.past td{color:var(--mut)}
a{color:inherit}
"""


def esc(value) -> str:
    return html.escape("" if value is None else str(value))


def safe_href(value) -> str:
    if isinstance(value, str) and value.startswith(("https://", "http://")):
        return esc(value)
    return ""


def page(title: str, body: str) -> str:
    return (
        '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{esc(title)}</title><style>{STYLE}</style></head>"
        f"<body><main>{body}</main></body></html>\n"
    )


def render_flags(flags: list[str]) -> str:
    if not flags:
        return '<p class="mut">No checks flagged.</p>'
    items = "".join(f"<li>{esc(f)}</li>" for f in flags)
    return f'<div class="flags"><b>Checks to look at</b><ul>{items}</ul></div>'


def render_spider(name: str, items: list[dict], summary: dict, now: datetime) -> str:
    rows = []
    ordered = sorted(items, key=lambda i: str(i.get("start") or ""))
    for item in ordered:
        start = parse_dt(item.get("start"))
        location = item.get("location") or {}
        links = "<br>".join(
            f'<a href="{safe_href(link.get("href"))}">'
            f'{esc(link.get("title") or "Link")}</a>'
            for link in (item.get("links") or [])
            if isinstance(link, dict) and safe_href(link.get("href"))
        )
        source = safe_href(item.get("source"))
        source_cell = f'<a href="{source}">Source</a>' if source else ""
        rows.append(
            f'<tr class="{"past" if start and start < now else ""}">'
            f"<td>{esc(item.get('start'))}</td>"
            f"<td>{esc(item.get('title'))}</td>"
            f"<td>{esc(item.get('status'))}</td>"
            f"<td>{esc(item.get('classification'))}</td>"
            f"<td>{esc(location.get('name'))}<br>"
            '<span class="mut">' + esc(location.get("address")) + "</span></td>"
            f"<td>{links}</td>"
            f"<td>{source_cell}</td>"
            "</tr>"
        )
    statuses = ", ".join(
        f"{esc(k)}: {v}" for k, v in sorted(summary["statuses"].items())
    )
    body = (
        f'<p><a href="../index.html">All spiders</a></p>'
        f"<h1>{esc(name)}</h1>"
        f'<p class="mut">Preview built {esc(now.strftime("%Y-%m-%d %H:%M"))} from '
        "this pull request's code. Nothing here has reached staging.</p>"
        '<div class="stats">'
        f"<div><b>{summary['total']}</b>meetings found</div>"
        f"<div><b>{summary['upcoming']}</b>upcoming</div>"
        f"<div><b>{len(summary['flags'])}</b>checks flagged</div>"
        "</div>"
        f"{render_flags(summary['flags'])}"
        f'<p class="mut">Statuses: {statuses or "none"}</p>'
        '<div class="scroll"><table><thead><tr><th>Start</th><th>Title</th>'
        "<th>Status</th><th>Classification</th><th>Location</th><th>Links</th>"
        f"<th>Source</th></tr></thead><tbody>{''.join(rows)}</tbody></table></div>"
    )
    return page(f"Preview: {name}", body)


def render(output_dir: Path, json_paths: list[Path], now: datetime = None) -> list:
    """Write one HTML page per spider, an index page and a Markdown summary."""
    output_dir.mkdir(parents=True, exist_ok=True)
    # Spider pages live in their own folder so no spider name can overwrite
    # the index page.
    pages_dir = output_dir / "spiders"
    pages_dir.mkdir(exist_ok=True)
    results = []
    for path in json_paths:
        name = path.stem
        if not SPIDER_NAME_RE.match(name):
            print(f"[WARN] skipping file with invalid spider name: {path}")
            continue
        meta = load_meta(path)
        spider_now = local_now(meta.get("timezone"), now)
        items, readable = load_items(path)
        summary = check_items(items, spider_now)
        errors = [e for e in meta.get("errors", []) if isinstance(e, str)]
        if not readable:
            errors.append("The crawl output could not be read")
        summary["flags"] = errors + summary["flags"]
        (pages_dir / f"{name}.html").write_text(
            render_spider(name, items, summary, spider_now), encoding="utf-8"
        )
        results.append((name, summary))

    rows = "".join(
        f'<tr><td><a href="spiders/{esc(name)}.html">{esc(name)}</a></td>'
        f"<td>{s['total']}</td><td>{s['upcoming']}</td>"
        f"<td>{esc('; '.join(s['flags'])) or 'None'}</td></tr>"
        for name, s in results
    )
    index = (
        "<h1>Scraper preview</h1>"
        '<p class="mut">Meetings found by the spiders this pull request changes, '
        "before anything reaches staging.</p>"
        '<div class="scroll"><table><thead><tr><th>Spider</th><th>Meetings</th>'
        f"<th>Upcoming</th><th>Checks</th></tr></thead><tbody>{rows}</tbody>"
        "</table></div>"
    )
    (output_dir / "index.html").write_text(
        page("Scraper preview", index), encoding="utf-8"
    )

    md = ["| Spider | Meetings | Upcoming | Checks |", "| --- | --- | --- | --- |"]
    for name, s in results:
        checks = "; ".join(s["flags"]) or "None"
        md.append(f"| `{name}` | {s['total']} | {s['upcoming']} | {checks} |")
    (output_dir / "summary.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    return results


def main(argv: list[str]) -> int:
    if len(argv) >= 3 and argv[0] == "run":
        spiders_json, output_dir = Path(argv[1]), Path(argv[2])
        output_dir.mkdir(parents=True, exist_ok=True)
        names = spider_names(spiders_json)
        paths = [crawl(name, output_dir) for name in names]
        render(output_dir, paths)
        return 0
    if len(argv) >= 3 and argv[0] == "render":
        render(Path(argv[1]), [Path(p) for p in argv[2:]])
        return 0
    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
