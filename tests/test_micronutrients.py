"""Vitamins and minerals: right amounts at any weight, and never a guess passed off as a fact."""
import csv
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from api import db
from api import micronutrients as m
from api.food import CAT, ING, ROOT
from api.main import buckets
from api.tracker import app

DAY = "2026-12-20"


class DataTest(unittest.TestCase):
    def test_every_ingredient_and_food_has_usda_values(self):
        self.assertEqual(set(m.SOURCE), set(ING))
        for key, row in m.SOURCE.items():
            self.assertIn(row["fdc_id"], m.DATA["foods"], key)
            self.assertTrue(not row["code"] or row["code"] in m.DATA["retention"], key)
        for f in CAT.values():
            self.assertIsNotNone(m.amounts(f, 100), f["id"])

    def test_cooking_exceptions_name_real_dishes_and_ingredients(self):
        for dish in m.RAW_DISHES | m.UNSALTED:
            self.assertIn(dish, CAT)
        for table in (m.RAW_IN, m.COOKED_GARNISH):
            for dish, keys in table.items():
                self.assertLessEqual(keys, CAT[dish]["ingredients"].keys(), dish)

    def test_no_dish_says_more_survived_than_went_in(self):
        for f in CAT.values():
            if f["kind"] != "dish":
                continue
            raw = m.mix([(g, m.ingredient(k, False)) for k, g in f["ingredients"].items()], f["yield_g"], 100)
            for n, (v, _) in m.amounts(f, 100).items():
                self.assertLessEqual(v, raw[n][0] + 1e-9, (f["id"], n))

    def test_staples_are_the_unfortified_ones(self):
        self.assertLess(m.amounts(CAT["plain-rice"], 100)["folate"][0], 5)  # 97 if fortified
        self.assertLess(m.amounts(CAT["plain-rice"], 100)["iron"][0], 0.3)  # 1.2 if fortified
        self.assertLess(m.ingredient("milk", False)["vit_d"], 0.2)  # 1.3 if fortified


class PageTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(db, "DB_PATH", str(Path(tmp.name) / "test.sqlite3")))
        buckets.clear()
        self.c = self.enterContext(TestClient(app))
        token = self.c.post("/v1/dev/session").json()["access_token"]
        self.c.headers["Authorization"] = "Bearer " + token

    def call(self, method, path, body=None):
        r = self.c.request(method, "/v1" + path, json=body)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def body(self, **kw):
        return dict(age=30, sex="male", height=175, weight=80, activity="moderate", goal="maintain") | kw

    def log(self, food, grams, **kw):
        return self.call("POST", "/diary", dict(id=str(uuid.uuid4()), date=DAY, meal="lunch", food_id=food,
                                                grams=grams, source="search") | kw)

    def items(self, page=None):
        page = page or self.call("GET", "/micronutrients?date=" + DAY)
        return {i["id"]: i for g in page["groups"] for i in g["items"]}

    def preview(self, food, grams, **kw):
        return self.items(self.call("POST", "/micronutrients/preview",
                                    dict(food_id=food, grams=grams, source="weighed") | kw))

    def test_hand_worked_dal(self):
        """150 g of dal tadka, added up by hand from the USDA tables."""
        # iron: cooked toor 245 g x 1.11, tomato 70 x 0.27, onion 30 x 0.21, oil 0, cumin 2 x 66.36, salt 1 x 0.33
        iron = (245 * 1.11 + 70 * 0.27 + 30 * 0.21 + 2 * 66.36 + 1 * 0.33) / 450 * 150 / 100
        # vitamin C: only tomato (95% kept), onion (75% kept) and cumin have any
        vit_c = (70 * 13.7 * 0.95 + 30 * 7.4 * 0.75 + 2 * 7.7) / 450 * 150 / 100
        got = self.preview("yellow-dal", 150)
        self.assertAlmostEqual(got["iron"]["amount"], iron, 3)
        self.assertAlmostEqual(got["vit_c"]["amount"], vit_c, 3)

    def test_amounts_follow_the_weight_typed(self):
        for food in ("yellow-dal", "banana-fruit", "palak-paneer", "sr-167512"):
            one = self.preview(food, 100)
            for grams in (0.5, 37.3, 250, 1234.5):
                for n, v in self.preview(food, grams).items():
                    self.assertAlmostEqual(v["amount"], one[n]["amount"] * grams / 100, delta=0.02 * grams / 100 + 0.002,
                                           msg=(food, grams, n))

    def test_the_day_is_the_sum_of_its_portions(self):
        meals = [("yellow-dal", 187.5), ("roti", 92), ("banana-fruit", 118), ("chai", 150)]
        parts = [self.preview(*x) for x in meals]
        for x in meals:
            self.log(*x)
        page = self.call("GET", "/micronutrients?date=" + DAY)
        self.assertEqual((page["foods"], page["counted"]), (4, 4))
        for n, v in self.items(page).items():
            self.assertAlmostEqual(v["amount"], sum(p[n]["amount"] for p in parts), 2, n)
            self.assertEqual(v["complete"], all(p[n]["complete"] for p in parts), n)

    def test_foods_that_list_nothing_make_the_total_a_minimum(self):
        self.log("banana-fruit", 118)
        self.assertTrue(self.items()["iron"]["complete"])
        self.call("POST", "/diary/quick", dict(id=str(uuid.uuid4()), date=DAY, meal="dinner", kcal=500))
        page = self.call("GET", "/micronutrients?date=" + DAY)
        got = self.items(page)
        self.assertEqual((page["foods"], page["counted"]), (2, 1))
        self.assertTrue(all(not v["complete"] for v in got.values()))
        self.assertAlmostEqual(got["iron"]["amount"], 0.26 * 1.18, 3)

    def test_quick_add_does_not_claim_zero_fibre(self):
        self.call("POST", "/diary/quick", dict(id=str(uuid.uuid4()), date=DAY, meal="dinner", kcal=500))
        t = self.call("GET", "/diary?date=" + DAY)["totals"]
        self.assertEqual((t["kcal"], t["protein"]), (500, 0))
        self.assertEqual([t[k] for k in ("fiber", "sugar", "sodium")], [None] * 3)

    def test_sodium_is_a_minimum_when_the_recipe_leaves_out_salt(self):
        self.assertFalse(self.preview("rajma", 150)["sodium"]["complete"])
        self.assertTrue(self.preview("yellow-dal", 150)["sodium"]["complete"])
        self.assertTrue(self.preview("roti", 40)["sodium"]["complete"])

    def test_daily_amounts_fit_the_person(self):
        def iron():
            return self.preview("roti", 80)["iron"]["daily"]

        self.assertEqual(iron(), 29)  # Nothing set yet: the higher of the two.
        self.call("PUT", "/profile", {"body": self.body()})
        self.assertEqual(iron(), 19)
        self.call("PUT", "/profile", {"body": self.body(sex="female")})
        self.assertEqual(iron(), 29)
        self.call("PUT", "/profile", {"body": self.body(age=15)})
        self.assertIsNone(iron())  # Children's needs differ by age.

    def test_oil_changes_vitamins_the_way_it_changes_calories(self):
        less, more = (self.preview("aloo-gobi", 200, oil=o) for o in ("less", "more"))
        self.assertLess(less["vit_e"]["amount"], more["vit_e"]["amount"])
        self.assertGreater(less["vit_c"]["amount"], more["vit_c"]["amount"])

    def test_own_recipe_by_cooked_weight(self):
        lines = [{"ingredient": "spinach", "grams": 200}, {"ingredient": "water", "grams": 300}]
        with patch.object(m.main, "getfood", return_value={
            "id": "cook-x", "kind": "cook", "yield_g": 400, "lines": lines}):
            values, listed = m.portion(None, dict(food_id="cook-x", grams=100, oil="normal", milk=True,
                                                  sugar=True, nutrients={"fiber": 1, "sodium": 1}))
        self.assertTrue(listed)
        self.assertAlmostEqual(values["vit_c"][0], 200 * 28.1 / 100 * 0.70 / 400 * 100)
        self.assertAlmostEqual(values["iron"][0], 200 * 2.71 / 100 / 400 * 100)

    def test_retention_table_is_tab_separated_and_complete(self):
        with (ROOT / "data/cooking-retention.tsv").open() as fh:
            self.assertTrue(all(r["fdc_id"].isdigit() for r in csv.DictReader(fh, delimiter="\t")))


if __name__ == "__main__":
    unittest.main()
