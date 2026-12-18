#!/usr/bin/env python3
"""Check that the loaded database is consistent with the raw files and with itself.

Each check is an assert that should hold for correctly cleaned data. A failure
stops the script with a message saying what went wrong. clean_load.py runs this
automatically after loading; it can also be run on its own:

    python3 scripts/check_data.py
"""

import json
import sqlite3
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = REPO_ROOT / "data" / "storm_events.db"
SUMMARY_PATH = REPO_ROOT / "data" / "load_summary.json"

# No single U.S. storm event in 2021-2025 has a NOAA estimate anywhere near
# $100 billion (Hurricane Ian, the costliest, is split across many county and
# zone events). A value above this almost certainly means K/M/B was mis-read.
MAX_PLAUSIBLE_EVENT_DAMAGE = 1e11


def one(con, sql, params=()):
    return con.execute(sql, params).fetchone()[0]


def run_checks(con, summary) -> int:
    passed = 0

    def check(condition, message):
        nonlocal passed
        assert condition, f"DATA CHECK FAILED: {message}"
        passed += 1

    # 1. Every raw details row is either loaded or was dropped as a duplicate.
    n_events = one(con, "SELECT COUNT(*) FROM events")
    expected = summary["raw_details_rows"] - summary["duplicate_events_dropped"]
    check(n_events == expected,
          f"events has {n_events:,} rows; expected {expected:,} "
          f"(raw rows minus duplicates dropped)")

    # 2. The raw row counts stored with each file agree with what was loaded.
    raw_from_db = one(con, "SELECT SUM(rows_in_file) FROM source_files WHERE file_type='details'")
    check(raw_from_db == summary["raw_details_rows"],
          "source_files row counts for details do not match the raw files that were read")

    # 3. Every fatality row was loaded (no person's record is ever dropped).
    n_fat = one(con, "SELECT COUNT(*) FROM fatalities")
    check(n_fat == summary["raw_fatality_rows"],
          f"fatalities has {n_fat:,} rows but the raw files have {summary['raw_fatality_rows']:,}")

    # 4. Every location row was loaded, except those of dropped duplicate events.
    n_loc = one(con, "SELECT COUNT(*) FROM event_locations")
    exp_loc = summary["raw_location_rows"] - summary["duplicate_event_locations_dropped"]
    check(n_loc == exp_loc, f"event_locations has {n_loc:,} rows; expected {exp_loc:,}")

    # 5. Every fatality and location points to an existing event.
    orphans = one(con, """SELECT COUNT(*) FROM fatalities f
                          LEFT JOIN events e ON f.event_id = e.event_id
                          WHERE e.event_id IS NULL""")
    check(orphans == 0, f"{orphans} fatalities refer to events that do not exist")
    fk_problems = con.execute("PRAGMA foreign_key_check").fetchall()
    check(not fk_problems, f"foreign key violations: {fk_problems[:5]}")

    # 6. No damage value is negative or implausibly large (catches K/M/B mix-ups).
    bad = one(con, """SELECT COUNT(*) FROM events
                      WHERE damage_property < 0 OR damage_crops < 0
                         OR damage_property > ? OR damage_crops > ?""",
              (MAX_PLAUSIBLE_EVENT_DAMAGE, MAX_PLAUSIBLE_EVENT_DAMAGE))
    check(bad == 0, f"{bad} events have negative or implausibly large damage values")

    # 7. No event ends before it begins.
    backwards = one(con, "SELECT COUNT(*) FROM events WHERE end_datetime < begin_datetime")
    check(backwards == 0, f"{backwards} events end before they begin")

    # 8. Every event begins within the years that were downloaded.
    years = con.execute("SELECT MIN(data_year), MAX(data_year) FROM source_files").fetchone()
    outside = one(con, """SELECT COUNT(*) FROM events
                          WHERE CAST(strftime('%Y', begin_datetime) AS INTEGER) NOT BETWEEN ? AND ?""",
                  years)
    check(outside == 0, f"{outside} events begin outside {years[0]}-{years[1]}")

    # 9. UTC times are consistent with the stored offset.
    utc_bad = one(con, """SELECT COUNT(*) FROM events
                          WHERE datetime(begin_datetime, printf('%+d hours', -utc_offset_hours))
                                <> begin_datetime_utc""")
    check(utc_bad == 0, f"{utc_bad} events have a UTC time that does not match their offset")

    # 10. Tornado rows and tornado events match one-to-one.
    tor_events = one(con, """SELECT COUNT(*) FROM events e
                             JOIN event_types t ON e.event_type_id = t.event_type_id
                             WHERE t.event_type = 'Tornado'""")
    tor_rows = one(con, "SELECT COUNT(*) FROM tornadoes")
    check(tor_events == tor_rows,
          f"{tor_events} tornado events but {tor_rows} rows in tornadoes")

    # 11. Every episode has at least one event.
    empty = one(con, """SELECT COUNT(*) FROM episodes
                        WHERE episode_id NOT IN (SELECT episode_id FROM events)""")
    check(empty == 0, f"{empty} episodes have no events")

    # 12. No two events are still identical in every column but event_id, except
    #     where both copies have fatality records (those are kept on purpose).
    cols = ", ".join(r[1] for r in con.execute("PRAGMA table_info(events)")
                     if r[1] != "event_id")
    dups = one(con, f"""SELECT COUNT(*) FROM (
                          SELECT 1 FROM events
                          GROUP BY {cols}
                          HAVING COUNT(*) > 1
                             AND SUM(event_id IN (SELECT event_id FROM fatalities)) < COUNT(*))""")
    check(dups == 0, f"{dups} groups of duplicate events remain")

    return passed


def main() -> int:
    if not DB_PATH.exists() or not SUMMARY_PATH.exists():
        sys.exit("ERROR: database not built yet. Run scripts/clean_load.py first.")
    summary = json.loads(SUMMARY_PATH.read_text())
    con = sqlite3.connect(DB_PATH)
    try:
        n = run_checks(con, summary)
    except AssertionError as err:
        sys.exit(str(err))
    finally:
        con.close()

    # Not an assert: a known disagreement inside NOAA's own data, reported for the record.
    con = sqlite3.connect(DB_PATH)
    direct_col = one(con, "SELECT SUM(deaths_direct) FROM events")
    direct_rows = one(con, "SELECT COUNT(*) FROM fatalities WHERE fatality_type = 'D'")
    con.close()
    print(f"All {n} data checks passed.")
    print(f"Note: events.deaths_direct sums to {direct_col:,}, while the fatalities file lists "
          f"{direct_rows:,} direct deaths (a difference in NOAA's source data).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
