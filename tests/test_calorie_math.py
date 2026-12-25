"""Calorie totals against sums worked out separately, in exact arithmetic."""
import json
import tempfile
import unittest
import uuid
from fractions import Fraction as F
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from api import db
from api.food import CAT, KEYS, ROOT, nutrients
from api.main import buckets
from api.tracker import app

DAY = "2026-12-20"
BODY = dict(age=30, sex="male", height=175, weight=80, activity="moderate", goal="maintain")
ING = json.loads((ROOT / "data/ingredients.json").read_text())["ingredients"]


def expected(food, grams, oil="normal"):
    """What the recipe's own ingredient list adds up to."""
    share = {"less": F(-1, 2), "normal": F(0), "more": F(1, 2)}[oil]
    if food["kind"] == "food":
        return {k: None if v is None else F(str(v)) * F(str(grams)) / 100 for k, v in food["per100"].items()}
    weights = {k: F(str(v)) for k, v in food["ingredients"].items()}
    cooked = F(str(food["yield_g"]))
    for k in ("oil", "butter"):
        if k in weights:
            cooked += weights[k] * share
            weights[k] += weights[k] * share
    out = {}
    for n in KEYS:
        per100 = [(w, ING[k]["per100"][n]) for k, w in weights.items()]
        out[n] = (
            None
            if any(v is None for _, v in per100)
            else sum(w * F(str(v)) for w, v in per100) / cooked * F(str(grams)) / 100
        )
    return out


class CalorieMathTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(db, "DB_PATH", str(Path(tmp.name) / "test.sqlite3")))
        buckets.clear()
        self.c = self.enterContext(TestClient(app))
        token = self.c.post("/v1/dev/session").json()["access_token"]
        self.c.headers["Authorization"] = "Bearer " + token

    def call(self, method, path, **body):
        r = self.c.request(method, "/v1" + path, json=body or None)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def log(self, food, grams, **extra):
        return self.call("POST", "/diary", id=str(uuid.uuid4()), date=DAY, meal="lunch",
                         food_id=food, grams=grams, source="search", **extra)

    def quick(self, kcal):
        return self.call("POST", "/diary/quick", id=str(uuid.uuid4()), date=DAY, meal="lunch", kcal=kcal)

    def close(self, got, want, places):
        self.assertEqual(got is None, want is None)
        if want is not None:
            self.assertAlmostEqual(got, float(want), places)

    def test_every_food_matches_its_ingredients(self):
        for food in CAT.values():
            for oil in ("less", "normal", "more") if food["oil"] else ("normal",):
                got = nutrients(food, 137.5, oil)
                for n, want in expected(food, 137.5, oil).items():
                    with self.subTest(food=food["id"], oil=oil, nutrient=n):
                        self.close(got[n], want, 3)

    def test_day_total_is_the_sum_of_its_foods(self):
        logged = [("yellow-dal", 200, "more"), ("roti", 120, "normal"), ("banana-fruit", 118, "normal")]
        for food, grams, oil in logged:
            self.log(food, grams, oil=oil)
        parts = [expected(CAT[f], g, o) for f, g, o in logged]
        totals = self.call("GET", "/diary?date=" + DAY)["totals"]
        for n in KEYS:
            vals = [p[n] for p in parts]
            self.close(totals[n], None if None in vals else sum(vals), 2)

    def ideas(self):
        return self.call("GET", "/suggestions?minutes=240&date=" + DAY)["items"]

    def test_meal_ideas_use_the_calories_left_that_today_shows(self):
        self.call("PUT", "/profile", body=BODY)
        self.call("POST", "/exercise", id=str(uuid.uuid4()), date=DAY, name="Run", minutes=40, kcal=400)
        self.quick(2600)
        day = self.call("GET", "/diary?date=" + DAY)
        left = day["day_goals"]["kcal"] + day["exercise_kcal"] - day["totals"]["kcal"]
        self.assertEqual(left, 511)
        biggest = max(f["nutrients"]["kcal"] for f in self.ideas())
        self.assertGreater(biggest, 300)
        self.assertLessEqual(biggest, 1.1 * left)

    def test_meal_ideas_follow_a_goal_set_for_one_day(self):
        self.call("PUT", "/profile", body=BODY)
        self.call("PUT", "/addons/goals/" + DAY, kcal=2000)
        self.quick(1900)
        self.assertLessEqual(max(f["nutrients"]["kcal"] for f in self.ideas()), 110)


if __name__ == "__main__":
    unittest.main()
