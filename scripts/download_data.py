#!/usr/bin/env python3
"""Download NOAA Storm Events bulk CSV files for a range of years.

NOAA publishes three gzipped CSV files per year (details, fatalities,
locations). Each file name ends in a creation date, e.g.

    StormEvents_details-ftp_v1.0_d2023_c20261119.csv.gz

The creation date changes whenever NOAA revises a year, and the directory
sometimes holds several versions of the same year at once. So this script
never hard-codes file names: it reads the directory listing, matches names
with a regular expression, and keeps the newest creation date for each
(file type, year) pair.

Every file it downloads is recorded in data/raw/MANIFEST.csv with its
creation date, size, SHA-256 checksum, and download time, so the exact
versions used in the analysis are documented.

Usage:
    python3 scripts/download_data.py                  # 2021-2025 (default)
    python3 scripts/download_data.py --start 2021 --end 2025
    python3 scripts/download_data.py --force          # re-download even if present
"""

import argparse
import csv
import hashlib
import re
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE_URL = "https://www.ncei.noaa.gov/pub/data/swdi/stormevents/csvfiles/"
FILE_TYPES = ("details", "fatalities", "locations")

# Captures the file type, data year, and creation date from a file name.
FILE_PATTERN = re.compile(
    r"StormEvents_(details|fatalities|locations)-ftp_v1\.0_d(\d{4})_c(\d{8})\.csv\.gz"
)

REPO_ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = REPO_ROOT / "data" / "raw"
MANIFEST = RAW_DIR / "MANIFEST.csv"


def fetch_listing(url: str) -> str:
    """Return the HTML of NOAA's directory listing."""
    with urllib.request.urlopen(url, timeout=60) as resp:
        return resp.read().decode("utf-8", errors="replace")


def latest_versions(listing: str, years: range) -> dict:
    """Map (file_type, year) -> (file_name, creation_date) for the newest version."""
    latest = {}
    for name in set(FILE_PATTERN.findall(listing)):
        ftype, year, created = name
        year = int(year)
        if year not in years:
            continue
        key = (ftype, year)
        if key not in latest or created > latest[key][1]:
            fname = f"StormEvents_{ftype}-ftp_v1.0_d{year}_c{created}.csv.gz"
            latest[key] = (fname, created)
    return latest


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download(url: str, dest: Path) -> None:
    """Download to a temporary name first so a failed transfer never looks complete."""
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(url, timeout=300) as resp, open(tmp, "wb") as out:
        while chunk := resp.read(1 << 20):
            out.write(chunk)
    tmp.replace(dest)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--start", type=int, default=2021, help="first year (default 2021)")
    parser.add_argument("--end", type=int, default=2025, help="last year (default 2025)")
    parser.add_argument("--force", action="store_true", help="re-download existing files")
    args = parser.parse_args()

    if args.start > args.end:
        sys.exit("ERROR: --start must not be after --end")
    years = range(args.start, args.end + 1)

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Reading file list from {BASE_URL}")
    latest = latest_versions(fetch_listing(BASE_URL), years)

    missing = [(t, y) for y in years for t in FILE_TYPES if (t, y) not in latest]
    if missing:
        sys.exit(f"ERROR: NOAA has no file for: {missing}")

    rows = []
    for year in years:
        for ftype in FILE_TYPES:
            fname, created = latest[(ftype, year)]
            dest = RAW_DIR / fname
            if dest.exists() and not args.force:
                print(f"  already have {fname}")
            else:
                print(f"  downloading {fname}")
                download(BASE_URL + fname, dest)
            rows.append({
                "file_type": ftype,
                "year": year,
                "creation_date": created,
                "file_name": fname,
                "bytes": dest.stat().st_size,
                "sha256": sha256(dest),
                "recorded_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "source_url": BASE_URL + fname,
            })

    # Remove older versions of the same year/type so the loader sees one file each.
    keep = {r["file_name"] for r in rows}
    for old in RAW_DIR.glob("StormEvents_*.csv.gz"):
        m = FILE_PATTERN.fullmatch(old.name)
        if m and int(m.group(2)) in years and old.name not in keep:
            print(f"  removing superseded version {old.name}")
            old.unlink()

    with open(MANIFEST, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    print(f"Done: {len(rows)} files in {RAW_DIR}; versions recorded in {MANIFEST}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
