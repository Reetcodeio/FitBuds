"""MyFitnessPal-style diary tools: quick add, My foods, copy meal, exercise and water."""

import unittest
from uuid import uuid4

from tests import test_api

DAY, NEXT = "2026-11-29", "2026-11-30"


class LogbookTest(unittest.TestCase):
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

    def quick(self, **kw):
        return self.post(
            "diary/quick", {"id": str(uuid4()), "date": DAY, "meal": "snacks", **kw}
        )

    def test_quick_add_counts_only_what_was_entered(self):
        r = self.quick(kcal=250, name="Office samosa")
        self.assertEqual(r.status_code, 200, r.text)
        e = r.json()
        self.assertEqual(
            (e["name"], e["basis"], e["nutrients"]["kcal"]), ("Office samosa", "Quick add", 250)
        )
        self.assertEqual(e["nutrients"]["protein"], 0)
        # Macros alone give the energy.
        self.assertEqual(
            self.quick(protein=20, carbs=30, fat=10).json()["nutrients"]["kcal"], 290
        )
        self.assertEqual(self.quick().status_code, 422)
        d = self.get("diary?date=" + DAY).json()
        self.assertEqual(d["totals"]["kcal"], 540)
        # Quick adds never show up as foods to search for.
        self.assertFalse(
            [f for f in self.get("foods/search?q=quick").json() if f["kind"] == "quick"]
        )

    def test_quick_add_is_idempotent_and_editable(self):
        body = {"id": str(uuid4()), "date": DAY, "meal": "lunch", "kcal": 400}
        self.assertEqual(self.post("diary/quick", body).status_code, 200)
        self.assertEqual(self.post("diary/quick", body).status_code, 200)
        self.assertEqual(self.post("diary/quick", {**body, "kcal": 500}).status_code, 409)
        r = self.put("diary/quick/" + body["id"], {**body, "kcal": 500})
        self.assertEqual(r.json()["nutrients"]["kcal"], 500)
        self.assertEqual(len(self.get("diary?date=" + DAY).json()["entries"]), 1)
        other = str(uuid4())
        self.assertEqual(
            self.put("diary/quick/" + other, {**body, "id": other}).status_code, 404
        )

    def test_my_foods(self):
        fid = str(uuid4())
        body = {
            "id": fid,
            "name": "Masala buttermilk",
            "brand": "Dairy",
            "serving_label": "1 pack",
            "serving_g": 200,
            "nutrients": {"kcal": 30, "protein": 1.6, "carbs": 2.4, "fat": 1.6},
        }
        f = self.post("foods/mine", body).json()
        self.assertEqual(
            (f["serving_kcal"], f["default_g"], f["serving_label"]), (30, 200, "1 pack")
        )
        self.assertEqual(
            [x["name"] for x in self.get("foods/mine").json()], ["Masala buttermilk"]
        )
        self.assertEqual(self.get("foods/search?q=buttermilk").json()[0]["id"], f["id"])
        p = self.post("nutrition/preview", {"food_id": f["id"], "grams": 100}).json()
        self.assertEqual((p["basis"], p["nutrients"]["kcal"]), ("Your food", 15))
        self.assertEqual(
            self.post("foods/mine", {**body, "nutrients": {"kcal": 5000}}).status_code, 422
        )
        self.assertEqual(self.post("foods/mine", {**body, "name": "  "}).status_code, 422)
        self.post("diary", self.entry(food_id=f["id"], grams=200))
        self.assertEqual(self.c.delete("/v1/foods/mine/" + f["id"]).status_code, 200)
        self.assertEqual(self.get("foods/mine").json(), [])
        # An old entry can still be reopened after the food is removed from the list.
        self.assertEqual(self.get("foods/item/" + f["id"]).status_code, 200)

    def test_copy_meal(self):
        self.post("diary", self.entry(date=DAY, meal="breakfast", food_id="poha", grams=150))
        self.post("diary", self.entry(date=DAY, meal="breakfast", food_id="chai", grams=150))
        body = {"id": str(uuid4()), "from_date": DAY, "to_date": NEXT, "meal": "breakfast"}
        self.assertEqual(len(self.post("diary/copy", body).json()), 2)
        self.assertEqual(len(self.post("diary/copy", body).json()), 2)
        d = self.get("diary?date=" + NEXT).json()["entries"]
        self.assertEqual([e["food_id"] for e in d], ["poha", "chai"])
        self.assertEqual({e["source"] for e in d}, {"copy"})
        r = self.post("diary/copy", {**body, "id": str(uuid4()), "meal": "dinner"})
        self.assertEqual(r.status_code, 404)

    def test_exercise_and_water(self):
        x = {"id": str(uuid4()), "date": DAY, "name": "Brisk walk", "minutes": 30, "kcal": 150}
        self.assertEqual(self.post("exercise", x).status_code, 200)
        self.assertEqual(self.post("exercise", x).status_code, 200)
        self.assertEqual(self.post("exercise", {**x, "kcal": 200}).status_code, 409)
        self.assertEqual(
            self.post("exercise", {**x, "id": str(uuid4()), "name": " "}).status_code, 422
        )
        self.assertEqual(self.put("water", {"date": DAY, "ml": 750}).json()["water_ml"], 750)
        d = self.get("diary?date=" + DAY).json()
        self.assertEqual((d["exercise_kcal"], d["water_ml"], len(d["exercise"])), (150, 750, 1))
        self.assertEqual(self.c.delete("/v1/exercise/" + x["id"]).status_code, 200)
        self.assertEqual(self.get("diary?date=" + DAY).json()["exercise_kcal"], 0)
        self.assertEqual(self.put("water", {"date": DAY, "ml": -1}).status_code, 422)

    def test_other_accounts_cannot_touch_these(self):
        x = {"id": str(uuid4()), "date": DAY, "name": "Yoga", "minutes": 20, "kcal": 60}
        self.post("exercise", x)
        q = self.quick(kcal=100).json()
        self.login(self.session())
        self.assertEqual(self.c.delete("/v1/exercise/" + x["id"]).status_code, 404)
        self.assertEqual(self.get("foods/item/" + q["food_id"]).status_code, 404)
        self.assertEqual(self.get("diary?date=" + DAY).json()["exercise"], [])

    def test_entries_keep_logging_order(self):
        for food in ("roti", "yellow-dal", "plain-rice"):
            self.post("diary", self.entry(food_id=food))
        ids = [e["food_id"] for e in self.get("diary?date=2026-11-29").json()["entries"]]
        self.assertEqual(ids, ["roti", "yellow-dal", "plain-rice"])
