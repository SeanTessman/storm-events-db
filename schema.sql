-- Normalized SQLite schema for NOAA Storm Events data, 2021-2025.

PRAGMA foreign_keys = ON;

DROP TABLE IF EXISTS event_locations;
DROP TABLE IF EXISTS fatalities;
DROP TABLE IF EXISTS tornadoes;
DROP TABLE IF EXISTS events;
DROP TABLE IF EXISTS episodes;
DROP TABLE IF EXISTS event_types;
DROP TABLE IF EXISTS states;
DROP TABLE IF EXISTS source_files;

-- ---------------------------------------------------------------------------
-- Lookup tables
-- ---------------------------------------------------------------------------

-- One row per value of STATE in the raw data: the 50 states, DC, territories,
-- and bodies of water (marine zones). location_type lets queries keep or drop
-- non-state locations; census_region is used for the regional analysis.
CREATE TABLE states (
    state_fips     INTEGER PRIMARY KEY,
    state_name     TEXT    NOT NULL UNIQUE,
    state_abbr     TEXT,                                   
    location_type  TEXT    NOT NULL
                   CHECK (location_type IN ('State', 'District', 'Territory', 'Water')),
    census_region  TEXT
                   CHECK (census_region IN ('Northeast', 'Midwest', 'South', 'West'))
                                                           
);


CREATE TABLE event_types (
    event_type_id   INTEGER PRIMARY KEY,
    event_type      TEXT    NOT NULL UNIQUE,
    nws_designator  TEXT    NOT NULL CHECK (nws_designator IN ('C', 'Z', 'M')),
    category        TEXT    NOT NULL
);

-- ---------------------------------------------------------------------------
-- Core tables
-- ---------------------------------------------------------------------------

-- Every event shares these values.
CREATE TABLE episodes (
    episode_id         INTEGER PRIMARY KEY,
    state_fips         INTEGER NOT NULL REFERENCES states (state_fips),
    wfo                TEXT    NOT NULL,                  
    episode_narrative  TEXT
);

-- One weather event in one county or forecast area.
CREATE TABLE events (
    event_id           INTEGER PRIMARY KEY,
    episode_id         INTEGER NOT NULL REFERENCES episodes (episode_id),
    event_type_id      INTEGER NOT NULL REFERENCES event_types (event_type_id),

    cz_type            TEXT    NOT NULL CHECK (cz_type IN ('C', 'Z', 'M')),
    cz_fips            INTEGER NOT NULL,
    cz_name            TEXT    NOT NULL,

    begin_datetime     TEXT    NOT NULL,                  
    end_datetime       TEXT    NOT NULL,
    utc_offset_hours   INTEGER NOT NULL,                   -- from CZ_TIMEZONE in the raw data
    begin_datetime_utc TEXT    NOT NULL,
    end_datetime_utc   TEXT    NOT NULL,

    injuries_direct    INTEGER NOT NULL DEFAULT 0 CHECK (injuries_direct   >= 0),
    injuries_indirect  INTEGER NOT NULL DEFAULT 0 CHECK (injuries_indirect >= 0),
    deaths_direct      INTEGER NOT NULL DEFAULT 0 CHECK (deaths_direct     >= 0),
    deaths_indirect    INTEGER NOT NULL DEFAULT 0 CHECK (deaths_indirect   >= 0),

    damage_property    REAL    CHECK (damage_property >= 0), -- US dollars
    damage_crops       REAL    CHECK (damage_crops    >= 0),

    source             TEXT,                               
    magnitude          REAL,                               -- knots (wind) or inches (hail)
    magnitude_type     TEXT    CHECK (magnitude_type IN ('EG', 'ES', 'MG', 'MS')),
    flood_cause        TEXT,
    hurricane_category INTEGER CHECK (hurricane_category BETWEEN 1 AND 5),

    begin_range        REAL,
    begin_azimuth      TEXT,
    begin_location     TEXT,
    end_range          REAL,
    end_azimuth        TEXT,
    end_location       TEXT,
    begin_lat          REAL    CHECK (begin_lat BETWEEN -90  AND 90),
    begin_lon          REAL    CHECK (begin_lon BETWEEN -180 AND 180),
    end_lat            REAL    CHECK (end_lat   BETWEEN -90  AND 90),
    end_lon            REAL    CHECK (end_lon   BETWEEN -180 AND 180),

    event_narrative    TEXT,

    CHECK (end_datetime >= begin_datetime)
);

-- Tornado-only attributes
-- instead of in the events table avoids a lot of NULLs for non-tornado events.
CREATE TABLE tornadoes (
    event_id           INTEGER PRIMARY KEY REFERENCES events (event_id),
    ef_scale           TEXT    NOT NULL
                       CHECK (ef_scale IN ('EF0', 'EF1', 'EF2', 'EF3', 'EF4', 'EF5', 'EFU')),
    length_miles       REAL    CHECK (length_miles >= 0),
    width_yards        REAL    CHECK (width_yards  >= 0),
    other_wfo          TEXT,                               -- set when the tornado crossed
    other_cz_state     TEXT,                               -- into another's area
    other_cz_fips      INTEGER,                            -- or another county
    other_cz_name      TEXT
);

-- One row per person killed or injured in an event. 
--The fatality_type column distinguishes between direct and indirect fatalities.
CREATE TABLE fatalities (
    fatality_id        INTEGER PRIMARY KEY,
    event_id           INTEGER NOT NULL REFERENCES events (event_id),
    fatality_type      TEXT    NOT NULL CHECK (fatality_type IN ('D', 'I')),
    fatality_date      TEXT,                               
    age                INTEGER CHECK (age BETWEEN 0 AND 120), -- NULL = not reported
    sex                TEXT    CHECK (sex IN ('M', 'F')),     -- NULL = not reported
    location           TEXT                                
);

-- Zero or more latitude/longitude points per event to describe the path of a tornado or the area of a hail/wind/flood event.
CREATE TABLE event_locations (
    event_id           INTEGER NOT NULL REFERENCES events (event_id),
    location_index     INTEGER NOT NULL,
    range_miles        REAL,
    azimuth            TEXT,
    location           TEXT,
    latitude           REAL    NOT NULL CHECK (latitude  BETWEEN -90  AND 90),
    longitude          REAL    NOT NULL CHECK (longitude BETWEEN -180 AND 180),
    PRIMARY KEY (event_id, location_index)
);

-- ---------------------------------------------------------------------------
-- Provenance: which NOAA file versions were loaded
-- ---------------------------------------------------------------------------
CREATE TABLE source_files (
    file_name      TEXT    PRIMARY KEY,
    file_type      TEXT    NOT NULL CHECK (file_type IN ('details', 'fatalities', 'locations')),
    data_year      INTEGER NOT NULL,
    creation_date  TEXT    NOT NULL,                       
    sha256         TEXT    NOT NULL,
    rows_in_file   INTEGER NOT NULL
);
