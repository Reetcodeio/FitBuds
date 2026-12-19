"""Functional checks for the r7 catalog, confirmed diary writes and connected services."""

import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest.mock import Mock, patch
from uuid import uuid4

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from PIL import Image
from api import catalog_store as catalog, db, health_links, tracker
from scripts.food_catalog import build
from tests.test_peach_scanner import png, sign

DAY = "2026-12-02"
UPC = "01633636543505"


def uid():
    return str(uuid4())


def reply(payload):
    r = Mock()
    r.json.return_value = payload
    return r


class FeedTests(unittest.TestCase):
    def test_sources_share_gtin_and_preserve_unknowns(self):
        off = {
            "product_name": "Test oats",
            "code": UPC[1:],
            "nutriments": {"energy-kcal_100g": 380, "sodium_100g": 0.35},
        }
        fdc = {
            "description": "Test oats",
            "fdcId": 123,
            "gtinUpc": UPC,
            "foodNutrients": [{"nutrientId": 1008, "value": 380}],
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, row in [("one", off), ("two", fdc)]:
                (root / name).write_text(json.dumps(row))
            index = root / "index.sqlite3"
            receipt = build(index, [("off", root / "one"), ("usda", root / "two")])
            self.assertEqual((receipt["indexed"], receipt["duplicates"]), (1, 1))
            with patch.dict(os.environ, {"FITBUDS_CATALOG": str(index)}):
                food = catalog.search("oat")[0]
                self.assertEqual(food["barcode"], UPC)
                self.assertEqual(food["per100"]["sodium"], 350)
                self.assertIsNone(food["per100"]["protein"])
                (root / "bad").write_text("{")
                with self.assertRaises(ValueError):
                    build(index, [("off", root / "bad")])
                self.assertEqual(catalog.get(food["id"]), food)
        self.assertIsNone(catalog.from_off({**off, "quantity": "250 ml"}))


class DiaryAddonTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        dbpatch = patch.object(db, "DB_PATH", str(Path(self.tmp.name) / "diary.sqlite"))
        dbpatch.start()
        self.addCleanup(dbpatch.stop)
        env = patch.dict(os.environ, {"OFF_LOOKUP": "0"})
        env.start()
        self.addCleanup(env.stop)
        ctx = TestClient(tracker.app)
        self.client = ctx.__enter__()
        self.addCleanup(ctx.__exit__, None, None, None)
        self.session = self.call("POST", "/dev/session")
        self.client.headers["Authorization"] = "Bearer " + self.session["access_token"]
        self.call("GET", "/profile")

    def call(self, method, path, body=None, **kwargs):
        r = self.client.request(method, "/v1" + path, json=body, **kwargs)
        self.assertLess(r.status_code, 300, r.text[:450])
        return r.json()

    def entry(self, food="banana-fruit", grams=100):
        return dict(id=uid(), date=DAY, meal="lunch", food_id=food, grams=grams)

    def diary(self):
        return self.call("GET", "/diary?date=" + DAY)

    def test_shipped_usda_barcode_portion_and_reopen(self):
        f = self.call("GET", "/foods/barcode/" + UPC)
        self.assertEqual(f["source"], catalog.USDA_SOURCE)
        self.assertEqual(f["per100"]["kcal"], 500)
        portion = self.call("POST", "/nutrition/preview", {"food_id": f["id"], "grams": 28})
        self.assertEqual(portion["nutrients"]["kcal"], 140)
        e = self.entry(f["id"], 28)
        self.call("POST", "/diary", e)
        self.assertEqual(self.call("GET", "/diary/" + e["id"])["source_id"], "1106281")
        first = self.call("GET", "/catalog/items?limit=2")
        second = self.call("GET", "/catalog/items?limit=2&after=" + first["next"])
        self.assertTrue(
            {r["id"] for r in first["items"]}.isdisjoint(r["id"] for r in second["items"])
        )

    def test_device_voice_confirmation_and_atomic_retry(self):
        options = self.call("POST", "/capture/device", {"labels": ["banana"]})["items"][0][
            "options"
        ]
        self.assertIn("banana-fruit", [f["id"] for f in options])
        groups = self.call("POST", "/capture/voice", {"text": "150 g banana and 80 g apple"})[
            "items"
        ]
        self.assertEqual([g["grams"] for g in groups], [150, 80])
        self.assertFalse(self.diary()["entries"])
        rows = [self.entry(g["options"][0]["id"], g["grams"]) for g in groups]
        bad = self.entry("food-that-is-absent")
        self.assertEqual(
            self.client.post("/v1/capture/log", json={"entries": [rows[0], bad]}).status_code,
            404,
        )
        self.assertFalse(self.diary()["entries"])
        for _ in range(2):
            self.call("POST", "/capture/log", {"entries": rows})
        self.assertEqual(len(self.diary()["entries"]), 2)

    def test_photo_real_local_ocr(self):
        if not shutil.which("tesseract") and sys.platform != "darwin":
            self.skipTest("local OCR unavailable")
        p = self.client.post(
            "/v1/capture/photo",
            files={"photo": ("plate.png", png(sign("BANANA")), "image/png")},
        )
        self.assertEqual(p.status_code, 200, p.text)
        ids = {f["id"] for g in p.json()["items"] for f in g["options"]}
        self.assertIn("banana-fruit", ids)
        self.assertFalse(self.diary()["entries"])

    def test_photo_contract_and_premium_entitlement(self):
        image = io.BytesIO()
        Image.new("RGB", (80, 80), "yellow").save(image, "PNG")
        file = {"photo": ("plate.png", image.getvalue(), "image/png")}
        self.call("PUT", "/profile", {"share_photos": True})
        provider = reply(
            {"candidates": [{"content": {"parts": [{"text": '["banana","apple"]'}]}}]}
        )
        with (
            patch.dict(
                os.environ, {"GEMINI_API_KEY": "test", "FITBUDS_PHOTO_MODEL": "test-model"}
            ),
            patch("api.meal_capture.httpx.post", return_value=provider) as send,
        ):
            r = self.client.post("/v1/capture/photo", files=file, data={"allow_cloud": "true"})
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(len(r.json()["items"]), 2)
            blob = send.call_args.kwargs["json"]["contents"][0]["parts"][1]["inline_data"]
            self.assertEqual(blob["mime_type"], "image/jpeg")
            self.assertFalse(self.diary()["entries"])
        with db.transaction() as conn:
            conn.sql(
                "insert into app_access values (?,?,?)", (self.session["user_id"], "free", None)
            )
        self.assertEqual(
            self.client.post("/v1/capture/device", json={"labels": ["banana"]}).status_code, 403
        )

    def test_daily_health_source_retry_and_manual_adjustment(self):
        for source, kcal in [("apple", 150), ("android", 130), ("android", 135)]:
            self.call(
                "PUT",
                "/health-links/device/" + source,
                {"day": DAY, "steps": 3300, "active_kcal": kcal},
            )
        h = self.call("GET", "/health-links?day=" + DAY)
        self.assertEqual((h["provider"], len(h["sources"])), ("android", 2))
        self.call("PUT", "/addons/goals/" + DAY, {"adjustment": "wearable"})
        self.assertEqual(self.diary()["exercise_kcal"], 135)
        self.call("PUT", "/health-links/primary/apple")
        self.assertEqual(self.diary()["exercise_kcal"], 150)
        self.call("DELETE", "/health-links/apple")
        self.assertIsNone(self.diary()["activity"]["steps"])
        self.assertEqual(self.diary()["exercise_kcal"], 0)

    def test_fitbit_consent_sync_and_disconnect(self):
        cfg = {
            "FITBIT_CLIENT_ID": "demo",
            "FITBIT_CLIENT_SECRET": "demo-secret",
            "FITBIT_REDIRECT_URI": "https://example.org/v1/health-links/fitbit/callback",
            "FITBIT_TOKEN_KEY": Fernet.generate_key().decode(),
        }

        def google(url, **kwargs):
            if url == health_links.TOKEN:
                if kwargs["data"]["grant_type"] == "authorization_code":
                    self.assertTrue(kwargs["data"]["code_verifier"])
                    return reply({"scope": health_links.SCOPE, "refresh_token": "test-refresh"})
                return reply({"access_token": "test-access"})
            dates = kwargs["json"]["range"]
            self.assertEqual(
                (dates["start"]["date"]["day"], dates["end"]["date"]["day"]), (2, 3)
            )
            row = (
                {"steps": {"countSum": "1200"}}
                if "/steps/" in url
                else {"activeEnergyBurned": {"kcalSum": 125.5}}
            )
            return reply({"rollupDataPoints": [row]})

        with (
            patch.dict(os.environ, cfg),
            patch("api.health_links.httpx.post", side_effect=google),
        ):
            link = self.call("POST", "/health-links/fitbit/connect")
            query = parse_qs(urlsplit(link["url"]).query)
            self.assertEqual(query["code_challenge_method"], ["S256"])
            self.assertEqual(query["scope"], [health_links.SCOPE])
            callback = self.client.get(
                "/v1/health-links/fitbit/callback",
                params={"state": query["state"][0], "code": "fake-consent"},
            )
            self.assertEqual(callback.status_code, 200, callback.text)
            for _ in range(2):
                self.call("POST", "/health-links/fitbit/sync?day=" + DAY)
            h = self.call("GET", "/health-links?day=" + DAY)
            self.assertEqual(
                (h["steps"], h["active_kcal"], len(h["sources"])), (1200, 125.5, 1)
            )
            export = self.call("GET", "/account/export")
            self.assertEqual(len(export["health_daily"]), 1)
            self.assertNotIn("health_secrets", export)
            self.call("DELETE", "/health-links/fitbit")
            self.assertFalse(self.call("GET", "/health-links?day=" + DAY)["fitbit_connected"])

    def test_planning_shopping_and_multiday_copy(self):
        b = {"id": uid(), "start": DAY, "days": 2, "meals": ["breakfast", "lunch"]}
        count = self.call("POST", "/addons/plan/build", b)["planned_foods"]
        self.assertEqual(count, 12)
        self.call("POST", "/addons/plan/build", b)
        week = self.call("GET", "/addons/plan?start=" + DAY)
        self.assertEqual(len(week["items"]), 12)
        name = week["groceries"][0]["name"]
        self.call("PUT", "/addons/groceries", {"start": DAY, "name": name, "checked": True})
        self.assertTrue(
            self.call("GET", "/addons/plan?start=" + DAY)["groceries"][0]["checked"]
        )
        planned = next(r for r in week["items"] if r["day"] == DAY and r["meal"] == "lunch")
        for _ in range(2):
            self.call("POST", "/addons/plan/" + planned["id"] + "/log")
        self.assertEqual(len(self.diary()["entries"]), 1)
        copy = {
            "id": uid(),
            "origin": DAY,
            "destinations": ["2026-12-03", "2026-12-04"],
            "meal": "lunch",
        }
        for _ in range(2):
            self.assertEqual(self.call("POST", "/addons/copy", copy)["logged"], 2)
        self.assertEqual(len(self.call("GET", "/diary?date=2026-12-03")["entries"]), 1)

    def test_times_checkins_csv_and_share(self):
        row = self.entry()
        self.call("POST", "/diary", row)
        self.call("PUT", "/addons/entries/" + row["id"] + "/time", {"time": "12:45"})
        self.call(
            "PUT",
            "/addons/checkins",
            {"id": uid(), "day": DAY, "topic": "meal note", "note": "private test note"},
        )
        link = self.call("POST", "/addons/share/" + DAY)["path"].split("#")[1]
        data = self.call("POST", "/addons/shared", {"token": link})
        self.assertEqual(set(data["entries"][0]), {"meal", "name", "grams"})
        text = self.client.get("/v1/addons/diary.csv", params={"start": DAY, "end": DAY}).text
        self.assertIn("12:45", text)
        self.assertNotIn("private test note", text)
        self.call("DELETE", "/addons/share/" + DAY)
        self.assertEqual(
            self.client.post("/v1/addons/shared", json={"token": link}).status_code, 404
        )

    def test_goals_routines_and_fasting(self):
        body = dict(
            age=32,
            sex="female",
            height=166,
            height_unit="cm",
            weight=65,
            weight_unit="kg",
            activity="light",
            goal="maintain",
        )
        self.call("PUT", "/profile", {"body": body})
        self.call(
            "PUT",
            "/addons/goals/" + DAY,
            {"kcal": 2100, "protein": 90, "meals": {"lunch": 610}},
        )
        digest = self.call("GET", "/addons/digest/" + DAY)
        self.assertEqual(digest["day_goals"]["meals"]["lunch"], 610)
        key = uid()
        self.call(
            "PUT", "/addons/routines", {"id": key, "name": "Walk", "minutes": 20, "kcal": 65}
        )
        self.call("POST", "/addons/routines/" + key + "/log", {"id": uid(), "day": DAY})
        self.assertEqual(self.diary()["manual_exercise_kcal"], 65)
        self.assertIsNone(
            self.call("POST", "/addons/fast", {"action": "start", "adult": True})["end"]
        )
        self.assertIsNotNone(self.call("POST", "/addons/fast", {"action": "stop"})["end"])

    def test_handoff_and_subscription_restore(self):
        grant = self.call("POST", "/addons/open")
        session = self.call("POST", "/addons/join", grant)
        self.assertEqual(session["user_id"], self.session["user_id"])
        self.assertEqual(self.client.post("/v1/addons/join", json=grant).status_code, 401)
        self.client.headers["Authorization"] = "Bearer " + session["access_token"]
        provider = reply({"subscriber": {"entitlements": {"premium": {"expires_date": None}}}})
        with (
            patch.dict(os.environ, {"REVENUECAT_SECRET": "test"}),
            patch("api.billing.httpx.get", return_value=provider),
        ):
            self.assertEqual(self.call("POST", "/billing/refresh")["tier"], "premium")
            self.assertEqual(self.call("GET", "/addons/status")["tier"], "premium")

    def test_named_food_uses_separate_permission_and_sends_once(self):
        cfg = {
            "FITBIT_CLIENT_ID": "demo",
            "FITBIT_CLIENT_SECRET": "demo-secret",
            "FITBIT_REDIRECT_URI": "https://example.org/v1/health-links/fitbit/callback",
            "FITBIT_TOKEN_KEY": Fernet.generate_key().decode(),
        }
        entry = self.entry()
        self.call("POST", "/diary", entry)
        writes = []

        def google(url, **kwargs):
            if url == health_links.TOKEN:
                if kwargs["data"]["grant_type"] == "authorization_code":
                    return reply(
                        {
                            "scope": health_links.SCOPE + " " + health_links.FOOD_SCOPE,
                            "refresh_token": "test-value",
                        }
                    )
                return reply({"access_token": "test-value"})
            writes.append(kwargs["json"]["nutritionLog"])
            r = reply(
                {
                    "done": True,
                    "response": {"name": "users/me/dataTypes/nutrition-log/dataPoints/test"},
                }
            )
            r.status_code = 200
            return r

        with (
            patch.dict(os.environ, cfg),
            patch("api.health_links.httpx.post", side_effect=google),
        ):
            path = "/health-links/fitbit/foods/" + entry["id"]
            when = {"eaten_at": DAY + "T12:45:00-03:00"}
            self.assertEqual(self.client.post("/v1" + path, json=when).status_code, 403)
            link = self.call("POST", "/health-links/fitbit/connect?food=true")
            query = parse_qs(urlsplit(link["url"]).query)
            self.assertIn(health_links.FOOD_SCOPE, query["scope"][0].split())
            self.client.get(
                "/v1/health-links/fitbit/callback",
                params={"state": query["state"][0], "code": "demo"},
            ).raise_for_status()
            for _ in range(2):
                self.assertEqual(self.call("POST", path, when)["status"], "sent")
            self.assertEqual(len(writes), 1)
            self.assertTrue("banana" in writes[0]["foodDisplayName"].lower())
            self.assertEqual(writes[0]["interval"]["startUtcOffset"], "-10800s")
            self.assertEqual(writes[0]["interval"]["startTime"], DAY + "T15:45:00Z")

    def test_percentage_goals_and_prepared_plan(self):
        body = dict(
            age=32,
            sex="female",
            height=166,
            height_unit="cm",
            weight=65,
            weight_unit="kg",
            activity="light",
            goal="maintain",
        )
        self.call("PUT", "/profile", {"body": body})
        result = self.call(
            "PUT",
            "/addons/goals/" + DAY,
            {"kcal": 2000, "percentages": {"protein": 25, "carbs": 50, "fat": 25}},
        )
        self.assertEqual(result["protein"], 125)
        self.assertEqual(result["carbs"], 250)
        k = uid()
        self.call(
            "PUT",
            "/addons/plan",
            {"id": k, "day": DAY, "meal": "lunch", "food_id": "banana-fruit", "grams": 110},
        )
        self.call("PUT", "/addons/plan/" + k + "/prep", {"prepared": True})
        p = self.call("GET", "/addons/plan?start=" + DAY)["items"][0]
        self.assertTrue(p["prepared"])
        self.assertFalse(p["logged"])
