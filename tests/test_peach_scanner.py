import io
import os
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont

from api import db, photo_scan
from api.food import ROOT
from api.main import buckets
from api.retail import retail_codes
from api.tracker import app

# Fixed EAN test vectors generated independently with ReportLab. No digits are printed.
EAN13 = "10100011010011001001000100001010011011000110101010101110011011001101100111001011100101000010101"
EAN8 = "1010001011010111101111010110111010101001110111001010001001011100101"


def bars(pattern, rotation=0):
    im = Image.new("RGB", (80 + 4 * len(pattern), 160), "white")
    draw = ImageDraw.Draw(im)
    for i, bit in enumerate(pattern):
        if bit == "1":
            x = 40 + 4 * i
            draw.rectangle((x, 15, x + 3, 144), fill="black")
    return im.rotate(rotation, expand=True)


def png(image):
    buf = io.BytesIO()
    image.save(buf, "PNG")
    return buf.getvalue()


def sign(text):
    im = Image.new("RGB", (720, 160), "white")
    font = ImageFont.truetype(str(ROOT / "mobile/assets/fonts/Inter_700Bold.ttf"), 64)
    ImageDraw.Draw(im).text((24, 30), text, font=font, fill="black")
    return im


class PeachScannerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.enterContext(patch.object(db, "DB_PATH", str(Path(self.tmp.name) / "test.sqlite3")))
        self.enterContext(patch.dict(os.environ, {"OFF_LOOKUP": "0"}))
        buckets.clear()
        self.c = self.enterContext(TestClient(app))
        self.c.headers["Authorization"] = "Bearer " + self.c.post("/v1/dev/session").json()["access_token"]
        self.date = "2026-12-01"

    def photo(self, path, im):
        r = self.c.post("/v1/" + path, files={"photo": ("scan.png", png(im), "image/png")})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def diary(self):
        return self.c.get("/v1/diary", params={"date": self.date}).json()

    def test_first_visit_claimed_once_even_if_closed_mid_tour(self):
        self.c.put("/v1/profile", json={"hide_numbers": True, "allergies": ["peanuts"]})
        before = self.c.get("/v1/profile").json()
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _: self.c.post("/v1/profile/first-visit").json()["show_guide"], range(2)))
        self.assertEqual(sorted(results), [False, True])
        self.assertFalse(self.c.post("/v1/profile/first-visit").json()["show_guide"])
        self.assertEqual(self.c.get("/v1/profile").json(), {**before, "onboarded": True})

    def test_existing_r4_diary_skips_tour(self):
        self.c.put("/v1/profile", json={"onboarded": True})
        self.c.put("/v1/water", json={"date": self.date, "ml": 375})
        self.assertFalse(self.c.post("/v1/profile/first-visit").json()["show_guide"])
        self.assertEqual(self.diary()["water_ml"], 375)

    def test_old_diary_with_entries_and_no_setup_flag(self):
        self.c.put("/v1/water", json={"date": self.date, "ml": 250})
        self.assertFalse(self.c.get("/v1/profile").json()["onboarded"])
        self.assertFalse(self.c.post("/v1/profile/first-visit").json()["show_guide"])
        self.assertEqual(self.diary()["water_ml"], 250)

    @unittest.skipUnless(sys.platform == "darwin", "Apple Vision requires macOS")
    def test_native_vision_available_for_a_real_photo(self):
        from api.recognition import SAMPLE, sanitize
        labels, _, engine = photo_scan.observations(sanitize(SAMPLE.read_bytes()))
        self.assertEqual(engine, "apple-vision")
        self.assertTrue(labels, "Vision returned no classifications for the bundled meal photo")

    def test_visible_bars_read_without_any_printed_digits(self):
        for pattern, angle, code in ((EAN13, 0, "3017620422003"), (EAN13, 90, "3017620422003"), (EAN8, 180, "96385074")):
            with self.subTest(code=code, angle=angle):
                rows = self.photo("scanner/barcode-photo", bars(pattern, angle))["codes"]
                self.assertIn(code, [row["data"] for row in rows])
        self.assertIn("nutella", self.c.get("/v1/foods/barcode/3017620422003?hydration=true").json()["name"].lower())
        self.assertEqual(self.photo("scanner/barcode-photo", Image.new("RGB", (300, 150), "gray"))["codes"], [])

    def test_recognition_and_barcode_photos_use_separate_endpoints(self):
        with patch.object(photo_scan, "observations", return_value=([("banana", .8)], [], "apple-vision")):
            result = self.photo("recognize", Image.new("RGB", (300, 150), "yellow"))
            self.assertEqual(result["matches"][0]["id"], "banana-fruit")
            self.assertFalse(result["fixture"])
            self.assertEqual(result["route"], "confirm")
        self.assertEqual(self.diary()["water_ml"], 0)
        before = self.diary()
        self.photo("scanner/barcode-photo", bars(EAN13))
        self.assertEqual(self.diary(), before)

    def test_real_water_and_food_label_ocr(self):
        if sys.platform != "darwin" and not photo_scan.shutil.which("tesseract"):
            self.skipTest("This platform has no OCR engine")
        water = self.photo("recognize", sign("DRINKING WATER"))
        self.assertEqual(water["route"], "water")
        food = self.photo("recognize", sign("BANANA"))
        self.assertIn("banana-fruit", [v["id"] for v in food["matches"]])
        self.assertEqual(self.diary()["water_ml"], 0)

    def test_ambiguous_glass_and_other_drinks(self):
        uncertain = photo_scan.match_photo([("drinking_glass", .9)], [], "apple-vision")
        self.assertTrue(uncertain["water_candidate"])
        self.assertEqual(uncertain["route"], "search")
        for value in ("coconut water", "tonic water", "flavoured mineral water", "juice"):
            result = photo_scan.match_photo([], [value], "label-ocr")
            self.assertNotEqual(result["route"], "water")
        self.assertEqual(photo_scan.match_photo([], [], "unavailable")["matches"], [])

    def test_upc_ean_and_private_lookup(self):
        code = "036000291452"
        self.c.put("/v1/foods/barcode/" + code, json={"name": "My crackers", "serving": 30, "nutrients": {"kcal": 120}})
        for alias in ("0" + code, "00" + code, code):
            self.assertEqual(self.c.get("/v1/foods/barcode/" + alias).json()["id"], "label-" + code)
        self.assertEqual(retail_codes("04252614", "upc_e")[0], "042100005264")
        self.assertEqual(retail_codes("04252614", "ean8"), ["04252614"])
        self.assertEqual(self.c.get("/v1/foods/barcode/99999999").status_code, 404)

    def test_packaged_water_and_other_drinks(self):
        cases = (
            ("9520000000035", "Spring water", 0, 200),
            ("9520000000042", "Tonic water", 9, 422),
            ("9520000000059", "Flavoured spring water", 2, 422),
        )
        with patch.dict(os.environ, OFF_LOOKUP="1", OFF_USER_AGENT="fitbuds-tests",
                        FITBUDS_CATALOG=str(Path(self.tmp.name) / "no-catalog.sqlite3")):
            for code, title, carbs, expected in cases:
                product = {"product_name": title, "categories_tags": ["en:waters"], "product_quantity_unit": "ml",
                           "nutriments": {"carbohydrates_100g": carbs}}
                reply = Mock(status_code=200)
                reply.json.return_value = {"status": 1, "product": product}
                with patch("api.packages.httpx.get", return_value=reply) as lookup:
                    response = self.c.get(f"/v1/foods/barcode/{code}?hydration=true")
                lookup.assert_called_once()
                self.assertEqual(response.status_code, expected)
                if expected == 200:
                    self.assertEqual(response.json()["kind"], "water")
            self.assertEqual(self.diary()["water_ml"], 0)

    def test_concurrent_and_retried_water_saves(self):
        self.c.put("/v1/water", json={"date": self.date, "ml": 175})
        entry = {"date": self.date, "id": str(uuid4()), "ml": 250}
        def add(payload):
            return self.c.post("/v1/water/add", json=payload)
        with ThreadPoolExecutor(3) as pool:
            responses = list(pool.map(add, [entry, entry, {**entry, "id": str(uuid4()), "ml": 100}]))
        self.assertEqual([r.status_code for r in responses], [200, 200, 200])
        self.assertEqual(add(entry).json()["water_ml"], 525)
        self.assertEqual(add({**entry, "ml": 500}).status_code, 409)
        self.assertEqual(add({**entry, "id": str(uuid4()), "ml": 10000}).status_code, 422)
        self.assertEqual(self.diary()["water_ml"], 525)
        self.assertEqual(self.c.get("/v1/diary?date=2026-12-02").json()["water_ml"], 0)
