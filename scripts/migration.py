"""Regenerate the first PostgreSQL migration from the shared schema."""

from api.food import ROOT

schema = (ROOT / "api/schema.sql").read_text().replace("VECTOR_TYPE", "extensions.vector(128)")
personal = [
    "profiles",
    "user_portions",
    "diary_entries",
    "saved_meals",
    "saved_meal_items",
    "favorites",
    "labels",
    "scans",
    "fingerprints",
    "weight_logs",
    "cooks",
    "exercise_entries",
    "water_logs",
    "deletion_requests",
]
catalog = [
    "foods",
    "food_names",
    "food_portions",
    "dish_ingredients",
    "model_classes",
    "model_versions",
]
sql = [
    "BEGIN;",
    "CREATE SCHEMA IF NOT EXISTS extensions;",
    "CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions;",
    "CREATE SCHEMA IF NOT EXISTS tracker;",
    "REVOKE ALL ON SCHEMA tracker FROM public,anon,authenticated;",
    "SET LOCAL search_path=tracker,public,extensions;",
    schema,
    "DO $$ BEGIN CREATE ROLE tracker_api NOLOGIN NOBYPASSRLS; EXCEPTION WHEN duplicate_object THEN NULL; END $$;",
    "GRANT tracker_api TO postgres;",
    "GRANT USAGE ON SCHEMA tracker, extensions TO tracker_api;",
]
for table in personal + catalog:
    sql += [
        f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;",
        f"DROP POLICY IF EXISTS api_access ON {table};",
    ]
    if table in personal:
        # User context can be set only by trusted server DB sessions. No client role has privileges.
        condition = "user_id = nullif(current_setting('tracker.uid',true),'')"
        sql += [
            f"CREATE POLICY api_access ON {table} TO tracker_api USING ({condition}) WITH CHECK ({condition});",
            f"GRANT SELECT,INSERT,UPDATE,DELETE ON {table} TO tracker_api;",
        ]
    else:
        sql += [
            f"CREATE POLICY api_access ON {table} FOR SELECT TO tracker_api USING (true);",
            f"GRANT SELECT ON {table} TO tracker_api;",
        ]
sql += [
    "ALTER TABLE off_cache ENABLE ROW LEVEL SECURITY; DROP POLICY IF EXISTS api_cache ON off_cache; CREATE POLICY api_cache ON off_cache TO tracker_api USING (true) WITH CHECK (true); GRANT SELECT,INSERT,UPDATE ON off_cache TO tracker_api;",
    "INSERT INTO storage.buckets(id,name,public) VALUES ('shared-food','shared-food',false) ON CONFLICT(id) DO UPDATE SET public=false;",
    "COMMIT;",
]
(ROOT / "supabase/migrations/0001_tracker.sql").write_text("\n".join(sql) + "\n")
