-- indexes.sql for project 

-- Lookups and summaries by event type, within a date range
CREATE INDEX IF NOT EXISTS idx_events_type_begin ON events (event_type_id, begin_datetime);

-- Joining events to their episode
CREATE INDEX IF NOT EXISTS idx_events_episode    ON events (episode_id);

-- Finding the episodes in a given state 
CREATE INDEX IF NOT EXISTS idx_episodes_state    ON episodes (state_fips);

-- Joining fatalities to their event (q8).
CREATE INDEX IF NOT EXISTS idx_fatalities_event  ON fatalities (event_id);
