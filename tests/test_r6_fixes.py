"""Regression tests for the r6 audit fixes."""
import io
import os
import tempfile
import threading
import time
import tracemalloc
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from PIL import Image

from api import cook_guard, db, photo_scan, video_ai
from api.main import buckets
from api.tracker import app
from tests.videos import allow, mp4, path, plain_settings


class SlowProvider:
    name, model, max_clips, paid, demo = "stub", "stub", 1, False, False
    notice = video_ai.SampleProvider.notice

    def __init__(self, seconds=0.0):
        self.seconds = seconds
        self.closed = False

    def analyze(self, clips, prompt, schema, sending):
        time.sleep(self.seconds)
        ghee = {"t": 1, "ingredient": "ghee", "name": "ghee", "amount": 1, "unit": "tbsp",
                "grams": 13, "evidence": "spoken", "confidence": 0.9}
        return video_ai.Answer({"dish_name": "Test", "events": [ghee]})

    def close(self):
        self.closed = True


def png():
    buf = io.BytesIO()
    Image.new("RGB", (300, 150), "yellow").save(buf, "PNG")
    return buf.getvalue()


class R6FixesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.enterContext(patch.object(db, "DB_PATH", str(Path(self.tmp.name) / "test.sqlite3")))
        for p in plain_settings():
            self.enterContext(p)
        self.enterContext(patch.dict(os.environ, {"OFF_LOOKUP": "0"}))
        buckets.clear()
        self.c = self.enterContext(TestClient(app))
        self.a = self.user()

    def user(self):
        headers = {"Authorization": "Bearer " + self.c.post("/v1/dev/session").json()["access_token"]}
        allow(self.c, headers)
        return headers

    def video(self, headers):
        return self.c.post(path(), headers=headers, files={"video": ("v.mp4", mp4(), "video/mp4")})

    def test_food_from_photo_suggestion_can_be_logged(self):
        with patch.object(photo_scan, "observations", return_value=([("banana", .8)], [], "apple-vision")):
            scan = self.c.post("/v1/recognize", headers=self.a,
                               files={"photo": ("s.png", png(), "image/png")}).json()
        self.assertEqual(scan["matches"][0]["id"], "banana-fruit")
        entry = {"id": str(uuid4()), "date": "2026-12-01", "meal": "lunch", "food_id": "banana-fruit",
                 "grams": 118, "source": "scan", "scan_id": scan["id"]}
        r = self.c.post("/v1/diary", headers=self.a, json=entry)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIsNone(r.json()["confidence"])

    def test_slow_video_analysis_does_not_block_other_users(self):
        other = self.user()
        stub = SlowProvider(2.5)
        result = {}
        with patch.object(video_ai, "for_server", return_value=stub):
            worker = threading.Thread(target=lambda: result.update(r=self.video(self.a)))
            worker.start()
            time.sleep(0.5)
            t0 = time.monotonic()
            r = self.c.post("/v1/water/add", headers=other,
                            json={"id": str(uuid4()), "date": "2026-12-01", "ml": 250})
            waited = time.monotonic() - t0
            worker.join()
        self.assertEqual(r.status_code, 200, r.text)
        self.assertLess(waited, 1.5, "another user's write waited for the video analysis")
        self.assertEqual(result["r"].status_code, 200, result["r"].text)
        self.assertEqual(result["r"].json()["lines"][0]["ingredient"], "ghee")
        self.assertTrue(stub.closed)

    def test_unauthenticated_video_body_is_refused_before_buffering(self):
        body = b"\x00" * (24 * 1024 * 1024)
        tracemalloc.start()
        r = self.c.post("/v1/cook/analyze", content=body,
                        headers={"Content-Type": "application/octet-stream"})
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        self.assertEqual(r.status_code, 401)
        self.assertLess(peak, len(body), "the request body was buffered before authentication")

    def test_local_video_analyses_are_capped_for_the_whole_server(self):
        other = self.user()
        with (
            patch.object(video_ai, "for_server", return_value=SlowProvider()),
            patch.multiple(cook_guard, ANALYSES=99, SECONDS=9999),
        ):
            for _ in range(10):
                self.assertEqual(self.video(self.a).status_code, 200)
            self.assertEqual(self.video(other).status_code, 429)

    def test_anonymous_requests_do_not_use_up_a_signed_in_barcode_allowance(self):
        for _ in range(95):
            self.assertEqual(self.c.get("/v1/foods/barcode/3017620422003").status_code, 401)
        self.assertEqual(self.c.get("/v1/foods/barcode/3017620422003", headers=self.a).status_code, 200)

    def test_barcode_lookups_are_limited_per_account(self):
        for _ in range(90):
            self.c.get("/v1/foods/barcode/3017620422003", headers=self.a)
        self.assertEqual(self.c.get("/v1/foods/barcode/3017620422003", headers=self.a).status_code, 429)
        self.assertEqual(self.c.get("/v1/foods/barcode/3017620422003", headers=self.user()).status_code, 200)

    def test_export_includes_each_water_addition(self):
        key = str(uuid4())
        self.c.post("/v1/water/add", headers=self.a, json={"id": key, "date": "2026-12-01", "ml": 300})
        data = self.c.get("/v1/account/export", headers=self.a).json()
        self.assertEqual([(r["id"], r["ml"]) for r in data["water_additions"]], [(key, 300)])
