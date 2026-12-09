BEGIN;
SET LOCAL search_path = tracker, public;
CREATE TABLE IF NOT EXISTS water_additions (user_id text REFERENCES profiles ON DELETE CASCADE, id text NOT NULL, date text NOT NULL, ml integer NOT NULL CHECK (ml > 0), PRIMARY KEY(user_id,id));
ALTER TABLE water_additions ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS api_access ON water_additions;
CREATE POLICY api_access ON water_additions TO tracker_api USING (user_id = nullif(current_setting('tracker.uid', true), '')) WITH CHECK (user_id = nullif(current_setting('tracker.uid', true), ''));
GRANT SELECT, INSERT ON water_additions TO tracker_api;
COMMIT;
