"""Typed search uses the bundled catalog, without a live provider request."""
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from api import catalog_store, db, tracker


class TypedCatalogSearchTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(db, "DB_PATH", tmp.name + "/tracker.sqlite3"))
        self.c = self.enterContext(TestClient(tracker.app))
        token = self.c.post("/v1/dev/session").json()["access_token"]
        self.c.headers["Authorization"] = "Bearer " + token
        self.product = catalog_store.normalize(
            "Maggi Test Noodles", "Test Brand", "8901234567890",
            catalog_store.OFF_SOURCE, "8901234567890",
            {"kcal": 450, "protein": 10, "carbs": 60, "fat": 12,
             "fiber": None, "sugar": None, "sodium": None}, 40,
        )

    def test_packaged_search_opens_previews_and_logs_without_http(self):
        with patch.object(catalog_store, "search", return_value=[self.product]), \
             patch("httpx.get", side_effect=AssertionError("no live lookup")), \
             patch("httpx.post", side_effect=AssertionError("no live lookup")):
            response = self.c.get("/v1/foods/search", params={"q": "maggi test"})
        self.assertEqual(response.status_code, 200, response.text)
        food = next(f for f in response.json() if f["id"] == self.product["id"])
        self.assertEqual(food["serving_kcal"], 180)
        self.assertEqual(food["group"], "Expanded catalog")
        with patch.object(catalog_store, "get", return_value=self.product):
            opened = self.c.get("/v1/foods/item/" + food["id"])
        self.assertEqual(opened.status_code, 200, opened.text)
        # The record is cached when opened, so a later diary save can use it even
        # if the read-only catalog becomes temporarily unavailable.
        with patch.object(catalog_store, "get", return_value=None):
            preview = self.c.post("/v1/nutrition/preview", json={
                "food_id": food["id"], "grams": 40, "source": "search"})
            saved = self.c.post("/v1/diary", json={
                "id": str(uuid4()), "date": "2026-12-22", "meal": "lunch",
                "food_id": food["id"], "grams": 40, "source": "search"})
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json()["nutrients"]["kcal"], 180)

    def test_home_food_first_and_duplicate_catalog_rows_removed(self):
        duplicate = {**self.product, "id": "ext-i-duplicate", "name": "Idli", "brand": ""}
        with patch.object(catalog_store, "search", return_value=[duplicate, self.product]), \
             patch("httpx.get", side_effect=AssertionError("no live lookup")):
            result = self.c.get("/v1/foods/search", params={"q": "idli"})
        self.assertEqual(result.status_code, 200, result.text)
        ids = [f["id"] for f in result.json()]
        self.assertIn("idli", ids)
        self.assertEqual(ids.count(duplicate["id"]), 0)
        self.assertEqual(ids[-1], self.product["id"])
        self.assertLess(ids.index("idli"), ids.index(self.product["id"]))
