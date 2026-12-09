"""Everyday foods (USDA reference values) and the healthy, drink and street-food recipes."""

import json
import math
import unittest
from unittest.mock import patch

from api import db, main
from api.food import CAT, EVERYDAY, ROOT, flags, nutrients, per100
from tests import test_api

BODY = test_api.BODY

USDA = {
    f["fdc_id"]: f for f in json.loads((ROOT / "data/usda-sr-legacy.json").read_text())["foods"]
}
NEW = [
    row.split("\t", 1)[0]
    for row in (ROOT / "data/recipes-everyday.tsv").read_text().splitlines()[1:]
]


class EverydayDataTest(unittest.TestCase):
    def test_values_are_copied_from_usda(self):
        self.assertEqual(len(EVERYDAY["foods"]), 100)
        for f in EVERYDAY["foods"]:
            with self.subTest(f["id"]):
                self.assertEqual(f["per100"], USDA[f["fdc_id"]]["per100"])
                self.assertEqual(f["usda_name"], USDA[f["fdc_id"]]["name"])
                self.assertEqual(CAT[f["id"]]["kind"], "food")
                self.assertGreater(f["portion"], 0)
                self.assertTrue(f["hindi"] and f["portion_basis"])
                if "egg" in f["allergens"]:
                    self.assertNotEqual(f["diet"], "vegetarian")

    def test_every_food_has_complete_finite_energy(self):
        for key in [f["id"] for f in EVERYDAY["foods"]] + NEW:
            with self.subTest(key):
                vals = per100(CAT[key])
                for n in ("kcal", "protein", "carbs", "fat"):
                    self.assertTrue(math.isfinite(vals[n]))
                if CAT[key]["kind"] == "dish":
                    self.assertEqual(flags(vals), [])

    def test_recipe_diet_jain_and_allergens(self):
        expect = {
            "besan-ladoo": ("vegetarian", True, ["milk", "tree nut"]),
            "vada-pav": ("vegetarian", False, ["milk", "mustard", "wheat"]),
            "bhel-puri": ("vegetarian", False, ["peanut"]),
            "chicken-tikka": ("non-vegetarian", False, ["milk"]),
            "tawa-fish": ("non-vegetarian", False, ["fish"]),
            "egg-white-bhurji": ("eggetarian", False, ["egg"]),
            "sprouts-chaat": ("vegetarian", False, []),
            "roasted-makhana": ("vegetarian", True, ["milk"]),
            "jowar-roti": ("vegetarian", True, []),
        }
        for key, (diet, jain, allergens) in expect.items():
            f = CAT[key]
            self.assertEqual(
                (f["diet"], f["jain"], f["allergens"]), (diet, jain, allergens), key
            )
        self.assertIn("(sattu)", CAT["sattu-sharbat"]["notes"])
        self.assertIn("pav", CAT["vada-pav"]["notes"])

    def test_every_recipe_is_in_the_review_register(self):
        rows = (ROOT / "data/recipe-review.csv").read_text().splitlines()[1:]
        ids = [r.split(",", 1)[0] for r in rows]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(set(ids), {k for k, f in CAT.items() if f["kind"] == "dish"})

    def test_portion_math_for_a_can(self):
        can = CAT["red-bull"]
        vals = nutrients(can, can["portion"])
        self.assertAlmostEqual(
            vals["kcal"], round(can["per100"]["kcal"] * can["portion"] / 100, 4)
        )


class EverydayApiTest(unittest.TestCase):
    setUp = test_api.KitchenTest.setUp
    session, login, entry = (
        test_api.KitchenTest.session,
        test_api.KitchenTest.login,
        test_api.KitchenTest.entry,
    )
    get, post, put = (
        test_api.KitchenTest.get,
        test_api.KitchenTest.post,
        test_api.KitchenTest.put,
    )

    def test_search_finds_drinks_and_street_food(self):
        for q, key in [
            ("red bull", "red-bull"),
            ("golgappa", "pani-puri"),
            ("sattu", "sattu-sharbat"),
            ("makhana", "makhana"),
            ("nariyal pani", "coconut-water"),
        ]:
            ids = [f["id"] for f in self.get("foods/search?q=" + q).json()]
            self.assertIn(key, ids[:3], q)
        groups = self.get("groups").json()
        for g in ("Fruits", "Energy and sports drinks", "Healthy home", "Street food"):
            self.assertIn(g, groups)

    def test_preview_and_diary_use_usda_values(self):
        r = self.post("nutrition/preview", {"food_id": "apple", "grams": 182}).json()
        self.assertEqual(r["basis"], "USDA reference")
        self.assertEqual(r["source_id"], "171688")
        self.assertAlmostEqual(r["nutrients"]["kcal"], 52 * 1.82, places=3)
        self.assertEqual(
            self.post("diary", self.entry(food_id="apple", grams=182)).status_code, 200
        )
        self.assertEqual(self.get("foods/item/apple").json()["default_g"], 182)
        oil = self.post("nutrition/preview", {"food_id": "apple", "grams": 182, "oil": "more"})
        self.assertEqual(oil.status_code, 422)

    def test_ideas_only_suggest_recipes(self):
        self.put("profile", {"body": BODY})
        items = self.get("suggestions?date=2026-11-29&minutes=240").json()["items"]
        self.assertTrue(items)
        self.assertEqual({f["kind"] for f in items}, {"dish"})

    def test_production_shows_usda_foods_but_hides_unreviewed_recipes(self):
        with db.transaction() as conn, patch.object(main.store, "MODE", "production"):
            items = main.foods((conn, "nobody", {}))
            self.assertEqual(len([f for f in items if f["kind"] == "food"]), 100)
            self.assertFalse(
                [
                    f
                    for f in items
                    if f["review"] != "dietitian reviewed" and f["kind"] == "dish"
                ]
            )
            self.assertEqual(main.getfood((conn, "nobody", {}), "red-bull")["kind"], "food")
            self.assertIsNone(
                conn.one("select * from food_portions where food_id='apple' and label='ladle'")
            )
