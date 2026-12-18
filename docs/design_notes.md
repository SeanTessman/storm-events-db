# Database design notes


## How the 51 raw `details` columns were split

| Raw column(s) | Where it went | Why |
|---|---|---|
| `EPISODE_ID`, `WFO`, `EPISODE_NARRATIVE` | `episodes` | Same value for every event in an episode (checked: 100% of episodes for `WFO`; 99.93% for the narrative, see below). Storing them once per episode instead of once per event removes a transitive dependency (`EVENT_ID → EPISODE_ID → WFO`), which 3NF requires. |
| `STATE`, `STATE_FIPS` | `episodes.state_fips` → `states` lookup | Every episode is in exactly one state (checked), so state depends on the episode, not the event. The state *name* depends only on the FIPS code (1-to-1, checked), so the name lives once in `states`. |
| `EVENT_TYPE` | `events.event_type_id` → `event_types` lookup | 54 distinct text values repeated across 350k rows. The lookup also stores the NWS county/zone/marine designator and an analysis category (Convective, Flood, Winter, …). |
| `TOR_F_SCALE`, `TOR_LENGTH`, `TOR_WIDTH`, `TOR_OTHER_*` | `tornadoes` (1-to-0..1 with `events`) | These only apply to the 8,233 tornado events (2.4%); everywhere else they are NULL. |
| `YEAR`, `MONTH_NAME`, `BEGIN_YEARMONTH`, `BEGIN_DAY`, `BEGIN_TIME`, `END_YEARMONTH`, `END_DAY`, `END_TIME` | dropped | Derived from `BEGIN_DATE_TIME` / `END_DATE_TIME`, which are stored in ISO-8601 form. Keeping both versions invites them to disagree. |
| `DATA_SOURCE` | dropped | Constant (`CSV`) in every row. |
| `CATEGORY` | `events.hurricane_category` | Kept and renamed; only 154 rows have a value. |
| Everything else (location, timing, injuries, deaths, damage, magnitude, narrative) | `events` | Depends on the event itself. |

From the `fatalities` file, `FAT_YEARMONTH`, `FAT_DAY`, `FAT_TIME`, and
`EVENT_YEARMONTH` are dropped because they repeat `FATALITY_DATE` or the
event's own date. From the `locations` file, `EPISODE_ID` and `YEARMONTH` are
dropped (they follow from `EVENT_ID`), and `LAT2`/`LON2` are dropped because
they repeat `LATITUDE`/`LONGITUDE` in degrees-minutes form.

## Findings from profiling that the cleaning step must handle

- **Episode narratives that disagree.** 34 episodes have events whose
  `EPISODE_NARRATIVE` differs (one is a shortened or edited version of the
  other). Plan: keep the longest narrative for the episode.
- **Duplicate events.** 365 rows are identical to another row in every column
  except `EVENT_ID` (mostly Thunderstorm Wind and Hail). Plan: treat as
  duplicate reports and keep the lowest `EVENT_ID`, unless a fatality or
  location row points to the other one.
- **Damage.** `DAMAGE_PROPERTY` is missing in 78,203 rows; values are `#K`,
  `#M`, `#B`, or a bare `0` (119 rows). 59% of rows are `0.00K`.
- **Dates.** Every value matches `DD-MON-YY HH:MM:SS`. No event ends before it
  begins.
- **Time zones.** 12 forms: `CST-6`, `EST-5`, `MST-7`, `PST-8`, `AST-4`,
  `HST-10`, `AKST-9`, `SST-11`, `PDT-7`, `EDT-4`, `CDT-5`, and `GST10` (Guam,
  UTC+10, missing its sign).
- **Non-state locations.** 69 distinct `STATE` values: 50 states, DC, 4
  territories, and 14 bodies of water (FIPS 81–95). All are kept and labelled
  with `states.location_type`, so each analysis can choose what to include.
- **Fatalities vs. event counts.** The fatalities file has 4,350 direct
  deaths, but `DEATHS_DIRECT` sums to 4,337. This is reported, not forced to
  match.
- **Fatality age and sex.** 2,261 records have no age and 1,906 have no sex;
  these stay NULL.
- `CZ_TYPE` is never `M` in these years: marine events use `Z`.
- Every fatality and location row links to an event in the details file.
