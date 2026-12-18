# Cleaning decisions


| # | Issue | What the script does | Why | Rows affected |
|---|---|---|---|---|
| 1 | Damage stored as text (`10.00K`, `1.5M`, `2B`, `0`) | Number × 1,000 / 1,000,000 / 1,000,000,000; a bare number is read as dollars | Needed for sums and comparisons. The format PDF defines K = thousand, M = million | 271,733 property, 270,766 crop values converted |
| 2 | Damage missing | Stored as NULL, **not** $0 | A blank means no estimate was entered. Mostly wind and hail reports, where no one assessed damage. Treating it as $0 would claim there was no damage. Totals in the report are "reported damage" and say so | 78,080 property, 79,047 crop |
| 3 | Dates like `25-OCT-23 02:30:00` | Parsed and stored as `2023-10-25 02:30:00` (ISO 8601) | Sorts correctly as text and works with SQLite's date functions. The script asserts that every expanded 4-digit year equals the `YEAR` column, so no 19xx/20xx mix-up is possible | all 349,813 events |
| 4 | Redundant date parts (`YEAR`, `MONTH_NAME`, `BEGIN_YEARMONTH`, `BEGIN_DAY`, `BEGIN_TIME`, `END_*`) | Dropped | They repeat the full datetime and could disagree with it | — |
| 5 | Time zones in 12 forms (`CST-6`, `CDT-5`, `GST10`, …) | Stored as an integer UTC offset (`-6`, `-5`, `+10`). The local time is kept and UTC times are added | One numeric format allows comparisons across zones. `GST10` is Guam (UTC+10), written without its `+` sign | all events; 157 `GST10` |
| 6 | Daylight labels (`PDT-7`, `EDT-4`, `CDT-5`) on 366 events | The offset written in the label is used | NWS says times are "usually" in local standard time. These events are labelled otherwise, so the label is trusted rather than guessed at | 366 |
| 7 | `STATE` includes 14 bodies of water and 4 territories | All kept; each is labelled in `states.location_type` (State / District / Territory / Water) and states get a Census region | Marine events are real events, so dropping them would lose data. Each analysis decides what to include, and the state-level analyses use State + District | 14,046 water, 2,403 territory |
| 8 | Duplicate reports: rows identical in every column except `EVENT_ID` | Kept one copy, the lowest `EVENT_ID`, or every copy that has a fatality record | They are the same report entered twice and would double-count damage and deaths. A fatality record is never orphaned | 363 events and their 267 location rows dropped |
| 9 | Episode narrative differs between events of the same episode | Kept the longest version | The shorter versions are truncated or edited copies of the same text | 34 episodes |
| 10 | Tornado-only columns (`TOR_*`) | Moved to the `tornadoes` table. `EFU` (unknown rating) is kept as its own value | Each is NULL for 97.6% of events. `EFU` is a real NWS rating, meaning "not enough damage to rate" | 8,231 tornadoes; 1,196 EFU |
| 11 | Missing fatality age / sex | Kept as NULL | No basis for imputing them | 2,261 ages, 1,906 sexes |
| 12 | Whitespace and blanks | Trimmed; empty strings stored as NULL | Prevents `'BEVIS'` ≠ `'BEVIS '` mismatches | all text |
| 13 | `CZ_NAME` case | Upper-cased | One value was in mixed case | 1 |
| 14 | `DATA_SOURCE` (always `CSV`), `LAT2`/`LON2`, `EPISODE_ID` in the locations file | Dropped | Constant, or repeat other columns | — |

## Known issue left as is

The `fatalities` file lists 4,350 direct deaths, but `DEATHS_DIRECT` in the
details file sums to 4,337. Both come from NOAA. Neither is "corrected"; the
check script prints the difference, and the report notes it.
