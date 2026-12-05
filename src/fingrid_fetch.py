"""Pull real time-series data from the Fingrid open-data API into data/raw/.

Fingrid limits one request every two seconds and 10 000 requests per day per
key, so this script throttles itself and can resume. A 2-year pull of nine
3-minute series is roughly 315 pages at pageSize=10000, about 11 minutes.

    export FINGRID_API_KEY=...        # Windows: setx FINGRID_API_KEY ...
    python src/fingrid_fetch.py --list
    python src/fingrid_fetch.py --start 2024-01-01 --end 2026-01-01

No API key? Skip this script entirely and use src/generate_dataset.py
--synthetic, which produces a dataset with the same schema and shape.
"""
from __future__ import annotations

import argparse
import csv
import os
import sys
import time
from datetime import datetime, timezone

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import DATA_RAW, ensure_dirs, load_config, step  # noqa: E402

UTC_FMT = "%Y-%m-%dT%H:%M:%SZ"


class Throttle:
    def __init__(self, min_gap: float):
        self.min_gap = min_gap
        self._last = 0.0

    def wait(self) -> None:
        gap = time.monotonic() - self._last
        if gap < self.min_gap:
            time.sleep(self.min_gap - gap)
        self._last = time.monotonic()


def _session(api_key: str) -> requests.Session:
    s = requests.Session()
    s.headers.update({"x-api-key": api_key, "Accept": "application/json"})
    return s


def _get(session, url, params, throttle, attempts=5):
    for attempt in range(1, attempts + 1):
        throttle.wait()
        resp = session.get(url, params=params, timeout=90)
        if resp.status_code == 200:
            return resp.json()
        if resp.status_code in (429, 500, 502, 503, 504):
            delay = float(resp.headers.get("Retry-After", 2 ** attempt))
            print(f"    HTTP {resp.status_code}; retrying in {delay:.0f}s "
                  f"(attempt {attempt}/{attempts})")
            time.sleep(delay)
            continue
        raise SystemExit(f"HTTP {resp.status_code} for {resp.url}\n{resp.text[:500]}")
    raise SystemExit(f"Gave up after {attempts} attempts: {url}")


def list_datasets(cfg: dict, api_key: str) -> None:
    """Print the live dataset catalogue so ids in config.json can be verified."""
    base = cfg["fingrid"]["base_url"]
    throttle = Throttle(cfg["fingrid"]["min_seconds_between_requests"])
    session = _session(api_key)
    page = 1
    print(f"{'id':>6}  {'interval':>9}  {'unit':<10} name")
    while True:
        payload = _get(session, f"{base}/datasets", {"page": page, "pageSize": 200}, throttle)
        rows = payload.get("data", payload if isinstance(payload, list) else [])
        if not rows:
            break
        for d in rows:
            print(f"{d.get('id', '?'):>6}  {str(d.get('dataPeriod', d.get('interval', '?'))):>9}  "
                  f"{str(d.get('unit', '?')):<10} {d.get('nameEn', d.get('name', ''))[:70]}")
        pag = payload.get("pagination", {})
        if page >= int(pag.get("lastPage", page)):
            break
        page += 1


def fetch_dataset(cfg, api_key, ds, start, end, resume=True) -> int:
    base = cfg["fingrid"]["base_url"]
    page_size = cfg["fingrid"]["page_size"]
    throttle = Throttle(cfg["fingrid"]["min_seconds_between_requests"])
    session = _session(api_key)
    out = DATA_RAW / f"fingrid_{ds['id']}_{ds['code']}.csv"

    if resume and out.exists() and out.stat().st_size > 0:
        with open(out, encoding="utf-8") as fh:
            existing = sum(1 for _ in fh) - 1
        print(f"  {out.name}: already has {existing:,} rows, skipping (--no-resume to refetch)")
        return existing

    written = 0
    page = 1
    with open(out, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["dataset_id", "series_code", "start_time", "end_time", "value"])
        while True:
            payload = _get(session, f"{base}/datasets/{ds['id']}/data",
                           {"startTime": start, "endTime": end,
                            "page": page, "pageSize": page_size,
                            "format": "json", "sortBy": "startTime", "sortOrder": "asc"},
                           throttle)
            rows = payload.get("data", payload if isinstance(payload, list) else [])
            if not rows:
                break
            for r in rows:
                writer.writerow([ds["id"], ds["code"], r.get("startTime"),
                                 r.get("endTime"), r.get("value")])
            written += len(rows)
            pag = payload.get("pagination", {})
            last = int(pag.get("lastPage", 0) or 0)
            print(f"  {ds['code']}: page {page}/{last or '?'}  rows {written:,}", end="\r")
            if last and page >= last:
                break
            if not last and len(rows) < page_size:
                break
            page += 1
    print(f"  {ds['code']}: {written:,} rows -> {out.name}" + " " * 20)
    return written


def main() -> None:
    cfg = load_config()
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true", help="print the live dataset catalogue and exit")
    ap.add_argument("--start", default=cfg["start_date"], help="UTC start date, YYYY-MM-DD")
    ap.add_argument("--end", default=None, help="UTC end date, YYYY-MM-DD (default: today)")
    ap.add_argument("--no-resume", action="store_true", help="refetch datasets already on disk")
    args = ap.parse_args()

    api_key = os.environ.get(cfg["fingrid"]["api_key_env"], "").strip()
    if not api_key:
        raise SystemExit(
            f"Set {cfg['fingrid']['api_key_env']} first. Free key: "
            "https://data.fingrid.fi/en/instructions\n"
            "Or run: python src/generate_dataset.py --synthetic")

    ensure_dirs()
    if args.list:
        list_datasets(cfg, api_key)
        return

    start = f"{args.start}T00:00:00Z"
    end = (f"{args.end}T00:00:00Z" if args.end
           else datetime.now(timezone.utc).strftime(UTC_FMT))

    step(f"Fetching {len(cfg['fingrid']['datasets'])} Fingrid series, {start} .. {end}")
    total = 0
    for ds in cfg["fingrid"]["datasets"]:
        total += fetch_dataset(cfg, api_key, ds, start, end, resume=not args.no_resume)
    print(f"\nTotal rows in data/raw: {total:,}")
    print("Next: python src/generate_dataset.py   (shapes raw series into the lab fact table)")


if __name__ == "__main__":
    main()
