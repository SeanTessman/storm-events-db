#!/usr/bin/env python3
"""Look up storm events by state, county/zone, event type, and/or year.

The SQL is a single fixed string. Every value the user supplies is passed to
SQLite as a parameter (the ? placeholders), never pasted into the SQL text,
so input like "TEXAS'; DROP TABLE events; --" is treated as an ordinary
(non-matching) state name, not as SQL.

From the command line:
    python3 scripts/lookup.py --state CONNECTICUT
    python3 scripts/lookup.py --state TEXAS --type Tornado --year 2024
    python3 scripts/lookup.py --county HARTFORD --limit 5

From Python:
    from lookup import lookup_events
    df = lookup_events(state="Connecticut", event_type="Flood")
"""

import argparse
import sqlite3
import sys
from pathlib import Path

import pandas as pd

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "storm_events.db"

# A filter whose parameter is NULL is switched off: (? IS NULL OR column = ?).
LOOKUP_SQL = """
SELECT  e.event_id,
        date(e.begin_datetime)                    AS begin_date,
        s.state_name                              AS state,
        e.cz_name                                 AS county_or_zone,
        t.event_type,
        e.deaths_direct + e.deaths_indirect       AS deaths,
        e.injuries_direct + e.injuries_indirect   AS injuries,
        e.damage_property                         AS property_damage_usd,
        e.magnitude
FROM    events      e
JOIN    episodes    p ON p.episode_id    = e.episode_id
JOIN    states      s ON s.state_fips    = p.state_fips
JOIN    event_types t ON t.event_type_id = e.event_type_id
WHERE   (:state  IS NULL OR s.state_name = :state OR s.state_abbr = :state)
  AND   (:county IS NULL OR e.cz_name    = :county)
  AND   (:etype  IS NULL OR t.event_type = :etype)
  AND   (:year   IS NULL OR e.begin_datetime >= :year_start AND e.begin_datetime < :year_end)
ORDER BY e.begin_datetime
LIMIT   :limit
"""


def lookup_events(state=None, county=None, event_type=None, year=None, limit=50,
                  db_path=DB_PATH) -> pd.DataFrame:
    """Return events matching every filter that is given (all are optional).

    state       full name or 2-letter abbreviation, any case ("Texas", "TX")
    county      county or forecast-zone name, any case ("Hartford")
    event_type  NWS event type, exact spelling ("Tornado", "Flash Flood")
    year        a single year, e.g. 2023
    limit       maximum number of rows (default 50)
    """
    params = {
        "state": state.strip().upper() if state else None,
        "county": county.strip().upper() if county else None,
        "etype": event_type.strip() if event_type else None,
        "year": int(year) if year else None,
        "year_start": f"{int(year)}-01-01" if year else None,
        "year_end": f"{int(year) + 1}-01-01" if year else None,
        "limit": int(limit),
    }
    with sqlite3.connect(db_path) as con:
        return pd.read_sql_query(LOOKUP_SQL, con, params=params)


def main() -> int:
    parser = argparse.ArgumentParser(description="Look up storm events.")
    parser.add_argument("--state")
    parser.add_argument("--county")
    parser.add_argument("--type", dest="event_type")
    parser.add_argument("--year", type=int)
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()
    if not DB_PATH.exists():
        sys.exit("ERROR: database not built yet. Run scripts/clean_load.py first.")
    df = lookup_events(args.state, args.county, args.event_type, args.year, args.limit)
    with pd.option_context("display.width", 160, "display.max_columns", 20):
        print(df.to_string(index=False) if len(df) else "No matching events.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
