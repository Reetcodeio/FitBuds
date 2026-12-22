"""The fixed sample must never pass for recognition, wherever its answer ends up."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from api import db, recognition, video_ai
from api.cooking import interpret
from api.main import buckets
from api.tracker import app
from tests.videos import allow, mp4, path, plain_settings


class DemoTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for p in (
            *plain_settings(),
            patch.multiple(db, DB_PATH=self.tmp.name + "/db"),
            patch.object(recognition, "PHOTO_ROOT", Path(self.tmp.name) / "private"),
        ):
            self.enterContext(p)
        buckets.clear()
        self.c = self.enterContext(TestClient(app))
        token = self.c.post("/v1/dev/session").json()["access_token"]
        self.c.headers["Authorization"] = "Bearer " + token
        allow(self.c)

    def answers(self):
        """The demo as it arrives after filming, and as it arrives from its own button."""
        filmed = self.c.post(path(), files={"video": ("a.mp4", mp4(), "video/mp4")})
        return filmed.json(), self.c.post("/v1/cook/sample").json()

    def test_every_part_a_person_reads_says_demo(self):
        for r in self.answers():
            self.assertIs(r["demo"], True)
            self.assertTrue(r["dish_name"].startswith("DEMO"), r["dish_name"])
            for line in r["lines"]:
                self.assertIn("demo", line["label"].lower())
            self.assertTrue(r["questions"])
            for q in r["questions"]:
                self.assertIn("demo", q["ask"].lower())

    def test_a_real_answer_is_not_called_a_demo(self):
        self.assertIs(interpret({"events": []}, {}, "someone", "m")["demo"], False)

    def test_the_app_is_told_before_anyone_films(self):
        self.assertIs(self.c.get("/v1/profile").json()["cook_demo"], True)
        status = self.c.get("/v1/cook/status").json()
        self.assertIs(status["demo"], True)
        self.assertIn("demo", status["notice"]["company"].lower())

    def test_agreeing_to_the_earlier_wording_is_asked_again(self):
        self.assertEqual(self.c.put("/v1/cook/consent", json={"version": "sample-1"}).status_code, 409)

    def test_it_is_only_for_a_local_test_server(self):
        # A server with a database URL has real accounts, whatever mode it runs in.
        self.assertTrue(video_ai.available())
        for mode in ("development", "test", "production"):
            with patch.multiple(db, LOCAL=False, MODE=mode):
                self.assertFalse(video_ai.available(), mode)
                self.assertFalse(video_ai.demo(), mode)
        with patch.object(video_ai, "available", return_value=False):
            self.assertEqual(self.c.post("/v1/cook/sample").status_code, 404)

    def save(self, name, source="demo"):
        body = {"name": name, "lines": [{"ingredient": "ghee", "grams": 20}], "source": source}
        r = self.c.post("/v1/cooks", json=body)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def test_a_saved_demo_keeps_its_label_even_when_renamed(self):
        for typed, shown in (
            ("My real dal", "DEMO · My real dal"),
            ("DEMO · Dal tadka", "DEMO · Dal tadka"),
            ("demo · dal", "DEMO · dal"),
            ("DEMO ·", "DEMO · My cook"),
            ("x" * 100, "DEMO · " + "x" * 93),
        ):
            self.assertEqual(self.save(typed)["name"], shown)
        food = self.save("Dal")
        self.assertIs(food["demo"], True)
        self.assertIn("demo", food["source"].lower())
        self.assertEqual({k["demo"] for k in self.c.get("/v1/cooks").json()}, {True})

    def test_a_demo_in_the_diary_still_says_so(self):
        food = self.save("Dal")
        entry = {"id": str(uuid4()), "date": "2026-12-22", "meal": "lunch", "food_id": food["id"], "grams": 100, "source": "cook"}
        logged = self.c.post("/v1/diary", json=entry).json()
        self.assertEqual((logged["name"], logged["basis"]), ("DEMO · Dal", "Demo, not your cooking"))
        shown = self.c.get("/v1/diary?date=2026-12-22").json()["entries"][0]
        self.assertTrue(shown["name"].startswith("DEMO"), shown["name"])

    def test_real_cooks_are_not_labelled(self):
        for source in ("manual", "video"):
            food = self.save("Dal", source)
            self.assertEqual((food["name"], food.get("demo", False)), ("Dal", False))

    def test_the_demo_can_never_be_scored_for_accuracy(self):
        from ml import video_eval

        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            video_eval.main(["run", "--provider", "sample", "--sessions", "x", "--videos", "y"])
        root = Path(self.tmp.name)
        (root / "s.csv").write_text(
            "session_id,video_file,t_seconds,ingredient,grams,cooked_weight_g,notes\ns1,a.mp4,5,ghee,20,,\n"
        )
        (root / "s1.json").write_text(json.dumps(self.answers()[1]))
        with patch.object(video_eval, "OUT", root), self.assertRaises(SystemExit) as e:
            video_eval.main(["score", "--sessions", str(root / "s.csv")])
        self.assertIn("demo", str(e.exception).lower())
        self.assertFalse((root / "report.json").exists())


class NoPaidAnalysisTest(unittest.TestCase):
    """A separate server process with Google's key set, watched for any contact with the outside."""

    def test_a_google_key_never_reaches_cooking_video(self):
        import subprocess
        import sys

        script = """
import os, sys
seen = []
def watch(event, args):
    if event == "socket.getaddrinfo":
        seen.append(str(args[0]))
    elif event == "socket.connect" and isinstance(args[1], tuple):
        seen.append(str(args[1][0]))
sys.addaudithook(watch)
from fastapi.testclient import TestClient
from api.tracker import app
from tests.videos import BODY, mp4, path
with TestClient(app) as c:
    c.headers["Authorization"] = "Bearer " + c.post("/v1/dev/session").json()["access_token"]
    c.put("/v1/profile", json={"body": BODY})
    for name in (None, "gemini", "Gemini", " gemini", "google", "sample,gemini", "", "1", "sample"):
        os.environ.pop("VIDEO_AI_PROVIDER", None)
        if name is not None:
            os.environ["VIDEO_AI_PROVIDER"] = name
        notice = c.get("/v1/cook/status").json()["notice"] or {"version": "gemini-1"}
        c.put("/v1/cook/consent", json={"version": notice["version"]})
        r = c.post(path() + "&provider=gemini", files={"video": ("a.mp4", mp4(), "video/mp4")}, data={"provider": "gemini"})
        ok = r.status_code == 503 or (r.status_code == 200 and r.json()["demo"] is True)
        print("RESULT", repr(name), r.status_code, ok)
print("OUTSIDE", sorted({x for x in seen if x not in ("127.0.0.1", "localhost", "::1", "None")}))
print("LOADED", "api.video_ai_gemini" in sys.modules)
"""
        with tempfile.TemporaryDirectory() as d:
            env = {k: v for k, v in os.environ.items() if not k.startswith(("COOK_", "DATABASE_", "SUPABASE_", "APP_ENV"))}
            env |= {
                "GEMINI_API_KEY": "not-a-real-key",
                "FITBUDS_PHOTO_MODEL": "gemini-3.8-flash",
                "COOK_DAILY_BUDGET_USD": "1000",
                "COOK_DAILY_ANALYSES": "99",
                "TRACKER_DB": d + "/db",
                "PHOTO_DIR": d + "/photos",
                "OFF_LOOKUP": "0",
            }
            out = subprocess.run([sys.executable, "-W", "ignore", "-c", script], env=env, capture_output=True, text=True, timeout=120)
        results = [x for x in out.stdout.splitlines() if x.startswith("RESULT")]
        self.assertEqual(len(results), 9, out.stderr[-2000:])
        self.assertTrue(all(x.endswith("True") for x in results), results)
        self.assertEqual(sum(" 200 " in x for x in results), 2, results)
        self.assertIn("OUTSIDE []", out.stdout)
        self.assertIn("LOADED False", out.stdout)


if __name__ == "__main__":
    unittest.main()
