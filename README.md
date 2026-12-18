# U.S. Storm Events, 2021–2025: A SQLite Database and Analysis

Final project for STAT 3205

Sean Tessman

This project downloads NOAA's [Storm Events Database](https://www.ncei.noaa.gov/access/storm-events-database/)
bulk files for 2021–2025, cleans them, loads them into a normalized SQLite
database, checks the data, and answers three research questions:

1. Which event types cause the most deaths, injuries, and damage, and has that changed from 2021 to 2025?
2. How do event counts vary by month and season, and does the pattern differ by region?
3. Which states have the most tornadoes, and how are tornadoes distributed across the EF scale?

## Requirements

- Python 3.9 or newer, with the packages in `requirements.txt`
- `sqlite3` is part of the Python standard library; no separate install is needed
- Internet access to `www.ncei.noaa.gov` for the download step

## Rebuild everything from scratch

Run these commands a Linux server:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

python3 scripts/download_data.py --start 2021 --end 2025   
python3 scripts/clean_load.py                              # builds data/storm_events.db, then runs the checks
```

`clean_load.py` rebuilds the database from `schema.sql` each time, prints 
every cleaning step with the number of rows it changed, and then runs the 13
data checks in `scripts/check_data.py`.
 The checks can also be run alone with `python3 scripts/check_data.py`.

Then run the queries and the index demonstration:

```bash
python3 scripts/run_queries.py      # runs queries.sql, creates indexes, writes output/query_report.txt
```

`run_queries.py` shows `EXPLAIN QUERY PLAN` for two queries
before and after creating the indexes in `indexes.sql`, saves each query's
result to `output/queries/<name>.csv`, and tests the lookup function.

To look up events:

```bash
python3 scripts/lookup.py --state CT --type Tornado
python3 scripts/lookup.py --county Hartford --year 2023 --limit 5
```

Then make the figures and tables, and render the report:

```bash
python3 scripts/make_figures.py     
quarto render report/report.qmd     
```

The report is a Quarto document with Python code chunks.

## Repository layout

| Path | Contents |
|------|----------|
| `scripts/download_data.py` | Downloads the newest version of each year's details, fatalities, and locations files and records the versions in `data/raw/MANIFEST.csv` |
| `scripts/clean_load.py` | Cleans the raw files and loads every table |
| `scripts/check_data.py` | 13 `assert` checks run after loading |
| `queries.sql` | Nine commented queries (JOINs, GROUP BYs, subqueries) |
| `indexes.sql` | Four indexes used by the queries and the lookup function |
| `scripts/run_queries.py` | Runs the queries, shows `EXPLAIN QUERY PLAN` before/after the indexes, saves results |
| `scripts/lookup.py` | `lookup_events()`: parameterized lookup by state, county/zone, event type, and year |
| `scripts/make_figures.py` | Builds every figure and table in the report from SQL queries |
| `report/report.qmd` | The report (Quarto, Python chunks); `report/references.bib` holds the citations |
| `storm-events-db.Rproj` | RStudio project file: open this to work on the report in RStudio |
| `docs/cleaning_decisions.md` | Every cleaning decision, with the reason and the rows affected |
| `schema.sql` | `CREATE TABLE` statements for the SQLite database |
| `docs/erd.mmd`, `docs/erd.png` | Entity-relationship diagram (crow's foot notation); the `.mmd` source also renders on GitHub |
| `docs/design_notes.md` | Which raw columns went to which table, and why |
| `ref/states.csv` | Lookup: state FIPS, name, abbreviation, location type (State / District / Territory / Water), Census region |
| `ref/event_types.csv` | Lookup: NWS event type, county/zone/marine designator, analysis category |
| `data/` | Raw downloads and the database (not committed; rebuilt by the scripts) |

## Database design

![ERD](docs/erd.png)

## Data source

NOAA National Centers for Environmental Information (NCEI), Storm Events Database,
bulk CSV files: <https://www.ncei.noaa.gov/pub/data/swdi/stormevents/csvfiles/>.
Column definitions: `Storm-Data-Bulk-csv-Format.pdf` in the same directory.
