-- Voice entries with AI: limits, retries and the day's money. Apply after 0004 and before deploying
-- the server that uses it. It only adds three empty tables and can be applied again. To undo it,
-- first go back to a server that doesn't use them, then:
-- DROP TABLE tracker.voice_days, tracker.voice_requests, tracker.voice_spend;
BEGIN;
-- Stops and changes nothing if the diary is busy for longer than this. Then apply it again.
SET LOCAL lock_timeout='5s';
SET LOCAL search_path=tracker,public;
CREATE TABLE IF NOT EXISTS voice_days (user_id text NOT NULL REFERENCES profiles ON DELETE CASCADE, day text NOT NULL, clips integer NOT NULL CHECK(clips>=0), seconds integer NOT NULL CHECK(seconds>=0), reads integer NOT NULL CHECK(reads>=0), PRIMARY KEY(user_id,day));
CREATE TABLE IF NOT EXISTS voice_requests (user_id text NOT NULL REFERENCES profiles ON DELETE CASCADE, id text NOT NULL, kind text NOT NULL CHECK(kind IN ('hear','read')), state text NOT NULL CHECK(state IN ('running','done','failed','saved')), created bigint NOT NULL, digest text NOT NULL, data text NOT NULL, PRIMARY KEY(user_id,id));
CREATE TABLE IF NOT EXISTS voice_spend (day text PRIMARY KEY, micros bigint NOT NULL CHECK(micros>=0));
-- Private to each account.
ALTER TABLE voice_days ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS api_access ON voice_days;
CREATE POLICY api_access ON voice_days TO tracker_api USING (user_id=nullif(current_setting('tracker.uid',true),'')) WITH CHECK (user_id=nullif(current_setting('tracker.uid',true),''));
GRANT SELECT,INSERT,UPDATE,DELETE ON voice_days TO tracker_api;
ALTER TABLE voice_requests ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS api_access ON voice_requests;
CREATE POLICY api_access ON voice_requests TO tracker_api USING (user_id=nullif(current_setting('tracker.uid',true),'')) WITH CHECK (user_id=nullif(current_setting('tracker.uid',true),''));
GRANT SELECT,INSERT,UPDATE,DELETE ON voice_requests TO tracker_api;
-- One total for the whole app. It names no account.
ALTER TABLE voice_spend ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS server_access ON voice_spend;
CREATE POLICY server_access ON voice_spend TO tracker_api USING(true) WITH CHECK(true);
GRANT SELECT,INSERT,UPDATE ON voice_spend TO tracker_api;
COMMIT;
