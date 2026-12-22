"""The hosted tables and the local ones must not drift apart."""

import re
import sqlite3
import unittest

from api.food import ROOT

HOSTED = (ROOT / "supabase/migrations/0004_cook_video.sql").read_text()
LOCAL = (ROOT / "api/schema.sql").read_text()
TABLES = ("cook_days", "cook_analyses", "cook_spend", "cook_uploads")


def table(sql, name):
    found = re.findall(rf"^CREATE TABLE IF NOT EXISTS {name} .*;$", sql, re.M)
    return found[0] if len(found) == 1 else found


class CookMigrationTest(unittest.TestCase):
    def test_hosted_and_local_tables_are_the_same(self):
        for name in TABLES:
            self.assertEqual(table(HOSTED, name), table(LOCAL, name), name)

    def test_every_table_is_closed_until_a_policy_opens_it(self):
        for name in TABLES:
            self.assertIn(f"ALTER TABLE {name} ENABLE ROW LEVEL SECURITY;", HOSTED)
        for name in ("cook_days", "cook_analyses"):
            policy = re.search(rf"CREATE POLICY \w+ ON {name} .*;", HOSTED)[0]
            self.assertEqual(policy.count("user_id=nullif(current_setting('tracker.uid',true),'')"), 2)

    def test_it_gives_up_instead_of_holding_the_diary_back(self):
        self.assertIn("SET LOCAL lock_timeout=", HOSTED.split("CREATE TABLE")[0])

    def test_counts_and_money_cannot_go_below_zero(self):
        con = sqlite3.connect(":memory:")
        con.execute("create table profiles (user_id text primary key)")
        con.execute("insert into profiles values ('a')")
        for name in TABLES:
            con.execute(table(LOCAL, name))
        for bad in (
            "insert into cook_days values ('a','2026-12-22',-1,0)",
            "insert into cook_days values ('a','2026-12-22',0,-1)",
            "insert into cook_spend values ('2026-12-22',-1)",
        ):
            with self.assertRaises(sqlite3.IntegrityError, msg=bad):
                con.execute(bad)


if __name__ == "__main__":
    unittest.main()
