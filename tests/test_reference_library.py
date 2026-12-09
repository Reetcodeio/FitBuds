"""Regressions at the v9 diary, searchable reference library, and serving boundary."""

import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from api import db, main, reference_library, tracker


class LibraryTest(unittest.TestCase):
    def test_production_can_edit_owned_saved_recipe(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(db, "DB_PATH", tmp + "/tracker.db"),
            TestClient(tracker.app) as client,
        ):
            session = client.post("/v1/dev/session").json()
            other = client.post("/v1/dev/session").json()
            client.headers["Authorization"] = "Bearer " + session["access_token"]
            entry = dict(
                id=str(uuid4()), date="2026-12-02", meal="lunch", food_id="kachori", grams=60
            )
            before = client.post("/v1/diary", json=entry).json()
            item = "/v1/foods/item/" + entry["food_id"]
            record = "/v1/diary/" + entry["id"]
            lookup = {"diary_entry_id": entry["id"]}
            edit = {"food_id": entry["food_id"], "grams": 90, **lookup}
            other_headers = {"Authorization": "Bearer " + other["access_token"]}
            with patch.object(db, "MODE", "production"):
                self.assertEqual(client.get(item).status_code, 404)
                self.assertEqual(client.get(item, params=lookup).status_code, 200)
                self.assertEqual(
                    client.get(item, params=lookup, headers=other_headers).status_code, 404
                )
                self.assertEqual(
                    client.post("/v1/nutrition/preview", json=edit, headers=other_headers).status_code,
                    404,
                )
                self.assertEqual(
                    client.patch(record, json=dict(entry, grams=90), headers=other_headers).status_code,
                    404,
                )
                self.assertEqual(
                    client.post("/v1/diary", json=dict(entry, id=str(uuid4()))).status_code, 404
                )
                self.assertEqual(
                    client.patch(record, json=dict(entry, food_id="avocado-toast")).status_code, 404
                )
                preview = client.post("/v1/nutrition/preview", json=edit)
                preview.raise_for_status()
                saved = client.patch(record, json=dict(entry, grams=90))
                saved.raise_for_status()
                self.assertEqual(saved.json()["nutrients"], preview.json()["nutrients"])
                self.assertEqual(saved.json()["logged_at"], before["logged_at"])
                self.assertEqual(client.get(record).json()["grams"], 90)

    def test_upgrade_search_log_and_reopen(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(db, "DB_PATH", tmp + "/tracker.db"),
        ):
            with TestClient(main.app) as old:
                session = old.post("/v1/dev/session").json()
                old.headers["Authorization"] = "Bearer " + session["access_token"]
                date = "2026-11-30"
                entry = dict(
                    id=str(uuid4()), date=date, meal="lunch", food_id="kachori", grams=60
                )
                old.post("/v1/diary", json=entry).raise_for_status()
                before = old.get("/v1/diary", params={"date": date}).json()
            with TestClient(tracker.app, headers=old.headers) as new:
                reference_library.seed()
                self.assertEqual(new.get("/v1/diary", params={"date": date}).json(), before)
                categories = new.get("/v1/library/categories").json()
                self.assertEqual(
                    sum(v["count"] for v in categories), len(reference_library.snapshot())
                )
                for q, expected in [
                    ("broccoli raw", "sr-170379"),
                    ("quinoa cooked", "quinoa-cooked"),
                    ("sushi", "vegetable-sushi-bowl"),
                    ("avocado toast", "avocado-toast"),
                ]:
                    foods = new.get("/v1/foods/search", params={"q": q}).json()
                    self.assertIn(expected, [f["id"] for f in foods[:4]])
                f = new.get("/v1/foods/item/sr-170379").json()
                self.assertEqual(f["per100"]["kcal"], 34)
                self.assertIsNone(f["allergens"])
                body = dict(entry, id=str(uuid4()), food_id=f["id"], grams=200)
                logged = new.post("/v1/diary", json=body).json()
                self.assertEqual(logged["nutrients"]["kcal"], 68)
                self.assertEqual(new.post("/v1/diary", json=body).json()["id"], body["id"])
                self.assertEqual(
                    new.get("/v1/diary/" + body["id"]).json()["source_id"], "170379"
                )
                history = new.get("/v1/foods/search").json()
                self.assertTrue(any(v["id"] == f["id"] and v["recent"] for v in history))
                with patch.object(db, "MODE", "production"):
                    matches = new.get("/v1/foods/search", params={"q": "broccoli raw"}).json()
                    self.assertIn(f["id"], [v["id"] for v in matches])
                    self.assertFalse(
                        any(
                            v["kind"] == "dish" and v["review"] != "dietitian reviewed"
                            for v in matches
                        )
                    )
                anon = TestClient(tracker.app)
                self.assertEqual(anon.get("/v1/library/categories").status_code, 401)
                first, second = [
                    new.get(
                        "/v1/library/foods",
                        params={"category": "Vegetables and Vegetable Products", "offset": n},
                    ).json()
                    for n in (0, 30)
                ]
                self.assertEqual(len(first["items"]), 30)
                self.assertFalse(
                    {v["id"] for v in first["items"]} & {v["id"] for v in second["items"]}
                )

    def test_all_source_records_have_one_browse_id(self):
        from api.food import CAT

        rows = reference_library.snapshot()
        ids = [reference_library.for_browse(row)["id"] for row in rows]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(k in CAT or k.startswith("sr-") for k in ids))
        self.assertEqual(CAT["shrimp-pad-thai"]["allergens"], ["egg", "peanut", "shellfish"])
        self.assertEqual(CAT["mushroom-gyoza"]["allergens"], ["sesame", "wheat"])
