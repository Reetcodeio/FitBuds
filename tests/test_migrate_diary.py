import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from api.food import KEYS, ROOT
from scripts import migrate_diary as m

MAIN = "11111111-1111-4111-8111-111111111111"
OTHER = "22222222-2222-4222-8222-222222222222"
TARGET = "33333333-3333-4333-8333-333333333333"


def entry(i, day, food="banana", kcal=10.0):
    return {
        "id": f"00000000-0000-4000-8000-{i:012d}",
        "date": day,
        "meal": "breakfast",
        "food_id": food,
        "grams": 100,
        "nutrients": {k: kcal for k in KEYS},
        "logged_at": i,
    }


def build_backup(path, photo=False):
    with closing(sqlite3.connect(path)) as db:
        db.executescript((ROOT / "api/schema.sql").read_text().replace("VECTOR_TYPE", "text"))
        db.execute(
            "insert into foods (id,kind,group_name,name,source,source_id,version,updated_at,data) "
            "values ('banana','food','Fruit','Banana','USDA','1','1','2026-12-01','{}')"
        )
        db.execute("insert into off_cache values ('8901',1764633600.123,'{\"name\":\"granola\"}')")
        profile = dict(m.DEFAULT_PROFILE, onboarded=True, diet="non-vegetarian")
        for uid in (MAIN, OTHER):
            db.execute("insert into profiles values (?,?)", (uid, json.dumps(profile)))
        rows = [entry(1, "2026-12-01"), entry(2, "2026-12-01", "off-8901", 5.5), entry(3, "2026-12-02")]
        for e in rows:
            db.execute(
                "insert into diary_entries values (?,?,?,?,?,?,?)",
                (MAIN, e["id"], e["date"], e["meal"], e["food_id"], "h" + e["id"], json.dumps(e)),
            )
        other = entry(9, "2026-12-01", kcal=999.0)
        db.execute(
            "insert into diary_entries values (?,?,?,?,?,?,?)",
            (OTHER, other["id"], other["date"], "lunch", "banana", "h", json.dumps(other)),
        )
        db.execute("insert into weight_logs values (?,?,?)", (MAIN, "2026-12-01", 72.3))
        db.execute("insert into water_logs values (?,?,?)", (MAIN, "2026-12-01", 1500))
        db.execute(
            "insert into scans values (?,?,?,?)",
            (MAIN, "scan-1", '{"matches":[]}', "photos/x.jpg" if photo else None),
        )
        db.commit()


class MigrateDiary(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "backup.sqlite3"
        build_backup(self.path)
        self.source = m.open_backup(self.path)

    def tearDown(self):
        self.source.close()
        self.dir.cleanup()

    def plan(self):
        return m.collect(self.source, MAIN, TARGET)

    def migrate(self, trial, plan, catalog):
        return m.migrate(trial.execute, plan, TARGET, m.food_finder(self.source.execute), catalog)

    def test_default_profile_matches_api(self):
        from api.main import DEFAULT

        self.assertEqual(DEFAULT, m.DEFAULT_PROFILE)

    def test_only_selected_account_is_planned(self):
        plan, catalog = self.plan()
        rows = {t.name: t.rows for t in plan}
        self.assertEqual(len(rows["diary_entries"]), 3)
        self.assertEqual(catalog, ["banana"])
        self.assertEqual([r["barcode"] for r in rows["off_cache"]], ["8901"])
        for t in plan:
            for r in t.rows:
                self.assertNotIn(OTHER, json.dumps(r))
                self.assertNotIn(MAIN, json.dumps(r))
                if not t.shared:
                    self.assertEqual(r["user_id"], TARGET)

    def test_trial_is_exact_and_idempotent(self):
        plan, catalog = self.plan()
        report = m.run_trial(plan, TARGET, catalog, self.source)
        self.assertEqual(report["inserted"]["diary_entries"], 3)
        self.assertEqual(report["days"], 2)
        with closing(m.open_trial()) as trial:
            self.migrate(trial, plan, catalog)
            again = self.migrate(trial, plan, catalog)
            self.assertFalse(any(again["inserted"].values()))
            n = trial.execute("select count(*) from diary_entries").fetchone()[0]
            self.assertEqual(n, 3)

    def test_conflicting_destination_row_stops_before_writing(self):
        plan, catalog = self.plan()
        with closing(m.open_trial()) as trial:
            trial.execute("insert into profiles values (?,?)", (TARGET, json.dumps(m.DEFAULT_PROFILE)))
            trial.execute(
                "insert into diary_entries values (?,?,?,?,?,?,?)",
                (TARGET, "other-entry", "2026-12-03", "lunch", "banana", "h", "{}"),
            )
            with self.assertRaises(m.MigrationError):
                self.migrate(trial, plan, catalog)
            n = trial.execute("select count(*) from diary_entries").fetchone()[0]
            self.assertEqual(n, 1)

    def test_changed_copy_of_same_entry_is_a_conflict(self):
        plan, catalog = self.plan()
        with closing(m.open_trial()) as trial:
            self.migrate(trial, plan, catalog)
            trial.execute("update diary_entries set data=replace(data,'100','150')")
            with self.assertRaises(m.MigrationError):
                self.migrate(trial, plan, catalog)

    def test_pristine_first_sign_in_profile_is_replaced(self):
        plan, catalog = self.plan()
        with closing(m.open_trial()) as trial:
            first_visit = dict(m.DEFAULT_PROFILE, onboarded=True)
            trial.execute("insert into profiles values (?,?)", (TARGET, json.dumps(first_visit)))
            report = self.migrate(trial, plan, catalog)
            self.assertTrue(report["profile_replaced"])
            data = json.loads(trial.execute("select data from profiles").fetchone()[0])
            self.assertEqual(data["diet"], "non-vegetarian")

    def test_edited_destination_profile_is_a_conflict(self):
        plan, catalog = self.plan()
        with closing(m.open_trial()) as trial:
            edited = dict(m.DEFAULT_PROFILE, diet="Jain")
            trial.execute("insert into profiles values (?,?)", (TARGET, json.dumps(edited)))
            with self.assertRaises(m.MigrationError):
                self.migrate(trial, plan, catalog)

    def test_missing_catalog_food_stops(self):
        plan, _ = self.plan()
        with closing(m.open_trial()) as trial:
            with self.assertRaises(m.MigrationError):
                self.migrate(trial, plan, ["banana", "not-seeded"])

    def test_newer_shared_cache_row_is_kept(self):
        plan, catalog = self.plan()
        with closing(m.open_trial()) as trial:
            trial.execute("insert into off_cache values ('8901',1.0,'{\"name\":\"newer\"}')")
            report = self.migrate(trial, plan, catalog)
            self.assertEqual(report["caches_kept"], ["off_cache"])
            data = trial.execute("select data from off_cache").fetchone()[0]
            self.assertIn("newer", data)

    def test_photo_reference_stops(self):
        self.source.close()
        path = Path(self.dir.name) / "photo.sqlite3"
        build_backup(path, photo=True)
        self.source = m.open_backup(path)
        with self.assertRaises(m.MigrationError):
            self.plan()

    def test_unknown_source_account_stops(self):
        with self.assertRaises(m.MigrationError):
            m.collect(self.source, "44444444-4444-4444-8444-444444444444", TARGET)

    def test_postgres_real_precision_is_equal(self):
        self.assertTrue(m.same_value(72.3, m.f32(72.3), "weight_kg"))
        self.assertFalse(m.same_value(72.3, 72.4, "weight_kg"))
        self.assertFalse(m.same_value(None, 0.0, "weight_kg"))
        self.assertTrue(m.same_value("[0.1,0.2]", [m.f32(0.1), m.f32(0.2)], "embedding"))

    def test_plan_checksum_is_stable_and_target_specific(self):
        a = m.digest(self.plan()[0])
        self.assertEqual(a, m.digest(self.plan()[0]))
        other = m.digest(m.collect(self.source, MAIN, "55555555-5555-4555-8555-555555555555")[0])
        self.assertNotEqual(a, other)

    def test_cli_requires_explicit_apply_inputs(self):
        with self.assertRaises(SystemExit):
            m.main([str(self.path), "--source-user", MAIN, "--target", TARGET, "--apply"])
        with self.assertRaises(SystemExit):
            m.main([str(self.path), "--source-user", MAIN, "--target", TARGET,
                    "--target-email", "a@b.c", "--apply"])

    def test_cli_trial_succeeds(self):
        self.assertEqual(m.main([str(self.path), "--source-user", MAIN, "--target", TARGET]), 0)
        self.assertEqual(m.main([str(self.path), "--list-accounts"]), 0)


if __name__ == "__main__":
    unittest.main()
