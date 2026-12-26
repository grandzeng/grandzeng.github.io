#!/usr/bin/env python3
"""Save the public eXTReMe Tracking totals to data/visitors.json.

The tracker does not allow cross-origin requests, so the homepage cannot read it
directly. A GitHub Action runs this script and the homepage loads the JSON.
Only aggregate counts are saved, never individual visitors.

Coordinates in country_centroids.json: github.com/mledoze/countries (ODbL),
with some positions adjusted for the homepage map.
"""
import html
import json
import re
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

LOGIN = "zengcq"
TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "visitors.json"
CENTROIDS = json.loads((ROOT / "scripts" / "country_centroids.json").read_text("utf-8"))


def fetch(report):
    url = f"https://extremetracking.com/open;{report}?login={LOGIN}"
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.read().decode("utf-8", "replace")
        except OSError:
            if attempt == 2:
                raise
            time.sleep(5)


def to_text(markup):
    text = html.unescape(re.sub(r"<[^>]*>", "|", markup)).replace("\xa0", " ")
    return re.sub(r"[|\s]*\|[|\s]*", "|", text)


def number(pattern, text):
    match = re.search(pattern, text)
    if not match:
        raise SystemExit(f"Report layout changed: no match for {pattern!r}")
    return int(match.group(1).replace(",", ""))


def parse_summary(markup):
    text = to_text(markup)
    return (
        number(r"Visits incl\. Reloads\|([\d,]+)", text),
        number(r"Unique Visitors\|([\d,]+) - ", text),
    )


def parse_regions(markup):
    """Return (regions that can be mapped, number of known regions, sum of all rows)."""
    regions, known, total = [], 0, 0
    for row in re.split(r"<TR>", markup, flags=re.I):
        flag = re.search(r"/flags/(\w+)\.gif", row)
        cells = [c for c in to_text(row).split("|") if c]
        if not flag:
            continue
        numbers = [c for c in cells if re.fullmatch(r"[\d,]+", c)]
        if not numbers:
            raise SystemExit(f"Report layout changed: no count in row {cells!r}")
        count = int(numbers[0].replace(",", ""))
        total += count
        code = flag.group(1).lower()
        if code == "unknown":
            continue
        known += 1
        if code in CENTROIDS:
            name, lat, lon = CENTROIDS[code]
            regions.append({"name": name, "count": count, "lat": lat, "lon": lon})
    regions.sort(key=lambda r: (-r["count"], r["name"]))
    return regions, known, total


def update_history(history, now, visits):
    """Append [time, running total]; drop entries not needed for a 24-hour count.

    The newest entry older than 48h is kept, so there is always a starting total.
    """
    cutoff = (now - timedelta(hours=48)).strftime(TIME_FORMAT)
    older = [entry for entry in history if entry[0] <= cutoff]
    recent = [entry for entry in history if entry[0] > cutoff]
    history = older[-1:] + recent
    if not history or history[-1][1] != visits:
        history.append([now.strftime(TIME_FORMAT), visits])
    return history


def main():
    visits, unique = parse_summary(fetch("sum"))
    regions, known, total = parse_regions(fetch("geo"))
    # A partial or reworded report must fail here rather than reach the homepage.
    # The two reports are fetched moments apart, so allow a small difference.
    if not regions or visits < unique or abs(total - unique) > max(5, unique * 0.02):
        raise SystemExit(f"Implausible data: {visits=} {unique=} country total={total}")

    data = {"visits": visits, "unique": unique, "regionCount": known, "regions": regions}
    history = []
    if OUT.exists():
        old = json.loads(OUT.read_text("utf-8"))
        old.pop("updated", None)
        history = old.pop("history", [])
        if old == data and history:
            print("No change")
            return
    now = datetime.now(timezone.utc)
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps({"updated": now.strftime(TIME_FORMAT), **data, "history": update_history(history, now, visits)}, ensure_ascii=False, indent=1) + "\n", "utf-8")
    print(f"Saved {visits} visits, {unique} unique, {known} regions")


if __name__ == "__main__":
    main()
