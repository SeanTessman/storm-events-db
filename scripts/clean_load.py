#!/usr/bin/env python3
"""Clean the raw NOAA Storm Events files and load them into SQLite.

Reads the files listed in data/raw/MANIFEST.csv (written by download_data.py),
cleans them, rebuilds data/storm_events.db from schema.sql, loads every table,
and then runs the data checks in check_data.py. Any failed check stops the
script with a clear message.

Every cleaning decision is listed in CLEANING_NOTES below and printed with the
number of rows it affected, so the log shows exactly what was changed and why.

Usage:
    python3 scripts/clean_load.py
"""

import json
import re
import sqlite3
import sys
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = REPO_ROOT / "data" / "raw"
DB_PATH = REPO_ROOT / "data" / "storm_events.db"
SCHEMA = REPO_ROOT / "schema.sql"
REF_DIR = REPO_ROOT / "ref"
SUMMARY_PATH = REPO_ROOT / "data" / "load_summary.json"

DAMAGE_MULTIPLIER = {"": 1, "K": 1e3, "M": 1e6, "B": 1e9}
DAMAGE_PATTERN = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*([KMB]?)\s*$", re.IGNORECASE)
TIMEZONE_PATTERN = re.compile(r"^([A-Z]+)(-?\d{1,2})$")
RAW_DATETIME_FORMAT = "%d-%b-%y %H:%M:%S"   # e.g. 25-OCT-23 02:30:00
ISO = "%Y-%m-%d %H:%M:%S"

log_lines = []


def log(message: str) -> None:
    """Print a cleaning step and keep it for the summary file."""
    print("  " + message)
    log_lines.append(message)


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------

def read_manifest() -> pd.DataFrame:
    manifest = RAW_DIR / "MANIFEST.csv"
    if not manifest.exists():
        sys.exit("ERROR: data/raw/MANIFEST.csv not found. Run scripts/download_data.py first.")
    return pd.read_csv(manifest, dtype={"creation_date": str})


def read_raw(manifest: pd.DataFrame, file_type: str):
    """Read every file of one type as text; return the data and per-file row counts."""
    frames, counts = [], {}
    for name in manifest.loc[manifest.file_type == file_type, "file_name"]:
        df = pd.read_csv(RAW_DIR / name, dtype=str, keep_default_na=False, na_values=[""],
                         low_memory=False)
        counts[name] = len(df)
        frames.append(df)
    return pd.concat(frames, ignore_index=True), counts


def strip_text(df: pd.DataFrame) -> pd.DataFrame:
    """Trim surrounding whitespace in every text column; blank strings become missing."""
    for col in df.columns:
        df[col] = df[col].str.strip().replace("", pd.NA)
    return df


# ---------------------------------------------------------------------------
# Cleaning helpers
# ---------------------------------------------------------------------------

def parse_damage(series: pd.Series, name: str) -> pd.Series:
    """Convert '10.00K', '1.5M', '2B', or '0' to dollars. Missing stays missing (NULL).

    A missing value means NOAA has no estimate, which is not the same as $0 of
    damage, so it is stored as NULL. Totals in the analysis therefore cover
    reported damage only, and the report says so.
    """
    parts = series.str.upper().str.extract(DAMAGE_PATTERN)
    bad = series.notna() & parts[0].isna()
    if bad.any():
        sys.exit(f"ERROR: unreadable {name} values: {series[bad].unique()[:10]}")
    dollars = parts[0].astype(float) * parts[1].fillna("").map(DAMAGE_MULTIPLIER)
    log(f"{name}: converted K/M/B text to dollars; "
        f"{series.isna().sum():,} missing values kept as NULL (not reported, not $0); "
        f"{(parts[1] == '').sum():,} values had no suffix and were read as plain dollars")
    return dollars


def parse_timezone(series: pd.Series) -> pd.Series:
    """'CST-6' -> -6, 'EST-5' -> -5, 'GST10' -> +10 (Guam; NOAA leaves off the '+')."""
    parts = series.str.extract(TIMEZONE_PATTERN)
    bad = parts[1].isna()
    if bad.any():
        sys.exit(f"ERROR: unreadable CZ_TIMEZONE values: {series[bad].unique()}")
    offset = parts[1].astype(int)
    if (offset < -12).any() or (offset > 14).any():
        sys.exit("ERROR: a UTC offset is outside -12..+14")
    pairs = sorted(set(zip(series, offset)), key=lambda kv: (kv[1], kv[0]))
    forms = ", ".join(f"{label}->{value:+d}" for label, value in pairs)
    log(f"CZ_TIMEZONE: {series.nunique()} forms standardized to integer UTC offsets ({forms})")
    return offset


def parse_datetimes(series: pd.Series, name: str) -> pd.Series:
    """'25-OCT-23 02:30:00' -> Timestamp. Two-digit years map to 20YY."""
    parsed = pd.to_datetime(series, format=RAW_DATETIME_FORMAT, errors="coerce")
    if parsed.isna().any():
        sys.exit(f"ERROR: unreadable {name} values: {series[parsed.isna()].unique()[:10]}")
    return parsed


def to_int(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series, errors="raise").astype("Int64")


def to_float(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series, errors="raise").astype(float)


# ---------------------------------------------------------------------------
# Building each table
# ---------------------------------------------------------------------------

def remove_duplicate_events(details, fatalities, locations):
    """Drop events that repeat another event in every column except EVENT_ID.

    These are the same report filed twice (same place, time, magnitude, and
    narrative). In each group we keep the lowest EVENT_ID, except that an event
    with a fatality record is always kept, because fatality rows describe real
    people and must not lose their event. Location rows of dropped events are
    dropped with them.
    """
    key_cols = [c for c in details.columns if c != "EVENT_ID"]
    dup_mask = details.duplicated(key_cols, keep=False)
    dups = details.loc[dup_mask].copy()
    dups["_group"] = dups.groupby(key_cols, dropna=False).ngroup()
    dups["_has_fatality"] = dups.EVENT_ID.isin(fatalities.EVENT_ID)
    dups["_id"] = dups.EVENT_ID.astype(int)
    dups = dups.sort_values(["_group", "_id"])
    first = ~dups.duplicated("_group", keep="first")
    group_has_fatality = dups.groupby("_group")._has_fatality.transform("any")
    keep = (dups._has_fatality) | (first & ~group_has_fatality)
    drop_ids = set(dups.loc[~keep, "EVENT_ID"])

    n_loc = locations.EVENT_ID.isin(drop_ids).sum()
    log(f"Duplicates: {len(dups):,} events in {dups._group.nunique():,} groups were identical "
        f"except for EVENT_ID; dropped {len(drop_ids):,} repeat copies (kept lowest EVENT_ID, "
        f"or the copy with a fatality record) and their {n_loc:,} location rows")
    details = details[~details.EVENT_ID.isin(drop_ids)].reset_index(drop=True)
    locations = locations[~locations.EVENT_ID.isin(drop_ids)].reset_index(drop=True)
    return details, locations, len(drop_ids), int(n_loc)


def build_states(details: pd.DataFrame) -> pd.DataFrame:
    states = pd.read_csv(REF_DIR / "states.csv", dtype={"state_fips": int})
    raw = details[["STATE", "STATE_FIPS"]].drop_duplicates()
    merged = raw.merge(states, left_on="STATE", right_on="state_name", how="left")
    if merged.state_fips.isna().any():
        sys.exit(f"ERROR: STATE values missing from ref/states.csv: "
                 f"{merged.loc[merged.state_fips.isna(), 'STATE'].tolist()}")
    if (merged.state_fips != merged.STATE_FIPS.astype(int)).any():
        sys.exit("ERROR: STATE_FIPS in the raw data disagrees with ref/states.csv")
    counts = details.STATE.map(states.set_index("state_name").location_type).value_counts()
    log("STATE: kept all locations and labelled them in states.location_type "
        f"({', '.join(f'{k}: {v:,} events' for k, v in counts.items())}); "
        "analyses of U.S. states filter on location_type IN ('State', 'District')")
    return states


def build_event_types(details: pd.DataFrame) -> pd.DataFrame:
    types = pd.read_csv(REF_DIR / "event_types.csv")
    missing = set(details.EVENT_TYPE) - set(types.event_type)
    if missing:
        sys.exit(f"ERROR: event types missing from ref/event_types.csv: {sorted(missing)}")
    types.insert(0, "event_type_id", range(1, len(types) + 1))
    return types


def build_episodes(details: pd.DataFrame) -> pd.DataFrame:
    grouped = details.groupby("EPISODE_ID")
    for col in ("STATE_FIPS", "WFO"):
        if (grouped[col].nunique() > 1).any():
            sys.exit(f"ERROR: {col} varies within an episode; the episodes table design is wrong")

    narratives = details[["EPISODE_ID", "EPISODE_NARRATIVE"]].dropna().copy()
    n_conflict = (narratives.groupby("EPISODE_ID").EPISODE_NARRATIVE.nunique() > 1).sum()
    narratives["_len"] = narratives.EPISODE_NARRATIVE.str.len()
    longest = (narratives.sort_values("_len", ascending=False)
               .drop_duplicates("EPISODE_ID").set_index("EPISODE_ID").EPISODE_NARRATIVE)
    log(f"EPISODE_NARRATIVE: {n_conflict} episodes had differing narratives across their "
        "events (one an edited or shortened copy); kept the longest")

    episodes = grouped[["STATE_FIPS", "WFO"]].first().reset_index()
    episodes["episode_narrative"] = episodes.EPISODE_ID.map(longest)
    return pd.DataFrame({
        "episode_id": episodes.EPISODE_ID.astype(int),
        "state_fips": episodes.STATE_FIPS.astype(int),
        "wfo": episodes.WFO,
        "episode_narrative": episodes.episode_narrative,
    })


def build_events(details: pd.DataFrame, event_types: pd.DataFrame) -> pd.DataFrame:
    begin = parse_datetimes(details.BEGIN_DATE_TIME, "BEGIN_DATE_TIME")
    end = parse_datetimes(details.END_DATE_TIME, "END_DATE_TIME")
    if (begin.dt.year != details.YEAR.astype(int)).any():
        sys.exit("ERROR: two-digit years were expanded incorrectly (BEGIN year != YEAR)")
    log("BEGIN/END_DATE_TIME: parsed 'DD-MON-YY hh:mm:ss' to ISO 'YYYY-MM-DD hh:mm:ss' "
        "(checked that every expanded year equals the YEAR column)")

    offset = parse_timezone(details.CZ_TIMEZONE)
    utc_shift = pd.to_timedelta(-offset, unit="h")
    log("UTC times: added begin/end_datetime_utc = local time minus the UTC offset")

    cz_name = details.CZ_NAME.str.upper()
    log(f"CZ_NAME: upper-cased for consistency ({(cz_name != details.CZ_NAME).sum()} values changed)")

    type_id = details.EVENT_TYPE.map(event_types.set_index("event_type").event_type_id)

    return pd.DataFrame({
        "event_id": details.EVENT_ID.astype(int),
        "episode_id": details.EPISODE_ID.astype(int),
        "event_type_id": type_id.astype(int),
        "cz_type": details.CZ_TYPE,
        "cz_fips": details.CZ_FIPS.astype(int),
        "cz_name": cz_name,
        "begin_datetime": begin.dt.strftime(ISO),
        "end_datetime": end.dt.strftime(ISO),
        "utc_offset_hours": offset,
        "begin_datetime_utc": (begin + utc_shift).dt.strftime(ISO),
        "end_datetime_utc": (end + utc_shift).dt.strftime(ISO),
        "injuries_direct": to_int(details.INJURIES_DIRECT),
        "injuries_indirect": to_int(details.INJURIES_INDIRECT),
        "deaths_direct": to_int(details.DEATHS_DIRECT),
        "deaths_indirect": to_int(details.DEATHS_INDIRECT),
        "damage_property": parse_damage(details.DAMAGE_PROPERTY, "DAMAGE_PROPERTY"),
        "damage_crops": parse_damage(details.DAMAGE_CROPS, "DAMAGE_CROPS"),
        "source": details.SOURCE,
        "magnitude": to_float(details.MAGNITUDE),
        "magnitude_type": details.MAGNITUDE_TYPE,
        "flood_cause": details.FLOOD_CAUSE,
        "hurricane_category": to_int(details.CATEGORY),
        "begin_range": to_float(details.BEGIN_RANGE),
        "begin_azimuth": details.BEGIN_AZIMUTH,
        "begin_location": details.BEGIN_LOCATION,
        "end_range": to_float(details.END_RANGE),
        "end_azimuth": details.END_AZIMUTH,
        "end_location": details.END_LOCATION,
        "begin_lat": to_float(details.BEGIN_LAT),
        "begin_lon": to_float(details.BEGIN_LON),
        "end_lat": to_float(details.END_LAT),
        "end_lon": to_float(details.END_LON),
        "event_narrative": details.EVENT_NARRATIVE,
    })


def build_tornadoes(details: pd.DataFrame) -> pd.DataFrame:
    tor = details[details.EVENT_TYPE == "Tornado"]
    if tor.TOR_F_SCALE.isna().any():
        sys.exit("ERROR: a tornado event has no EF rating")
    if details.loc[details.EVENT_TYPE != "Tornado", "TOR_F_SCALE"].notna().any():
        sys.exit("ERROR: a non-tornado event has an EF rating")
    log(f"Tornadoes: moved TOR_* columns for {len(tor):,} tornado events to the tornadoes "
        f"table; {(tor.TOR_F_SCALE == 'EFU').sum():,} rated EFU (unknown) are kept as 'EFU'")
    return pd.DataFrame({
        "event_id": tor.EVENT_ID.astype(int),
        "ef_scale": tor.TOR_F_SCALE,
        "length_miles": to_float(tor.TOR_LENGTH),
        "width_yards": to_float(tor.TOR_WIDTH),
        "other_wfo": tor.TOR_OTHER_WFO,
        "other_cz_state": tor.TOR_OTHER_CZ_STATE,
        "other_cz_fips": to_int(tor.TOR_OTHER_CZ_FIPS),
        "other_cz_name": tor.TOR_OTHER_CZ_NAME,
    })


def build_fatalities(raw: pd.DataFrame) -> pd.DataFrame:
    date = pd.to_datetime(raw.FATALITY_DATE, format="%m/%d/%Y %H:%M:%S", errors="coerce")
    if date.isna().any():
        sys.exit("ERROR: unreadable FATALITY_DATE values")
    log(f"Fatalities: dates converted to ISO; {raw.FATALITY_AGE.isna().sum():,} missing ages and "
        f"{raw.FATALITY_SEX.isna().sum():,} missing sexes kept as NULL (not reported)")
    return pd.DataFrame({
        "fatality_id": raw.FATALITY_ID.astype(int),
        "event_id": raw.EVENT_ID.astype(int),
        "fatality_type": raw.FATALITY_TYPE,
        "fatality_date": date.dt.strftime("%Y-%m-%d"),
        "age": to_int(raw.FATALITY_AGE),
        "sex": raw.FATALITY_SEX,
        "location": raw.FATALITY_LOCATION,
    })


def build_locations(raw: pd.DataFrame) -> pd.DataFrame:
    log("Locations: dropped EPISODE_ID and YEARMONTH (follow from EVENT_ID) and LAT2/LON2 "
        "(repeat LATITUDE/LONGITUDE in degrees-minutes form)")
    return pd.DataFrame({
        "event_id": raw.EVENT_ID.astype(int),
        "location_index": raw.LOCATION_INDEX.astype(int),
        "range_miles": to_float(raw.RANGE),
        "azimuth": raw.AZIMUTH,
        "location": raw.LOCATION,
        "latitude": to_float(raw.LATITUDE),
        "longitude": to_float(raw.LONGITUDE),
    })


def build_source_files(manifest: pd.DataFrame, counts: dict) -> pd.DataFrame:
    created = pd.to_datetime(manifest.creation_date, format="%Y%m%d").dt.strftime("%Y-%m-%d")
    return pd.DataFrame({
        "file_name": manifest.file_name,
        "file_type": manifest.file_type,
        "data_year": manifest.year.astype(int),
        "creation_date": created,
        "sha256": manifest.sha256,
        "rows_in_file": manifest.file_name.map(counts).astype(int),
    })


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> int:
    manifest = read_manifest()
    print(f"Reading {len(manifest)} raw files listed in data/raw/MANIFEST.csv")
    details, n_details = read_raw(manifest, "details")
    fatalities, n_fat = read_raw(manifest, "fatalities")
    locations, n_loc = read_raw(manifest, "locations")
    details, fatalities, locations = (strip_text(df) for df in (details, fatalities, locations))
    print(f"  details: {len(details):,} rows, fatalities: {len(fatalities):,}, "
          f"locations: {len(locations):,}")

    print("Cleaning")
    log("All text columns: trimmed surrounding spaces; blank strings stored as NULL")
    details, locations, n_dup, n_dup_loc = remove_duplicate_events(details, fatalities, locations)

    tables = {}
    tables["states"] = build_states(details)
    tables["event_types"] = build_event_types(details)
    tables["episodes"] = build_episodes(details)
    tables["events"] = build_events(details, tables["event_types"])
    tables["tornadoes"] = build_tornadoes(details)
    tables["fatalities"] = build_fatalities(fatalities)
    tables["event_locations"] = build_locations(locations)
    tables["source_files"] = build_source_files(manifest, {**n_details, **n_fat, **n_loc})

    print(f"Building {DB_PATH.relative_to(REPO_ROOT)} from schema.sql")
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if DB_PATH.exists():
        DB_PATH.unlink()
    con = sqlite3.connect(DB_PATH)
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(SCHEMA.read_text())
    # Parents before children so every foreign key already exists when a row arrives.
    for name in ("states", "event_types", "episodes", "events", "tornadoes",
                 "fatalities", "event_locations", "source_files"):
        tables[name].to_sql(name, con, if_exists="append", index=False)
        print(f"  loaded {name:16s} {len(tables[name]):>9,} rows")
    con.commit()
    con.close()

    summary = {
        "raw_details_rows": int(sum(n_details.values())),
        "raw_fatality_rows": int(sum(n_fat.values())),
        "raw_location_rows": int(sum(n_loc.values())),
        "duplicate_events_dropped": n_dup,
        "duplicate_event_locations_dropped": n_dup_loc,
        "cleaning_log": log_lines,
    }
    SUMMARY_PATH.write_text(json.dumps(summary, indent=2))
    print(f"Cleaning log written to {SUMMARY_PATH.relative_to(REPO_ROOT)}")

    # Run the data checks right away; a failed check exits with an error.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import check_data
    check_data.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
