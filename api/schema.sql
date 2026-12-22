CREATE TABLE IF NOT EXISTS foods (
 id text PRIMARY KEY, kind text NOT NULL, group_name text NOT NULL, name text NOT NULL,
 source text NOT NULL, source_id text NOT NULL, version text NOT NULL, updated_at text NOT NULL,
 kcal real, protein real, carbs real, fat real, fiber real, sugar real, sodium real,
 extra_nutrients text NOT NULL DEFAULT '{}', default_portion_g real, barcode text UNIQUE,
 data text NOT NULL
);
CREATE TABLE IF NOT EXISTS food_names (food_id text REFERENCES foods(id) ON DELETE CASCADE, language text, name text, PRIMARY KEY(food_id,name));
CREATE TABLE IF NOT EXISTS food_portions (food_id text REFERENCES foods(id) ON DELETE CASCADE,label text,grams real NOT NULL CHECK(grams>0),PRIMARY KEY(food_id,label));
CREATE TABLE IF NOT EXISTS dish_ingredients (dish_id text REFERENCES foods(id),ingredient_id text REFERENCES foods(id),grams real NOT NULL CHECK(grams>0), variant text NOT NULL, PRIMARY KEY(dish_id,ingredient_id,variant));
CREATE TABLE IF NOT EXISTS profiles (user_id text PRIMARY KEY, data text NOT NULL);
CREATE TABLE IF NOT EXISTS user_portions (user_id text REFERENCES profiles ON DELETE CASCADE,label text,grams real NOT NULL CHECK(grams>0),PRIMARY KEY(user_id,label));
CREATE TABLE IF NOT EXISTS diary_entries (user_id text REFERENCES profiles ON DELETE CASCADE,id text NOT NULL,date text NOT NULL,meal text NOT NULL,food_id text NOT NULL,request_hash text NOT NULL,data text NOT NULL,PRIMARY KEY(user_id,id));
CREATE INDEX IF NOT EXISTS diary_day ON diary_entries(user_id,date);
CREATE TABLE IF NOT EXISTS saved_meals (user_id text REFERENCES profiles ON DELETE CASCADE,id text,name text NOT NULL,PRIMARY KEY(user_id,id));
CREATE TABLE IF NOT EXISTS saved_meal_items (user_id text,id text,position integer,data text NOT NULL,PRIMARY KEY(user_id,id,position),FOREIGN KEY(user_id,id) REFERENCES saved_meals(user_id,id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS favorites (user_id text REFERENCES profiles ON DELETE CASCADE,food_id text,PRIMARY KEY(user_id,food_id));
CREATE TABLE IF NOT EXISTS cooks (user_id text REFERENCES profiles ON DELETE CASCADE,id text,data text NOT NULL,PRIMARY KEY(user_id,id));
CREATE TABLE IF NOT EXISTS labels (user_id text REFERENCES profiles ON DELETE CASCADE,barcode text,data text NOT NULL,PRIMARY KEY(user_id,barcode));
CREATE TABLE IF NOT EXISTS scans (user_id text REFERENCES profiles ON DELETE CASCADE,id text,data text NOT NULL,photo_ref text,PRIMARY KEY(user_id,id));
CREATE TABLE IF NOT EXISTS fingerprints (user_id text REFERENCES profiles ON DELETE CASCADE,id text,food_id text,model_version text NOT NULL,embedding VECTOR_TYPE NOT NULL,PRIMARY KEY(user_id,id));
CREATE TABLE IF NOT EXISTS weight_logs (user_id text REFERENCES profiles ON DELETE CASCADE,date text,weight_kg real NOT NULL CHECK(weight_kg>0),PRIMARY KEY(user_id,date));
CREATE TABLE IF NOT EXISTS exercise_entries (user_id text REFERENCES profiles ON DELETE CASCADE,id text,date text NOT NULL,data text NOT NULL,PRIMARY KEY(user_id,id));
CREATE INDEX IF NOT EXISTS exercise_day ON exercise_entries(user_id,date);
CREATE TABLE IF NOT EXISTS water_logs (user_id text REFERENCES profiles ON DELETE CASCADE,date text,ml integer NOT NULL CHECK(ml>=0),PRIMARY KEY(user_id,date));
CREATE TABLE IF NOT EXISTS model_versions (version text PRIMARY KEY,kind text NOT NULL,status text NOT NULL,results text NOT NULL,created_at text NOT NULL);
CREATE TABLE IF NOT EXISTS model_classes (version text REFERENCES model_versions,class_index integer,name text NOT NULL,food_id text REFERENCES foods,default_portion real,PRIMARY KEY(version,class_index));
CREATE TABLE IF NOT EXISTS off_cache (barcode text PRIMARY KEY, fetched_at real NOT NULL, data text NOT NULL);
CREATE TABLE IF NOT EXISTS deletion_requests (user_id text PRIMARY KEY);
CREATE TABLE IF NOT EXISTS water_additions (user_id text REFERENCES profiles ON DELETE CASCADE, id text NOT NULL, date text NOT NULL, ml integer NOT NULL CHECK (ml > 0), PRIMARY KEY(user_id,id));
CREATE TABLE IF NOT EXISTS addon_records (user_id text REFERENCES profiles ON DELETE CASCADE, kind text NOT NULL, id text NOT NULL, day text NOT NULL, data text NOT NULL, PRIMARY KEY(user_id,kind,id));
CREATE INDEX IF NOT EXISTS addon_day ON addon_records(user_id,kind,day);
CREATE TABLE IF NOT EXISTS health_daily (user_id text REFERENCES profiles ON DELETE CASCADE, provider text NOT NULL, day text NOT NULL, steps integer, active_kcal real, PRIMARY KEY(user_id,provider,day));
CREATE TABLE IF NOT EXISTS health_secrets (user_id text REFERENCES profiles ON DELETE CASCADE, provider text NOT NULL, secret text NOT NULL, PRIMARY KEY(user_id,provider));
CREATE TABLE IF NOT EXISTS app_tokens (hash text PRIMARY KEY, user_id text NOT NULL REFERENCES profiles ON DELETE CASCADE, purpose text NOT NULL, expires bigint NOT NULL, data text NOT NULL);
CREATE TABLE IF NOT EXISTS catalog_cache (id text PRIMARY KEY, data text NOT NULL);
CREATE TABLE IF NOT EXISTS cook_days (user_id text NOT NULL REFERENCES profiles ON DELETE CASCADE, day text NOT NULL, analyses integer NOT NULL CHECK(analyses>=0), seconds integer NOT NULL CHECK(seconds>=0), PRIMARY KEY(user_id,day));
CREATE TABLE IF NOT EXISTS cook_analyses (user_id text NOT NULL REFERENCES profiles ON DELETE CASCADE, id text NOT NULL, state text NOT NULL CHECK(state IN ('running','done','failed')), created bigint NOT NULL, data text NOT NULL, PRIMARY KEY(user_id,id));
CREATE TABLE IF NOT EXISTS cook_spend (day text PRIMARY KEY, micros bigint NOT NULL CHECK(micros>=0));
CREATE TABLE IF NOT EXISTS cook_uploads (remote text NOT NULL, provider text NOT NULL, created bigint NOT NULL, attempts integer NOT NULL, PRIMARY KEY(provider,remote));
CREATE TABLE IF NOT EXISTS voice_days (user_id text NOT NULL REFERENCES profiles ON DELETE CASCADE, day text NOT NULL, clips integer NOT NULL CHECK(clips>=0), seconds integer NOT NULL CHECK(seconds>=0), reads integer NOT NULL CHECK(reads>=0), PRIMARY KEY(user_id,day));
CREATE TABLE IF NOT EXISTS voice_requests (user_id text NOT NULL REFERENCES profiles ON DELETE CASCADE, id text NOT NULL, kind text NOT NULL CHECK(kind IN ('hear','read')), state text NOT NULL CHECK(state IN ('running','done','failed','saved')), created bigint NOT NULL, digest text NOT NULL, data text NOT NULL, PRIMARY KEY(user_id,id));
CREATE TABLE IF NOT EXISTS voice_spend (day text PRIMARY KEY, micros bigint NOT NULL CHECK(micros>=0));
CREATE TABLE IF NOT EXISTS app_access (user_id text PRIMARY KEY REFERENCES profiles ON DELETE CASCADE, tier text NOT NULL, expires bigint);
