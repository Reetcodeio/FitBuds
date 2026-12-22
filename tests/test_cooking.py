import json
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

from api import db, recognition, video_ai, video_ai_gemini
from api.cooking import Event, match, resolve
from api.food import ING, ROOT
from api.main import app, buckets
from api.video_ai_gemini import GeminiProvider
from tests.videos import allow, mp4, path, plain_settings


@contextmanager
def running(gem):
    """Google's class as if it had been chosen, priced and agreed to. Nothing here reaches Google."""
    with (
        patch.object(gem, "ceiling", lambda *a: 0.01, create=True),
        patch.object(gem, "notice", video_ai.SampleProvider.notice),
        patch.object(video_ai, "for_server", return_value=gem),
    ):
        yield


def kcal(key, grams):
    return ING[key]["per100"]["kcal"] * grams / 100


class UnitTest(unittest.TestCase):
    def test_usda_spoons_and_spoken_grams(self):
        line = resolve(
            Event(ingredient="ghee", amount=2, unit="tbsp", grams=30, evidence="spoken")
        )
        self.assertEqual(line["grams"], 25.6)  # USDA: 1 tbsp butter oil = 12.8 g
        self.assertEqual(line["basis"], "USDA measure")
        self.assertAlmostEqual(line["nutrients"]["kcal"], kcal("ghee", 25.6), places=2)
        oil = resolve(Event(ingredient="mustard_oil", amount=1, unit="tsp", evidence="spoken"))
        self.assertEqual(oil["grams"], 4.5)
        scale = resolve(Event(ingredient="atta", amount=250, unit="g", evidence="scale"))
        self.assertEqual((scale["grams"], scale["basis"]), (250, "Scale reading"))

    def test_your_spoon_calibration(self):
        line = resolve(Event(ingredient="oil", amount=1, unit="tbsp"), {"tbsp": 14.79 * 1.5})
        self.assertAlmostEqual(line["grams"], 21.0, places=1)
        self.assertIn("your spoon", line["basis"])

    def test_pieces_use_ai_estimate_and_fat_guesses_need_review(self):
        chili = resolve(Event(ingredient="green_chili", amount=2, unit="piece", grams=8))
        self.assertEqual((chili["grams"], chili["basis"]), (8, "AI estimate"))
        guess = resolve(Event(ingredient="ghee", grams=20, evidence="visual", confidence=0.9))
        self.assertTrue(guess["needs_review"])

    def test_aliases_hindi_and_unknown(self):
        self.assertEqual(match("sarson ka tel")[0], "mustard_oil")
        self.assertEqual(match("घी")[0], "ghee")
        self.assertEqual(match("hari mirch")[0], "green_chili")
        self.assertIsNone(match("kasuri methi chutney powder")[0])
        other = resolve(Event(ingredient="other", name="dragonfruit", grams=50))
        self.assertTrue(other["needs_review"])
        self.assertIsNone(other["nutrients"])

    def test_any_ingredient_falls_back_to_full_usda(self):
        line = resolve(Event(ingredient="other", name="broccoli", grams=100))
        self.assertTrue(line["ingredient"].startswith("usda-"))
        self.assertIn("Broccoli, raw", line["name"])
        self.assertTrue(line["needs_review"])
        self.assertGreater(line["nutrients"]["kcal"], 0)
        beet = resolve(Event(ingredient="other", name="beetroot", grams=50))
        self.assertIn("Beets", beet["name"])

    def test_cooked_entries_warn(self):
        line = resolve(Event(ingredient="toor", grams=100, evidence="user"))
        self.assertTrue(line["needs_review"])
        self.assertTrue(any("cooked" in w for w in line["warnings"]))

    def test_water_is_zero(self):
        line = resolve(Event(ingredient="water", amount=3, unit="cup"))
        self.assertEqual(line["nutrients"]["kcal"], 0)
        self.assertAlmostEqual(line["grams"], 709.8, places=1)


class CookApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for p in (
            patch.multiple(db, DB_PATH=self.tmp.name + "/db"),
            patch.object(recognition, "PHOTO_ROOT", Path(self.tmp.name) / "private"),
            *plain_settings(),
        ):
            p.start()
            self.addCleanup(p.stop)
        buckets.clear()
        self.c = TestClient(app)
        self.c.__enter__()
        self.addCleanup(self.c.__exit__, None, None, None)
        self.login(self.c.post("/v1/dev/session").json()["access_token"])
        allow(self.c)

    def login(self, t):
        self.c.headers["Authorization"] = "Bearer " + t

    def test_sample_timeline_totals(self):
        r = self.c.post("/v1/cook/sample").json()
        sample = json.loads((ROOT / "data/cook-sample.json").read_text())
        self.assertEqual(len(r["lines"]), len(sample["events"]))
        expected = sum(x["nutrients"]["kcal"] for x in r["lines"])
        self.assertAlmostEqual(r["totals"]["kcal"], round(expected, 1), places=1)
        toor = next(x for x in r["lines"] if x["ingredient"] == "toor_raw")
        self.assertEqual(toor["grams"], 205.0)  # USDA cup of raw pigeon peas
        self.assertEqual(r["servings"], 4)
        self.assertAlmostEqual(
            r["per_serving"]["kcal"], round(r["totals"]["kcal"] / 4, 1), places=1
        )
        self.assertAlmostEqual(r["serving_g"], 275.0)

    def test_save_log_isolate_export_delete(self):
        lines = [
            {"ingredient": "toor_raw", "grams": 200},
            {"ingredient": "ghee", "grams": 26},
            {"ingredient": "water", "grams": 700},
        ]
        body = {"name": "Dal", "lines": lines, "cooked_weight_g": 1100, "servings": 4}
        prev = self.c.post("/v1/cook/preview", json=body).json()
        total = kcal("toor_raw", 200) + kcal("ghee", 26)
        self.assertAlmostEqual(prev["totals"]["kcal"], round(total, 1), places=1)
        cook = self.c.post("/v1/cooks", json=body).json()
        self.assertEqual(cook["unit"], "serving")
        entry = {
            "id": str(uuid4()),
            "date": "2026-11-30",
            "meal": "lunch",
            "food_id": cook["id"],
            "grams": 300,
            "source": "cook",
        }
        logged = self.c.post("/v1/diary", json=entry).json()
        self.assertAlmostEqual(logged["nutrients"]["kcal"], total * 300 / 1100, delta=0.2)
        self.assertEqual(logged["basis"], "Your cook")
        self.assertEqual(len(self.c.get("/v1/cooks").json()), 1)
        self.assertEqual(len(self.c.get("/v1/account/export").json()["cooks"]), 1)
        # Another account cannot see or log this cook.
        mine = self.c.headers["Authorization"]
        self.login(self.c.post("/v1/dev/session").json()["access_token"])
        self.assertEqual(self.c.get("/v1/cooks").json(), [])
        self.assertEqual(
            self.c.post("/v1/diary", json={**entry, "id": str(uuid4())}).status_code, 404
        )
        self.c.headers["Authorization"] = mine
        self.assertEqual(self.c.delete("/v1/cooks/" + cook["source_id"]).status_code, 200)
        self.assertEqual(self.c.get("/v1/cooks").json(), [])

    def test_rejects_unknown_ingredient_and_missing_grams(self):
        bad = {"lines": [{"ingredient": "unobtainium", "grams": 10}]}
        self.assertEqual(self.c.post("/v1/cooks", json=bad).status_code, 422)

    def test_spoon_calibration_endpoint(self):
        r = self.c.put("/v1/portions/spoons", json={"tsp_ml": 6, "tbsp_ml": 18})
        self.assertEqual(r.json(), {"tsp": 6, "tbsp": 18})

    def test_ingredient_search(self):
        r = self.c.get("/v1/ingredients/search", params={"q": "ghee"}).json()
        self.assertEqual(r[0]["id"], "ghee")
        kale = self.c.get("/v1/ingredients/search", params={"q": "kale"}).json()
        self.assertTrue(any(x["source"] == "USDA SR Legacy" for x in kale))
        usda_key = next(x["id"] for x in kale if x["source"] == "USDA SR Legacy")
        body = {"lines": [{"ingredient": usda_key, "grams": 80}]}
        self.assertEqual(self.c.post("/v1/cook/preview", json=body).status_code, 200)
        self.assertEqual(
            self.c.get("/v1/ingredients/search", params={"q": "दाल"}).status_code, 200
        )

    def test_upload_type_check(self):
        r = self.c.post(path(), files={"video": ("a.txt", b"hi", "text/plain")})
        self.assertEqual(r.status_code, 415)
        r = self.c.post(path(), files={"video": ("a.mp4", mp4(), "video/mp4")})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["provider"], "sample")

    def test_gemini_request_flow(self):
        calls, named = [], []
        answer = {
            "dish_name": "Egg bhurji",
            "events": [
                {
                    "t": 3,
                    "ingredient": "oil",
                    "name": "oil",
                    "amount": 1,
                    "unit": "tbsp",
                    "grams": 14,
                    "evidence": "spoken",
                    "confidence": 0.9,
                },
                {
                    "t": 9,
                    "ingredient": "egg",
                    "name": "anda",
                    "amount": 3,
                    "unit": "piece",
                    "grams": 150,
                    "evidence": "visual",
                    "confidence": 0.8,
                },
                {
                    "t": 12,
                    "ingredient": "other",
                    "name": "sarson ka tel",
                    "grams": 5,
                    "evidence": "visual",
                    "confidence": 0.4,
                },
                {"t": "bad", "ingredient": "salt"},
            ],
        }

        def handler(req):
            calls.append((req.method, req.url.path, dict(req.headers)))
            if req.url.path == "/upload/v1beta/files":
                named.append(json.loads(req.content)["file"]["name"])
                self.assertEqual(self.pending(), named)
                return httpx.Response(
                    200, headers={"x-goog-upload-url": "https://up.example/x"}
                )
            if req.url.host == "up.example":
                return httpx.Response(
                    200,
                    json={
                        "file": {"name": "files/abc", "uri": "u://abc", "state": "PROCESSING"}
                    },
                )
            if req.method == "GET":
                return httpx.Response(
                    200, json={"name": "files/abc", "uri": "u://abc", "state": "ACTIVE"}
                )
            if req.url.path.endswith(":generateContent"):
                body = json.loads(req.content)
                assert body["generationConfig"]["responseMimeType"] == "application/json"
                assert body["contents"][0]["parts"][0]["file_data"]["file_uri"] == "u://abc"
                return httpx.Response(
                    200,
                    json={
                        "candidates": [{"content": {"parts": [{"text": json.dumps(answer)}]}}]
                    },
                )
            if req.method == "DELETE":
                return httpx.Response(200, json={})
            return httpx.Response(404)

        gem = GeminiProvider(
            "k", "test-model", httpx.Client(transport=httpx.MockTransport(handler))
        )
        with (
            running(gem),
            patch.object(video_ai_gemini.time, "sleep"),
        ):
            r = self.c.post(path(), files={"video": ("c.mov", mp4(), "video/quicktime")})
        self.assertEqual(r.status_code, 200, r.text)
        out = r.json()
        self.assertEqual(out["dropped_events"], 1)
        self.assertEqual([x["ingredient"] for x in out["lines"]], ["oil", "egg", "mustard_oil"])
        self.assertEqual(out["lines"][0]["grams"], 14.0)
        self.assertTrue(out["lines"][2]["needs_review"])
        # The copy that was named before the upload is the one that is removed after it.
        self.assertEqual(calls[-1][:2], ("DELETE", "/v1beta/" + named[0]))
        self.assertEqual(self.pending(), [])
        self.assertEqual(calls[0][2]["x-goog-upload-header-content-type"], "video/quicktime")

    def pending(self):
        with db.transaction() as t:
            return [r["remote"] for r in t.rows("select remote from cook_uploads")]

    def test_gemini_says_a_copy_is_gone_only_when_google_does(self):
        for code, gone in ((200, True), (404, True), (403, False), (500, False), (429, False)):
            http = httpx.Client(transport=httpx.MockTransport(lambda req, code=code: httpx.Response(code)))
            self.assertIs(GeminiProvider("k", "m", http).delete("files/x"), gone, code)

    def test_gemini_copy_is_removed_when_the_connection_drops_as_the_upload_ends(self):
        deleted = []

        def handler(req):
            if req.method == "DELETE":
                deleted.append(req.url.path)
                return httpx.Response(200)
            if req.url.host == "up.example":
                raise httpx.ReadTimeout("cut off")
            return httpx.Response(200, headers={"x-goog-upload-url": "https://up.example/x"})

        gem = GeminiProvider("k", "m", httpx.Client(transport=httpx.MockTransport(handler)))
        with running(gem):
            r = self.c.post(path(), files={"video": ("c.mp4", mp4(), "video/mp4")})
        self.assertEqual((r.status_code, len(deleted), self.pending()), (502, 1, []))

    def test_gemini_cannot_run_without_a_known_most_it_can_cost(self):
        http = httpx.Client(transport=httpx.MockTransport(lambda req: self.fail("Google was called")))
        gem = GeminiProvider("k", "m", http)
        gem.notice = video_ai.SampleProvider.notice
        with patch.object(video_ai, "for_server", return_value=gem):
            r = self.c.post(path(), files={"video": ("c.mp4", mp4(), "video/mp4")})
        self.assertEqual(r.status_code, 503)

    def test_gemini_garbage_is_502(self):
        def handler(req):
            if req.url.path == "/upload/v1beta/files":
                return httpx.Response(
                    200, headers={"x-goog-upload-url": "https://up.example/x"}
                )
            if req.url.host == "up.example":
                return httpx.Response(
                    200, json={"file": {"name": "files/a", "uri": "u", "state": "ACTIVE"}}
                )
            if req.method == "DELETE":
                return httpx.Response(200, json={})
            return httpx.Response(
                200, json={"candidates": [{"content": {"parts": [{"text": "not json"}]}}]}
            )

        gem = GeminiProvider("k", "m", httpx.Client(transport=httpx.MockTransport(handler)))
        with running(gem):
            r = self.c.post(path(), files={"video": ("c.mp4", mp4(), "video/mp4")})
        self.assertEqual(r.status_code, 502)


class DatasetTest(unittest.TestCase):
    def test_taxonomy_keys_and_ingredient_mapping(self):
        from ml.sources.nutrition5k import map_ingredient, taxonomy_lookup

        tax = json.loads((ROOT / "data/fitness_taxonomy.json").read_text())["classes"]
        self.assertGreaterEqual(len(tax), 150)
        self.assertEqual(len({c["id"] for c in tax}), len(tax))
        names = taxonomy_lookup()
        self.assertEqual(map_ingredient("cherry tomatoes", names), "tomato")
        self.assertEqual(map_ingredient("olive oil", names), "cooking-oil")
        self.assertEqual(map_ingredient("lemon juice", names), "lemon")

    def test_sources_have_rights(self):
        reg = json.loads((ROOT / "data/datasets/sources.json").read_text())["sources"]
        rights = {s["id"]: s["rights"] for s in reg}
        self.assertEqual(rights["openimages"], "commercial")
        self.assertEqual(rights["khana"], "excluded")
        self.assertEqual(rights["food101"], "research-only")


class EvalTest(unittest.TestCase):
    def test_scoring_against_weighed_truth(self):
        from ml.video_eval import load_sessions, overall, score_session

        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "s.csv"
            f.write_text(
                "session_id,video_file,t_seconds,ingredient,grams,cooked_weight_g,notes\n"
                "s1,a.mp4,5,ghee,20,900,\n"
                "s1,a.mp4,30,toor_raw,200,,\n"
                "s1,a.mp4,40,water,600,,\n"
            )
            truth = load_sessions(f)["s1"]["truth"]
        self.assertEqual(dict(truth), {"ghee": 20, "toor_raw": 200})
        pred = {
            "lines": [
                {"ingredient": "ghee", "grams": 26},
                {"ingredient": "toor_raw", "grams": 200},
                {"ingredient": "salt", "grams": 5},
            ]
        }
        r = score_session(truth, pred)
        self.assertEqual(r["fat_error_g"], 6)
        self.assertEqual((r["recall"], r["extra"]), (1.0, ["salt"]))
        true_kcal = kcal("ghee", 20) + kcal("toor_raw", 200)
        self.assertAlmostEqual(r["true_kcal"], round(true_kcal, 1))
        self.assertEqual(overall({"s1": r})["sessions"], 1)


if __name__ == "__main__":
    unittest.main()


class InterpretRobustnessTest(unittest.TestCase):
    def test_malformed_provider_output_is_a_clean_error(self):
        from fastapi import HTTPException

        from api.cooking import interpret

        for raw in ([], "text", {"events": "oops"}):
            with self.assertRaises(HTTPException) as e:
                interpret(raw, {}, "gemini", "m")
            self.assertEqual(e.exception.status_code, 502)
        out = interpret(
            {"events": [1, None, {"ingredient": "oil", "grams": 5}], "servings": 4.0},
            {},
            "gemini",
            "m",
        )
        self.assertEqual((out["dropped_events"], out["servings"], len(out["lines"])), (2, 4, 1))
