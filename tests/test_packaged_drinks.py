"""Barcode lookup of packaged drinks that Open Food Facts lists per 100 ml."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

from fastapi.testclient import TestClient

from api import db
from api.main import buckets
from api.tracker import app

DIET_COKE = "8901764061103"
ZERO = ("energy-kcal", "proteins", "carbohydrates", "fat", "sugars")


def reply(product):
    response = Mock(status_code=200)
    response.json.return_value = {"status": 1, "product": product}
    return response


def diet_coke(**changes):
    """Shaped like the source record for this barcode: a name, a 330 ml quantity, a unit of
    ml, and zero values stored only as "_prepared_100g". Categories and time are test data."""
    return {
        "product_name": "Diet Coke",
        "quantity": "330 ml",
        "product_quantity_unit": "ml",
        "categories_tags": ["en:beverages"],
        "last_modified_t": 1760000000,
        "nutriments": {n + "_prepared_100g": 0 for n in ZERO},
        **changes,
    }


class PackagedDrinkTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.enterContext(patch.object(db, "DB_PATH", str(Path(self.tmp.name) / "test.sqlite3")))
        self.enterContext(patch.dict(
            os.environ,
            OFF_LOOKUP="1",
            OFF_USER_AGENT="fitbuds-tests",
            FITBUDS_CATALOG=str(Path(self.tmp.name) / "no-catalog.sqlite3"),
        ))
        buckets.clear()
        self.c = self.enterContext(TestClient(app))
        token = self.c.post("/v1/dev/session").json()["access_token"]
        self.c.headers["Authorization"] = "Bearer " + token

    def scan(self, code, product):
        """One app-style lookup (hydration on) against a catalog that answers with product."""
        with patch("api.packages.httpx.get", return_value=reply(product)) as lookup:
            response = self.c.get(f"/v1/foods/barcode/{code}", params={"hydration": "true"})
        return response, lookup

    def cached(self, code):
        with db.transaction() as conn:
            return conn.one("select 1 as n from off_cache where barcode=?", (code,)) is not None

    def test_diet_coke_resolves_without_inventing_a_weight(self):
        with patch("api.packages.httpx.get", return_value=reply(diet_coke())) as lookup:
            first = self.c.get(f"/v1/foods/barcode/{DIET_COKE}", params={"hydration": "true"})
            second = self.c.get(f"/v1/foods/barcode/{DIET_COKE}", params={"hydration": "true"})
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(lookup.call_count, 1, "the second scan should come from the cache")
        self.assertTrue(lookup.call_args.args[0].endswith(f"/{DIET_COKE}.json"))
        food = first.json()
        # A product, not drinking water, and the same again from the cache.
        self.assertEqual(food["kind"], "product")
        self.assertEqual(second.json()["kind"], "product")
        self.assertEqual(second.json()["version"], food["version"])
        self.assertEqual((food["name"], food["id"], food["barcode"]), ("Diet Coke", "off-" + DIET_COKE, DIET_COKE))
        self.assertIn("Open Food Facts", food["source"])
        # Only what the source states: zero energy and macros. Sodium is not stated, so unknown.
        self.assertEqual([food["per100"][k] for k in ("kcal", "protein", "carbs", "fat", "sugar")], [0] * 5)
        self.assertIsNone(food["per100"]["sodium"])
        self.assertEqual(food["flags"], [])
        # 330 ml is a volume: it is not turned into a serving weight, and the note keeps it.
        self.assertNotIn(330, (food["portion"], food["default_g"]))
        self.assertIn("100 ml", food["basis_note"])
        self.assertIn("330 ml", food["basis_note"])
        self.assertIn("as prepared", food["basis_note"])

    def test_diet_coke_can_be_logged_and_adds_no_water(self):
        food = self.scan(DIET_COKE, diet_coke())[0].json()
        entry = {
            "id": str(uuid4()),
            "date": "2026-12-19",
            "meal": "snacks",
            "food_id": food["id"],
            "grams": food["default_g"],
            "source": "barcode",
        }
        saved = self.c.post("/v1/diary", json=entry)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json()["nutrients"]["kcal"], 0)
        day = self.c.get("/v1/diary", params={"date": entry["date"]}).json()
        self.assertEqual([e["food_id"] for e in day["entries"]], ["off-" + DIET_COKE])
        self.assertEqual(day["water_ml"], 0)

    def test_as_sold_values_and_a_quantity_without_a_unit_field(self):
        sold = diet_coke(nutriments={n + "_100g": 0 for n in ZERO})
        food = self.scan("9520000000011", sold)[0].json()
        self.assertEqual((food["kind"], food["per100"]["kcal"]), ("product", 0))
        self.assertNotIn("as prepared", food["basis_note"])
        # The unit field is absent: the "330 ml" quantity still marks it as a drink.
        bare = diet_coke()
        del bare["product_quantity_unit"]
        response = self.scan("9520000000028", bare)[0]
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["name"], "Diet Coke")

    def test_true_water_is_still_water_but_prepared_sugar_is_not(self):
        spring = {"product_name": "Spring water", "categories_tags": ["en:waters"], "quantity": "500 ml",
                  "product_quantity_unit": "ml", "last_modified_t": 1}
        for nutriments in ({}, {"energy-kcal_prepared_100g": 0, "sugars_prepared_100g": 0}):
            with self.subTest(nutriments=nutriments):
                response = self.scan("9520000000035", {**spring, "nutriments": nutriments})[0]
                self.assertEqual(response.json()["kind"], "water")
        sweet = self.scan("9520000000042", {**spring, "nutriments": {"sugars_prepared_100g": 9}})[0]
        self.assertEqual(sweet.status_code, 422, sweet.text)
        self.assertFalse(self.cached("9520000000042"))

    def test_drinks_without_enough_data_fall_back_to_the_label(self):
        base = {"product_name": "Cola", "quantity": "330 ml", "product_quantity_unit": "ml", "last_modified_t": 1}
        weight = "gram weight"
        cases = (
            ("energy as sold, no gram weight", {"energy-kcal_100g": 42, "carbohydrates_100g": 10.6}, weight),
            ("energy as prepared, no gram weight", {"energy-kcal_prepared_100g": 42}, weight),
            ("zero energy but sugar listed", {"energy-kcal_prepared_100g": 0, "sugars_prepared_100g": 10}, weight),
            ("zero energy but carbohydrate listed", {"energy-kcal_100g": 0, "carbohydrates_100g": 9}, weight),
            ("sugar listed, no energy", {"sugars_prepared_100g": 10}, "no energy value"),
            ("no nutrition at all", {}, "no energy value"),
        )
        for i, (label, nutriments, message) in enumerate(cases):
            code = f"9520000001{i:03d}"
            with self.subTest(label):
                response, lookup = self.scan(code, {**base, "nutriments": nutriments})
                lookup.assert_called_once()
                self.assertEqual(response.status_code, 422, response.text)
                self.assertIn(message, response.json()["detail"])
                self.assertFalse(self.cached(code))
        # The fallback works: the person enters grams per serving from the package label.
        code = "9520000000059"
        self.scan(code, {**base, "nutriments": {"energy-kcal_100g": 42}})
        saved = self.c.put(f"/v1/foods/barcode/{code}", json={
            "name": "Cola", "serving": 340, "unit": "g", "nutrients": {"kcal": 143},
        })
        self.assertEqual(saved.status_code, 200, saved.text)
        with patch("api.packages.httpx.get") as lookup:
            found = self.c.get(f"/v1/foods/barcode/{code}", params={"hydration": "true"})
        lookup.assert_not_called()
        self.assertEqual(found.json()["id"], "label-" + code)

    def test_products_listed_in_grams_are_unchanged(self):
        # Values stated only "as prepared" describe the made-up food, not 100 g of the pack.
        mix = {"product_name": "Drink powder", "quantity": "200 g", "product_quantity_unit": "g",
               "last_modified_t": 1, "nutriments": {"energy-kcal_prepared_100g": 0}}
        response = self.scan("9520000000066", mix)[0]
        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(response.json()["detail"], "Enter energy from the label.")
        self.assertFalse(self.cached("9520000000066"))
        # An ordinary gram product still resolves with its stated serving.
        snack = {"product_name": "Biscuit", "serving_quantity": 30, "serving_quantity_unit": "g",
                 "last_modified_t": 1, "nutriments": {"energy-kcal_100g": 450}}
        food = self.scan("9520000000073", snack)[0].json()
        self.assertEqual((food["per100"]["kcal"], food["default_g"]), (450, 30))
        self.assertNotIn("basis_note", food)


if __name__ == "__main__":
    unittest.main()
