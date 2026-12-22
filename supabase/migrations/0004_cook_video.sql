-- Cooking-video limits, retries and clean-up. Apply before deploying the server that uses it.
-- It only adds four empty tables and can be applied again. To undo it, first go back to a server
-- that doesn't use them, then: DROP TABLE tracker.cook_days, tracker.cook_analyses,
-- tracker.cook_spend, tracker.cook_uploads;
BEGIN;
-- Linking to profiles waits for running diary changes, and new ones wait behind it. If that takes
-- longer than this, it stops and changes nothing. Then apply it again at a quieter moment.
SET LOCAL lock_timeout='5s';
SET LOCAL search_path=tracker,public;
CREATE TABLE IF NOT EXISTS cook_days (user_id text NOT NULL REFERENCES profiles ON DELETE CASCADE, day text NOT NULL, analyses integer NOT NULL CHECK(analyses>=0), seconds integer NOT NULL CHECK(seconds>=0), PRIMARY KEY(user_id,day));
CREATE TABLE IF NOT EXISTS cook_analyses (user_id text NOT NULL REFERENCES profiles ON DELETE CASCADE, id text NOT NULL, state text NOT NULL CHECK(state IN ('running','done','failed')), created bigint NOT NULL, data text NOT NULL, PRIMARY KEY(user_id,id));
CREATE TABLE IF NOT EXISTS cook_spend (day text PRIMARY KEY, micros bigint NOT NULL CHECK(micros>=0));
CREATE TABLE IF NOT EXISTS cook_uploads (remote text NOT NULL, provider text NOT NULL, created bigint NOT NULL, attempts integer NOT NULL, PRIMARY KEY(provider,remote));
-- Private to each account.
ALTER TABLE cook_days ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS api_access ON cook_days;
CREATE POLICY api_access ON cook_days TO tracker_api USING (user_id=nullif(current_setting('tracker.uid',true),'')) WITH CHECK (user_id=nullif(current_setting('tracker.uid',true),''));
GRANT SELECT,INSERT,UPDATE,DELETE ON cook_days TO tracker_api;
ALTER TABLE cook_analyses ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS api_access ON cook_analyses;
CREATE POLICY api_access ON cook_analyses TO tracker_api USING (user_id=nullif(current_setting('tracker.uid',true),'')) WITH CHECK (user_id=nullif(current_setting('tracker.uid',true),''));
GRANT SELECT,INSERT,UPDATE,DELETE ON cook_analyses TO tracker_api;
-- One total for the whole app, and copies to delete at a provider. Neither names an account.
ALTER TABLE cook_spend ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS server_access ON cook_spend;
CREATE POLICY server_access ON cook_spend TO tracker_api USING(true) WITH CHECK(true);
GRANT SELECT,INSERT,UPDATE ON cook_spend TO tracker_api;
ALTER TABLE cook_uploads ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS server_access ON cook_uploads;
CREATE POLICY server_access ON cook_uploads TO tracker_api USING(true) WITH CHECK(true);
GRANT SELECT,INSERT,UPDATE,DELETE ON cook_uploads TO tracker_api;
COMMIT;
