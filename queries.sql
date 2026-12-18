-- Project : STAT 3205 Final Project Query File
-- Sean Tessman


-- name: q1_harm_by_event_type
-- Question: Which event types caused the most deaths, injuries, and reported property + crop damage in 2021-2025?
-- (JOIN, GROUP BY)
SELECT  t.event_type,
        t.category,
        COUNT(*)                                             AS n_events,
        SUM(e.deaths_direct + e.deaths_indirect)             AS deaths,
        SUM(e.injuries_direct + e.injuries_indirect)         AS injuries,
        ROUND(SUM(COALESCE(e.damage_property, 0)
                + COALESCE(e.damage_crops, 0)) / 1e6, 1)     AS damage_musd
FROM    events e
JOIN    event_types t ON t.event_type_id = e.event_type_id
GROUP BY t.event_type, t.category
ORDER BY deaths DESC
LIMIT 15;


-- name: q2_harm_by_category_year
-- Question: How did deaths and reported damage for each broad event category change from year to year?
-- (JOIN, GROUP BY)
SELECT  CAST(strftime('%Y', e.begin_datetime) AS INTEGER)    AS year,
        t.category,
        COUNT(*)                                             AS n_events,
        SUM(e.deaths_direct + e.deaths_indirect)             AS deaths,
        ROUND(SUM(COALESCE(e.damage_property, 0)
                + COALESCE(e.damage_crops, 0)) / 1e6, 1)     AS damage_musd
FROM    events e
JOIN    event_types t ON t.event_type_id = e.event_type_id
GROUP BY year, t.category
ORDER BY year, deaths DESC;


-- name: q3_events_by_month_region
-- Question: How do event counts vary by month, and does the seasonal pattern differ between the four Census regions?
-- (3-table JOIN, GROUP BY)
SELECT  s.census_region,
        CAST(strftime('%m', e.begin_datetime) AS INTEGER)    AS month,
        COUNT(*)                                             AS n_events
FROM    events   e
JOIN    episodes p ON p.episode_id = e.episode_id
JOIN    states   s ON s.state_fips = p.state_fips
WHERE   s.census_region IS NOT NULL
GROUP BY s.census_region, month
ORDER BY s.census_region, month;


-- name: q4_tornadoes_by_state
-- Question: Which U.S. states had the most tornadoes, and how many of those were rated EF2 or stronger?
-- (4-table JOIN, GROUP BY)
SELECT  s.state_name,
        s.state_abbr,
        COUNT(*)                                             AS tornadoes,
        SUM(tr.ef_scale IN ('EF2', 'EF3', 'EF4', 'EF5'))     AS ef2_plus,
        ROUND(AVG(tr.length_miles), 2)                       AS avg_length_miles
FROM    tornadoes tr
JOIN    events    e ON e.event_id   = tr.event_id
JOIN    episodes  p ON p.episode_id = e.episode_id
JOIN    states    s ON s.state_fips = p.state_fips
WHERE   s.location_type IN ('State', 'District')
GROUP BY s.state_name, s.state_abbr
ORDER BY tornadoes DESC
LIMIT 15;


-- name: q5_ef_scale_by_year
-- Question: How are tornadoes distributed across the EF scale, and is the mix similar each year?
-- (JOIN, GROUP BY)
SELECT  CAST(strftime('%Y', e.begin_datetime) AS INTEGER)    AS year,
        tr.ef_scale,
        COUNT(*)                                             AS tornadoes
FROM    tornadoes tr
JOIN    events    e ON e.event_id = tr.event_id
GROUP BY year, tr.ef_scale
ORDER BY year, tr.ef_scale;


-- name: q6_states_above_avg_tornadoes
-- Question: Which U.S. states had more tornadoes than the average state?
SELECT  s.state_name,
        COUNT(*) AS tornadoes
FROM    tornadoes tr
JOIN    events    e ON e.event_id   = tr.event_id
JOIN    episodes  p ON p.episode_id = e.episode_id
JOIN    states    s ON s.state_fips = p.state_fips
WHERE   s.location_type IN ('State', 'District')
GROUP BY s.state_name
HAVING  COUNT(*) > (
        SELECT AVG(n) FROM (
            SELECT COUNT(*) AS n
            FROM   tornadoes tr2
            JOIN   events    e2 ON e2.event_id   = tr2.event_id
            JOIN   episodes  p2 ON p2.episode_id = e2.episode_id
            JOIN   states    s2 ON s2.state_fips = p2.state_fips
            WHERE  s2.location_type IN ('State', 'District')
            GROUP BY s2.state_name))
ORDER BY tornadoes DESC;


-- name: q7_costliest_events
-- Question: Which single events had the largest reported property damage, and where and when did they happen?
SELECT  e.event_id,
        t.event_type,
        s.state_name,
        e.cz_name,
        date(e.begin_datetime)                    AS begin_date,
        ROUND(e.damage_property / 1e6, 1)         AS property_damage_musd
FROM    events e
JOIN    event_types t ON t.event_type_id = e.event_type_id
JOIN    episodes    p ON p.episode_id    = e.episode_id
JOIN    states      s ON s.state_fips    = p.state_fips
WHERE   e.damage_property >= (
        SELECT damage_property FROM events
        WHERE  damage_property IS NOT NULL
        ORDER BY damage_property DESC
        LIMIT 1 OFFSET (SELECT COUNT(damage_property) / 1000 FROM events))
ORDER BY e.damage_property DESC
LIMIT 10;


-- name: q8_fatality_location_by_category
-- Question: Where were people when they died (at home, in a vehicle, in water, ...), and how does that depend on the kind of event?
-- (JOIN, GROUP BY)
SELECT  t.category,
        f.location,
        COUNT(*) AS fatalities
FROM    fatalities  f
JOIN    events      e ON e.event_id      = f.event_id
JOIN    event_types t ON t.event_type_id = e.event_type_id
GROUP BY t.category, f.location
ORDER BY t.category, fatalities DESC;


-- name: q9_damage_reporting_rate
-- Question: For each year, what share of events has a property-damage estimate at all?
-- (GROUP BY)
SELECT  CAST(strftime('%Y', begin_datetime) AS INTEGER)      AS year,
        COUNT(*)                                             AS n_events,
        COUNT(damage_property)                               AS with_estimate,
        ROUND(100.0 * COUNT(damage_property) / COUNT(*), 1)  AS pct_with_estimate
FROM    events
GROUP BY year
ORDER BY year;
