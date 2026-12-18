#!/usr/bin/env python3
"""Run every query in queries.sql, demonstrate the indexes, and test the lookup.

1. Shows EXPLAIN QUERY PLAN (and timing) for two queries with no indexes,
   creates the indexes in indexes.sql, then shows the plans again.
2. Runs each query in queries.sql and saves its result to
   output/queries/<name>.csv.
3. Calls lookup_events() a few times, including with a malicious-looking
   input, to show the parameterized query works.

All output is also written to output/query_report.txt.

Usage:
    python3 scripts/run_queries.py
"""

import re
import sqlite3
import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lookup import lookup_events  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = REPO_ROOT / "data" / "storm_events.db"
OUT_DIR = REPO_ROOT / "output" / "queries"
REPORT = REPO_ROOT / "output" / "query_report.txt"

INDEX_NAMES = ["idx_events_type_begin", "idx_events_episode",
               "idx_episodes_state", "idx_fatalities_event"]

# Queries used to show the effect of the indexes.
DEMOS = {
    "Count and total damage of tornadoes in 2024 (uses idx_events_type_begin)": """
        SELECT COUNT(*), SUM(damage_property)
        FROM   events
        WHERE  event_type_id = (SELECT event_type_id FROM event_types WHERE event_type = 'Tornado')
          AND  begin_datetime >= '2024-01-01' AND begin_datetime < '2025-01-01'""",
    "All events in Connecticut (uses idx_episodes_state and idx_events_episode)": """
        SELECT e.event_id, e.begin_datetime
        FROM   episodes p
        JOIN   events   e ON e.episode_id = p.episode_id
        WHERE  p.state_fips = 9""",
}

lines = []


def out(text=""):
    print(text)
    lines.append(text)


def plan(con, sql):
    return "\n".join(f"    {row[3]}" for row in con.execute("EXPLAIN QUERY PLAN " + sql))


def timed(con, sql, repeats=5):
    start = time.perf_counter()
    for _ in range(repeats):
        con.execute(sql).fetchall()
    return (time.perf_counter() - start) / repeats * 1000


def split_queries(text):
    """Return (name, sql) pairs from the '-- name:' blocks in queries.sql."""
    blocks = re.split(r"^-- name:\s*", text, flags=re.MULTILINE)[1:]
    return [(b.split("\n", 1)[0].strip(), b.split("\n", 1)[1].strip()) for b in blocks]


def main() -> int:
    if not DB_PATH.exists():
        sys.exit("ERROR: database not built yet. Run scripts/clean_load.py first.")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)

    # --- 1. Indexes: before and after --------------------------------------
    out("=" * 72)
    out("INDEXES: EXPLAIN QUERY PLAN before and after")
    out("=" * 72)
    for name in INDEX_NAMES:                      # start from a clean slate
        con.execute(f"DROP INDEX IF EXISTS {name}")
    before = {title: (plan(con, sql), timed(con, sql)) for title, sql in DEMOS.items()}
    con.executescript((REPO_ROOT / "indexes.sql").read_text())
    con.execute("ANALYZE")
    after = {title: (plan(con, sql), timed(con, sql)) for title, sql in DEMOS.items()}
    for title, sql in DEMOS.items():
        out(f"\n{title}\n{sql.rstrip()}\n")
        out(f"  BEFORE indexes ({before[title][1]:.2f} ms per run):\n{before[title][0]}")
        out(f"  AFTER indexes  ({after[title][1]:.2f} ms per run):\n{after[title][0]}")
    used = all("USING INDEX" in after[t][0] or "USING COVERING INDEX" in after[t][0]
               for t in DEMOS)
    assert used, "An index was not used in the 'after' plan"

    # --- 2. Every query in queries.sql --------------------------------------
    out("\n" + "=" * 72)
    out("QUERIES (results saved to output/queries/)")
    out("=" * 72)
    for name, sql in split_queries((REPO_ROOT / "queries.sql").read_text()):
        question = re.search(r"-- Question:\s*(.*?)(?:\n-- \(|\n[A-Z])", sql, re.S)
        df = pd.read_sql_query(sql, con)
        df.to_csv(OUT_DIR / f"{name}.csv", index=False)
        q = " ".join(question.group(1).replace("--", " ").split()) if question else ""
        out(f"\n[{name}] {q}\n{df.head(10).to_string(index=False)}")
        if len(df) > 10:
            out(f"  ... {len(df)} rows in total")
    con.close()

    # --- 3. Parameterized lookup -------------------------------------------
    out("\n" + "=" * 72)
    out("LOOKUP FUNCTION (parameterized)")
    out("=" * 72)
    for kwargs in ({"state": "CT", "event_type": "Tornado"},
                   {"county": "Hartford", "year": 2023, "limit": 5},
                   {"state": "TEXAS'; DROP TABLE events; --"}):
        df = lookup_events(**kwargs)
        out(f"\nlookup_events({', '.join(f'{k}={v!r}' for k, v in kwargs.items())}) "
            f"-> {len(df)} rows")
        if len(df):
            out(df.head(5).to_string(index=False))
    with sqlite3.connect(DB_PATH) as con:
        n = con.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    out(f"\nevents table still has {n:,} rows after the injection-style input.")

    REPORT.write_text("\n".join(lines) + "\n")
    print(f"\nReport written to {REPORT.relative_to(REPO_ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
