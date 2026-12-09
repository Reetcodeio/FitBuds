import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from PIL import Image

from api import db, recognition
from api.food import CAT, LABELS, nutrients, per100
from api.main import app, buckets

BODY = dict(age=30, sex="male", height=175, weight=80, activity="moderate", goal="lose")


class KitchenTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.patch = patch.multiple(db, DB_PATH=self.tmp.name + "/db")
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.photo = patch.object(recognition, "PHOTO_ROOT", Path(self.tmp.name) / "private")
        self.photo.start()
        self.addCleanup(self.photo.stop)
        buckets.clear()
        self.c = TestClient(app)
        self.c.__enter__()
        self.addCleanup(self.c.__exit__, None, None, None)
        self.a = self.session()
        self.login(self.a)

    def session(self):
        return self.c.post("/v1/dev/session").json()["access_token"]

    def login(self, t):
        self.c.headers["Authorization"] = "Bearer " + t

    def post(self, path, data):
        return self.c.post("/v1/" + path, json=data)

    def get(self, path):
        return self.c.get("/v1/" + path)

    def put(self, path, data):
        return self.c.put("/v1/" + path, json=data)

    def entry(self, **kwargs):
        return dict(
            dict(
                id=str(uuid4()),
                date="2026-11-29",
                meal="lunch",
                food_id="yellow-dal",
                grams=150,
            ),
            **kwargs,
        )

    def test_targets_and_units(self):
        def calc(**kw):
            return self.post("targets/preview", {**BODY, **kw})

        t = calc().json()
        self.assertEqual(
            [t[k] for k in ("bmr", "tdee", "kcal", "protein", "fat", "carbs")],
            [1749, 2711, 2211, 128, 74, 259],
        )
        self.assertEqual(
            calc(
                weight=80 / 0.45359237,
                weight_unit="lb",
                height=175 / 2.54,
                height_unit="in",
            ).json(),
            t,
        )
        for age in (1, 16, 17):
            self.assertEqual(calc(age=age).status_code, 422)
        self.assertIsNone(calc(age=17, goal="maintain").json()["kcal"])
        self.assertEqual(calc(age=18).status_code, 200)
        for kw in (
            {"weight": 0},
            {"weight": 600},
            {"height": 15},
            {"age": 111},
            {"protein_override": 500},
        ):
            self.assertEqual(calc(**kw).status_code, 422)
        for sex, floor in [("female", 1200), ("male", 1500)]:
            v = calc(
                sex=sex,
                age=50,
                weight=45,
                height=150,
                activity="sedentary",
                override=100,
            ).json()
            self.assertEqual(v["kcal"], floor)
            self.assertTrue(v["warning"])
        v = calc(
            weight=28, height=190, age=20, activity="extremely active", override=100
        ).json()
        self.assertLessEqual((v["tdee"] - v["kcal"]) * 7 / 7700, 0.28 + 0.001)

    def test_food_search_yield_oil(self):
        self.assertEqual(len(LABELS), 45)
        self.assertEqual(LABELS[-1], "not-food")
        for q in ("daal", "दाल", "dhal", "dal tadk", "chapati", "रोटी"):
            self.assertTrue(self.c.get("/v1/foods/search", params={"q": q}).json(), q)
        self.assertIn("tinda", [f["id"] for f in self.get("foods/group/Sabzi").json()])
        f = CAT["yellow-dal"]
        normal = per100(f)
        self.assertLess(per100(f, "less")["fat"], normal["fat"])
        self.assertGreater(per100(f, "more")["kcal"], normal["kcal"])
        self.assertAlmostEqual(
            per100(dict(f, yield_g=f["yield_g"] * 2))["kcal"], normal["kcal"] / 2
        )
        self.assertAlmostEqual(nutrients(f, 200)["kcal"], normal["kcal"] * 2, places=3)
        self.put("portions", {"katori": 185, "roti": 55})
        self.assertEqual(self.get("foods/search?q=roti").json()[0]["default_g"], 55)

    def test_snapshot_retry_and_isolation(self):
        b = self.entry()
        r = self.post("diary", b)
        self.assertEqual(r.status_code, 200)
        old = r.json()
        self.assertEqual(self.post("diary", b).json(), old)
        self.assertEqual(self.post("diary", {**b, "grams": 200}).status_code, 409)
        with db.transaction() as conn:
            conn.sql(
                "update foods set data=replace(data,'dev-1','dev-2') where id='yellow-dal'"
            )
        self.assertEqual(self.get("diary/" + b["id"]).json()["version"], "dev-1")
        self.assertEqual(len(self.get("diary?date=2026-11-29").json()["entries"]), 1)
        self.login(self.session())
        self.assertEqual(self.get("diary/" + b["id"]).status_code, 404)
        self.assertEqual(self.c.delete("/v1/diary/" + b["id"]).status_code, 404)
        self.assertEqual(self.get("account/export").json()["diary_entries"], [])

    def test_nonfood_and_unavailable(self):
        for s, route in [
            ("dish", "confirm"),
            ("nonfood", "nonfood"),
            ("unknown", "uncertain"),
            ("group", "group"),
        ]:
            self.assertEqual(self.c.post("/v1/dev/sample?scenario=" + s).json()["route"], route)
        im = io.BytesIO()
        Image.new("RGB", (20, 20)).save(im, "PNG")
        r = self.c.post(
            "/v1/recognize", files={"photo": ("input.png", im.getvalue(), "image/png")}
        )
        self.assertEqual(r.json()["route"], "search")
        self.assertEqual(
            self.c.post(
                "/v1/recognize", files={"photo": ("x.jpg", b"bad", "image/jpeg")}
            ).status_code,
            422,
        )
        self.assertEqual(
            self.c.post(
                "/v1/recognize", files={"photo": ("x.gif", b"bad", "image/gif")}
            ).status_code,
            415,
        )

    def test_sharing_memory_withdrawal_and_delete(self):
        self.put("profile", {"share_photos": True, "memory": True})
        s = self.c.post("/v1/dev/sample").json()

        def feedback(proof):
            return self.c.post(
                "/v1/scans/" + s["id"] + "/feedback",
                data={"food_id": "lauki", "sample_photo": "true", "proof": proof},
            )

        self.assertEqual(feedback("bad").status_code, 422)
        self.assertTrue(feedback(s["ticket"]).json()["photo_shared"])
        self.assertEqual(self.c.post("/v1/dev/sample").json()["matches"][0]["id"], "lauki")
        b = self.session()
        self.login(b)
        self.assertNotEqual(self.c.post("/v1/dev/sample").json()["matches"][0]["id"], "lauki")
        self.login(self.a)
        exp = self.get("account/export").json()
        self.assertEqual(len(exp["fingerprints"]), 1)
        self.assertTrue(any("jpeg_base64" in r for r in exp["scans"]))
        self.put("profile", {"share_photos": False})
        self.assertFalse(list(recognition.PHOTO_ROOT.rglob("*.jpg")))
        self.assertEqual(len(self.get("account/export").json()["fingerprints"]), 1)
        self.put("profile", {"memory": False})
        self.assertFalse(self.get("account/export").json()["fingerprints"])
        self.assertEqual(self.c.delete("/v1/account").status_code, 200)
        self.assertEqual(self.get("profile").status_code, 401)

    def test_labels_zero_missing_and_units(self):
        self.enterContext(patch.dict(os.environ, OFF_LOOKUP="0",
                                     FITBUDS_CATALOG=str(Path(self.tmp.name) / "no-catalog.sqlite3")))
        code = "9520000000011"
        url = "foods/barcode/" + code
        self.assertEqual(self.get(url).status_code, 404)
        b = {
            "name": "My snack",
            "serving": 1,
            "unit": "oz",
            "nutrients": {"kcal": 110, "fat": 0},
        }
        f = self.put(url, b).json()
        self.assertIsNone(f["per100"]["sugar"])
        self.assertEqual(f["per100"]["fat"], 0)
        self.assertAlmostEqual(f["per100"]["kcal"], 110 * 100 / 28.349523125)
        self.assertEqual(self.put(url, {**b, "unit": "ml"}).status_code, 422)
        self.assertEqual(
            self.put(url, {**b, "serving": 30, "unit": "ml", "density_g_ml": 1}).status_code,
            200,
        )
        self.login(self.session())
        self.assertEqual(self.get(url).status_code, 404)
        self.assertEqual(self.post("diary", self.entry(food_id=f["id"])).status_code, 404)

    def test_suggestions_filters_and_unknown(self):
        self.put("profile", {"body": BODY, "diet": "Jain", "allergies": ["milk"]})
        data = self.get("suggestions?date=2026-11-29&minutes=20").json()
        self.assertTrue(data["items"])
        self.assertIn("label", data["note"])
        for f in data["items"]:
            self.assertTrue(f["jain"])
            self.assertNotIn("milk", f["allergens"])
            self.assertLessEqual(f["minutes"], 20)
        with db.transaction() as conn:
            import json

            row = json.loads(conn.one("select data from foods where id='plain-rice'")["data"])
            row["allergens"] = None
            conn.sql("update foods set data=? where id='plain-rice'", (db.dump(row),))
        self.assertNotIn(
            "plain-rice",
            [v["id"] for v in self.get("suggestions?date=2026-11-29").json()["items"]],
        )
        self.post("diary", self.entry(food_id="plain-rice", grams=1700))
        self.assertEqual(self.get("suggestions?date=2026-11-29").json()["items"], [])

    def test_saved_weights_favorites(self):
        b = self.entry()
        self.post("diary", b)
        meal = str(uuid4())
        self.post("saved-meals", {"id": meal, "name": "Usual lunch", "entries": [b["id"]]})
        params = {"id": str(uuid4()), "date": b["date"], "meal": "dinner"}
        self.assertEqual(
            self.post("saved-meals/" + meal + "/log", params).json(),
            self.post("saved-meals/" + meal + "/log", params).json(),
        )
        self.put("weights", {"date": b["date"], "kg": 70})
        self.assertEqual(self.get("weights").json()[0]["weight_kg"], 70)
        self.assertEqual(len(self.get("progress?date=" + b["date"]).json()), 7)
        self.c.put("/v1/favorites/roti")
        self.assertTrue(self.get("foods/search?q=roti").json()[0]["favorite"])
        self.assertEqual(
            self.c.patch("/v1/diary/" + b["id"], json={**b, "grams": 190}).json()["grams"],
            190,
        )
        self.assertEqual(self.c.delete("/v1/diary/" + b["id"]).status_code, 200)

    def test_no_photo_retention_by_default(self):
        s = self.c.post(
            "/v1/recognize",
            files={"photo": ("sample.jpg", recognition.SAMPLE.read_bytes(), "image/jpeg")},
        ).json()
        self.assertEqual(s["route"], "confirm")
        self.c.post(
            "/v1/scans/" + s["id"] + "/feedback",
            data={"food_id": "sambar", "proof": s["ticket"], "sample_photo": "true"},
        )
        d = self.get("account/export").json()
        self.assertTrue(d["scans"][0]["data"]["corrected"])
        self.assertFalse(d["fingerprints"])
        self.assertIsNone(d["scans"][0]["photo_ref"])

    def test_concurrent_retries(self):
        from concurrent.futures import ThreadPoolExecutor

        b = self.entry()
        with ThreadPoolExecutor(max_workers=4) as pool:
            codes = list(pool.map(lambda _: self.post("diary", b).status_code, range(4)))
        self.assertEqual(codes, [200] * 4)
        self.assertEqual(len(self.get("diary?date=" + b["date"]).json()["entries"]), 1)

    def test_upload_bounds_and_exif(self):
        req = self.c.post(
            "/v1/recognize", content=b"a", headers={"Content-Length": str(7 * 1024**2)}
        )
        self.assertEqual(req.status_code, 413)
        f = io.BytesIO()
        exif = Image.Exif()
        exif[315] = "fixture author tag"
        Image.new("RGB", (70, 70)).save(f, "JPEG", exif=exif)
        im = Image.open(io.BytesIO(recognition.sanitize(f.getvalue())))
        self.assertFalse(im.getexif())

    def test_hosted_auth_adapter(self):
        from api.db import identity
        from fastapi import HTTPException
        import httpx

        with (
            patch.object(db, "LOCAL", False),
            patch.object(db.httpx, "get", return_value=httpx.Response(401)),
        ):
            with self.assertRaises(HTTPException) as exc:
                identity("Bearer invalid")
            self.assertEqual(exc.exception.status_code, 401)

    def test_off_cache(self):
        import httpx

        product = {
            "status": 1,
            "product": {
                "product_name": "Test label",
                "last_modified_t": 1742000000,
                "serving_quantity": 30,
                "serving_quantity_unit": "g",
                "nutriments": {"energy-kcal_100g": 400, "sodium_100g": 0.2},
            },
        }
        response = httpx.Response(
            200, json=product, request=httpx.Request("GET", "https://example.test/product")
        )
        with (
            patch.dict(os.environ, OFF_LOOKUP="1", OFF_USER_AGENT="Test contact",
                       FITBUDS_CATALOG=str(Path(self.tmp.name) / "no-catalog.sqlite3")),
            patch("api.packages.httpx.get", return_value=response) as lookup,
        ):
            url = "foods/barcode/9520000000028"
            f = self.get(url).json()
            self.assertEqual(f["per100"]["sodium"], 200)
            self.assertIsNone(f["per100"]["sugar"])
            self.assertEqual(self.get(url).json()["version"], f["version"])
            self.assertEqual(lookup.call_count, 1)

    def test_ten_percent_cutoff(self):
        initial = self.put("profile", {"body": BODY}).json()["targets"]["kcal"]
        cal = nutrients(CAT["roti"], 40)["kcal"]
        for factor, expected in [(1.099, True), (1.101, False)]:
            code = "01234567"
            self.put(
                "foods/barcode/" + code,
                {
                    "name": "Boundary test",
                    "serving": 1000,
                    "unit": "g",
                    "nutrients": {
                        "kcal": initial - cal / factor,
                        "protein": 0,
                        "fat": 0,
                        "carbs": 0,
                    },
                },
            )
            e = self.entry(food_id="label-" + code, grams=1000)
            self.post("diary", e)
            result = self.get("suggestions?date=" + e["date"]).json()
            self.assertEqual("roti" in [f["id"] for f in result["items"]], expected)
            self.c.delete("/v1/diary/" + e["id"])


class BugHuntRegressionTest(unittest.TestCase):
    """Regressions for the v8 BugHunter pass. Each test reproduces a confirmed finding."""

    setUp = KitchenTest.setUp
    session, login, entry = KitchenTest.session, KitchenTest.login, KitchenTest.entry
    get, post, put = KitchenTest.get, KitchenTest.post, KitchenTest.put

    def test_non_finite_json_is_a_clean_422(self):
        for path, body, field in [
            ("nutrition/preview", '{"food_id":"chai","grams":NaN}', "grams"),
            ("weights", '{"date":"2026-11-29","kg":Infinity}', "kg"),
        ]:
            method = self.c.put if path == "weights" else self.c.post
            r = method(
                "/v1/" + path, content=body, headers={"Content-Type": "application/json"}
            )
            self.assertEqual(r.status_code, 422, r.text)
            self.assertNotIn("input", r.json()["detail"][0])
            self.assertEqual(r.json()["detail"][0]["loc"], ["body", field])

    def test_progress_and_diary_dates_are_bounded(self):
        for path in ("progress?date=0001-01-01", "diary?date=9999-12-31"):
            self.assertEqual(self.get(path).status_code, 422)
        self.assertEqual(self.post("diary", self.entry(date="0001-01-01")).status_code, 422)
        self.assertEqual(self.get("progress?date=2026-11-29").status_code, 200)

    def test_label_values_must_be_possible(self):
        url = "foods/barcode/12345678"
        base = {"name": "Biscuit", "serving": 30, "nutrients": {"kcal": 150}}
        self.assertEqual(self.put(url, base).status_code, 200)
        for bad in (
            {"kcal": 1e308, "fat": 1e308},
            {"kcal": 627},  # 627 kJ typed as kcal on a 30 g serving
            {"kcal": 150, "fat": 40},
            {"kcal": 150, "protein": 12, "carbs": 15, "fat": 6},
        ):
            r = self.put(url, {**base, "nutrients": bad})
            self.assertEqual(r.status_code, 422, bad)
            self.assertIsInstance(r.json()["detail"], str)
        self.assertEqual(self.put(url, {**base, "name": "   "}).status_code, 422)

    def test_export_survives_a_missing_photo(self):
        self.put("profile", {"share_photos": True})
        s = self.c.post("/v1/dev/sample").json()
        r = self.c.post(
            f"/v1/scans/{s['id']}/feedback",
            data={"food_id": "yellow-dal", "proof": s["ticket"], "sample_photo": "true"},
        )
        self.assertTrue(r.json()["photo_shared"])
        for f in (Path(self.tmp.name) / "private").rglob("*.jpg"):
            f.unlink()
        r = self.get("account/export")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["scans"][0]["photo_unavailable"])

    def test_cook_entries_can_be_reopened(self):
        cook = self.post(
            "cooks",
            {"name": "Dal", "lines": [{"ingredient": "toor_raw", "grams": 100}]},
        ).json()
        f = self.get("foods/item/" + cook["id"]).json()
        self.assertEqual((f["id"], f["kind"], f["favorite"]), (cook["id"], "cook", False))
        self.assertEqual(self.get("foods/item/chai").json()["id"], "chai")
        self.assertEqual(self.get("foods/item/fdc-atta").status_code, 404)
        self.login(self.session())
        self.assertEqual(self.get("foods/item/" + cook["id"]).status_code, 404)

    def test_unsupported_allergy_explains_empty_ideas(self):
        self.put("profile", {"body": BODY, "allergies": ["coconut"]})
        r = self.get("suggestions?date=2026-11-29").json()
        self.assertEqual(r["items"], [])
        self.assertIn("coconut", r["reason"])
        self.put("profile", {"allergies": ["milk"]})
        r = self.get("suggestions?date=2026-11-29").json()
        self.assertTrue(r["items"])
        self.assertTrue(all("milk" not in f["allergens"] for f in r["items"]))
