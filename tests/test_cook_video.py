"""Cook mode from video: several clips, big uploads, pack labels, own measures and questions."""
import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi import HTTPException
from fastapi.testclient import TestClient

from api import cook_guard, cooking, db, recognition, video_ai
from api.cooking import Event, interpret, questions, resolve
from api.main import app, buckets
from api.video_ai import Answer
from tests.videos import allow, mp4, path, plain_settings


def event(key, **k):
    return {"t": 5, "ingredient": key, "name": key, "evidence": "visual", "confidence": 0.8, **k}


def asked(*events, spoons=None):
    lines = [resolve(Event(**e), spoons) for e in events]
    return questions(lines, spoons)


class AmountTest(unittest.TestCase):
    def test_pack_label_is_a_stated_weight(self):
        x = resolve(Event(**event("chicken", amount=250, unit="g", grams=300, evidence="label")))
        self.assertEqual((x["grams"], x["basis"]), (250, "Pack label"))

    def test_your_own_cup_scales_a_scoop(self):
        rice = Event(**event("rice_raw", amount=1, unit="cup", evidence="spoken"))
        self.assertEqual(resolve(rice)["grams"], 185.0)
        mine = resolve(rice, {"cup": cooking.CUP_ML / 2})
        self.assertEqual(mine["grams"], 92.5)
        self.assertIn("your cup", mine["basis"])

    def test_a_katori_uses_your_own_size(self):
        dal = Event(**event("toor_raw", amount=1, unit="katori", grams=90, evidence="spoken"))
        mine = resolve(dal, {"katori": 120})
        self.assertEqual(mine["grams"], round(205 / cooking.CUP_ML * 120, 1))
        self.assertIn("your 120 ml katori", mine["basis"])
        self.assertEqual(resolve(dal)["basis"], "AI estimate")

    def test_a_guess_is_only_flagged_when_it_matters_to_the_calories(self):
        for key, grams in (("ginger", 10), ("onion", 150), ("tomato", 150)):
            guess = resolve(Event(**event(key, grams=grams, confidence=0.3)))
            self.assertFalse(guess["needs_review"], key)
        chicken = resolve(Event(**event("chicken", grams=250, confidence=0.3)))
        self.assertTrue(chicken["needs_review"])


class QuestionTest(unittest.TestCase):
    def test_oil_poured_from_the_bottle_is_asked_in_spoons(self):
        (q,) = asked(event("oil", grams=27))
        self.assertEqual(q["line"], 0)
        self.assertEqual(q["ask"], "How much oil went in?")
        self.assertEqual([o["label"] for o in q["options"]], ["1 tbsp", "2 tbsp", "3 tbsp", "4 tbsp"])
        self.assertEqual(q["options"][1]["grams"], 28.0)

    def test_spoon_answers_use_your_own_spoon(self):
        (q,) = asked(event("oil", grams=27), spoons={"tbsp": 14.79 / 2})
        self.assertEqual(q["options"][1]["grams"], 14.0)

    def test_rice_is_asked_in_cups_and_chicken_in_grams_around_the_guess(self):
        rice, chicken = asked(event("rice_raw", grams=90), event("chicken", grams=260))
        self.assertEqual(rice["options"][0], {"label": "½ cup", "grams": 92.5})
        self.assertEqual([o["label"] for o in chicken["options"]], ["125 g", "250 g", "375 g", "500 g"])

    def test_nothing_is_asked_about_spices_or_known_amounts(self):
        self.assertEqual(
            asked(
                event("ginger", grams=10),
                event("salt", grams=6),
                event("onion", amount=1, unit="piece", grams=110),
                event("egg", amount=3, unit="piece", grams=132),
                event("oil", amount=2, unit="tbsp", evidence="spoken"),
                event("toor_raw", amount=2, unit="cup", evidence="spoken"),
                event("paneer_proxy", amount=1, unit="katori", grams=200, evidence="spoken"),
                event("chicken", amount=250, unit="g", evidence="label"),
                event("rice_raw", amount=90, unit="g", evidence="scale"),
                event("water", grams=700),
            ),
            [],
        )

    def test_at_most_two_questions_biggest_calorie_doubt_first(self):
        q = asked(
            event("curd", grams=150),
            event("oil", grams=60),
            event("chicken", grams=250),
            event("rice_raw", grams=80),
        )
        self.assertEqual([x["line"] for x in q], [1, 2])

    def test_a_missing_amount_of_something_rich_is_asked_first(self):
        q = asked(event("chicken", grams=400), event("ghee"))
        self.assertEqual([x["line"] for x in q], [1, 0])

    def test_an_unmatched_line_is_not_asked_about(self):
        self.assertEqual(asked(event("other", name="zzqx", grams=500)), [])


class UploadTest(unittest.TestCase):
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
        self.c = self.enterContext(TestClient(app))
        token = self.c.post("/v1/dev/session").json()["access_token"]
        self.c.headers["Authorization"] = "Bearer " + token
        allow(self.c)

    def send(self, *clips):
        return self.c.post(
            path(), files=[("video", (f"{i}.mp4", c, "video/mp4")) for i, c in enumerate(clips)]
        )

    def provider(self, answer=None, max_clips=cooking.MAX_CLIPS, fail=None):
        """A video AI that records what it was handed. Any company's service sits behind this shape."""
        seen = []

        class Fake:
            name, model, paid, demo = "fake", "m", False, False
            notice = video_ai.SampleProvider.notice

            def analyze(self, clips, prompt, schema, sending):
                seen.append({"clips": [(c.file.read(), c.mime, c.size) for c in clips], "prompt": prompt, "schema": schema})
                if fail:
                    raise fail
                return Answer({"dish_name": "Curry", "events": answer or []})

        ai = Fake()
        ai.max_clips = max_clips
        self.enterContext(patch.object(video_ai, "for_server", return_value=ai))
        return seen

    def test_clips_reach_the_provider_in_order(self):
        seen = self.provider([event("chicken", grams=250, clip=2), event("salt", grams=5, clip=1)])
        r = self.send(mp4(9, tag=b"first"), mp4(7, tag=b"second!"))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(seen[0]["clips"], [(c, "video/mp4", len(c)) for c in (mp4(9, tag=b"first"), mp4(7, tag=b"second!"))])
        self.assertIn("2 clips", seen[0]["prompt"])
        self.assertEqual([x["clip"] for x in r.json()["lines"]], [2, 1])
        self.assertEqual(r.json()["questions"][0]["line"], 0)

    def test_one_clip_as_older_apps_send_it(self):
        seen = self.provider([event("salt", grams=5)])
        self.assertEqual(self.send(mp4()).status_code, 200)
        self.assertNotIn("clips of the same cook", seen[0]["prompt"])

    def test_a_provider_that_takes_one_clip_is_not_sent_two(self):
        seen = self.provider(max_clips=1)
        r = self.send(mp4(), mp4())
        self.assertEqual((r.status_code, r.json()["detail"]), (422, "This video service takes one clip at a time."))
        self.assertEqual(seen, [])

    def test_the_answer_format_is_plain_json_schema(self):
        seen = self.provider()
        self.send(mp4())
        found = []

        def walk(node):
            if isinstance(node, dict):
                found.extend([node["type"]] if isinstance(node.get("type"), str) else [])
                for v in node.values():
                    walk(v)

        walk(seen[0]["schema"])
        self.assertLessEqual(set(found), {"object", "array", "string", "number", "integer"})

    def test_a_provider_failure_is_a_plain_message(self):
        self.provider(fail=httpx.ReadTimeout("slow"))
        self.assertEqual(self.send(mp4()).status_code, 502)

    def test_limits(self):
        self.assertEqual(self.send(b"").status_code, 422)
        self.assertEqual(self.send(mp4(), b"").status_code, 422)
        self.assertEqual(self.send(*[mp4()] * (cooking.MAX_CLIPS + 1)).status_code, 422)
        with patch.object(cooking, "VIDEO_LIMIT", 2 * len(mp4())):
            self.assertEqual(self.send(mp4(), mp4(tag=b"clip1")).status_code, 413)
            self.assertEqual(self.send(mp4(), mp4()).status_code, 200)

    def test_an_oversized_body_is_stopped_while_it_arrives(self):
        def endless():
            yield b'--x\r\nContent-Disposition: form-data; name="video"; filename="a.mp4"\r\n'
            yield b"Content-Type: video/mp4\r\n\r\n"
            for _ in range(64):
                yield b"v" * 65536
            yield b"\r\n--x--\r\n"

        with patch("api.main.COOK_LIMIT", 100_000):
            r = self.c.post(
                path(),
                content=endless(),
                headers={"Content-Type": "multipart/form-data; boundary=x"},
            )
        self.assertEqual(r.status_code, 413, r.text)

    def test_the_request_log_shows_what_the_phone_was_told(self):
        out = io.StringIO()
        body = b'--x\r\nContent-Disposition: form-data; name="video"; filename="a.mp4"\r\n\r\n' + b"v" * 200_000
        with patch("api.main.COOK_LIMIT", 100_000), redirect_stdout(out):
            self.c.post(
                path(),
                content=iter([body, b"\r\n--x--\r\n"]),
                headers={"Content-Type": "multipart/form-data; boundary=x"},
            )
            self.send(mp4())
        lines = [x for x in out.getvalue().splitlines() if x.startswith("[req] ")]
        self.assertRegex(lines[0], r"^\[req\] POST /v1/cook/analyze 413 ")
        self.assertRegex(lines[1], r"^\[req\] POST /v1/cook/analyze 200 ")

    def test_your_cup_is_saved_and_shown_with_the_profile(self):
        body = {"tsp_ml": 5, "tbsp_ml": 12, "cup_ml": 180}
        self.assertEqual(self.c.put("/v1/portions/spoons", json=body).json(), {"tsp": 5, "tbsp": 12, "cup": 180})
        ports = self.c.get("/v1/profile").json()["portions"]
        self.assertEqual((ports["tbsp_ml"], ports["cup_ml"], ports["katori"]), (12, 180, 150))

    def test_the_profile_says_whether_video_can_be_used(self):
        self.assertIs(self.c.get("/v1/profile").json()["cook_video"], True)
        self.assertIs(self.c.put("/v1/profile", json={"diet": "Jain"}).json()["cook_video"], True)
        with patch.dict(os.environ, {"VIDEO_AI_PROVIDER": "gemini"}):
            self.assertIs(self.c.get("/v1/profile").json()["cook_video"], False)

    def body_reads(self):
        """Send a video request by hand. Returns the status and how often the server asked for its body."""
        reads, sent = [], []

        async def receive():
            reads.append(1)
            return {"type": "http.request", "body": b"v" * 1000, "more_body": len(reads) < 50}

        async def send(message):
            sent.append(message)

        url, _, query = path().partition("?")
        headers = {**self.c.headers, "content-type": "multipart/form-data; boundary=x"}
        scope = {
            "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST",
            "scheme": "http", "path": url, "raw_path": url.encode(), "query_string": query.encode(),
            "root_path": "", "client": ("127.0.0.1", 1), "server": ("testserver", 80),
            "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
        }  # fmt: skip
        self.c.portal.call(app, scope, receive, send)
        return sent[0]["status"], len(reads)

    def test_a_video_is_turned_away_before_it_arrives(self):
        with patch.dict(os.environ, {"VIDEO_AI_PROVIDER": "gemini"}):
            self.assertEqual(self.body_reads(), (503, 0))
        with patch.object(cook_guard, "ANALYSES", 0):
            self.assertEqual(self.body_reads(), (429, 0))
        self.c.delete("/v1/cook/consent")
        self.assertEqual(self.body_reads(), (403, 0))
        allow(self.c)
        self.assertGreater(self.body_reads()[1], 0)

    def test_a_video_turned_away_early_is_in_the_request_log(self):
        self.c.delete("/v1/cook/consent")
        out = io.StringIO()
        with redirect_stdout(out):
            self.body_reads()
        self.assertRegex(out.getvalue(), r"^\[req\] POST /v1/cook/analyze 403 ")

    def test_a_cook_can_be_saved_without_any_video(self):
        body = {"name": "Poha", "lines": [{"ingredient": "oil", "grams": 14}], "source": "manual"}
        with patch.dict(os.environ, {"VIDEO_AI_PROVIDER": "gemini"}):
            self.assertEqual(self.send(mp4()).status_code, 503)
            self.assertEqual(self.c.post("/v1/cooks", json=body).json()["source"], "Your recipe")

    def test_bad_clip_numbers_do_not_lose_the_ingredient(self):
        out = interpret({"events": [event("oil", grams=14, clip=0), event("oil", grams=14, clip="x")]}, {}, "g", "m")
        self.assertEqual([x["clip"] for x in out["lines"]], [None, None])
        self.assertEqual(out["dropped_events"], 0)

    def test_the_sample_shows_a_question_without_a_key(self):
        r = self.c.post("/v1/cook/sample").json()
        self.assertEqual([q["ask"] for q in r["questions"]], ["How much demo ghee went in?"])


class NoPaidProviderTest(unittest.TestCase):
    """No company has been chosen, so nothing the server's settings say may start a paid analysis."""

    def test_a_google_key_does_not_switch_video_on(self):
        # The same key serves the photo add-on, so finding one is not a decision about video.
        with patch.dict(os.environ, {"GEMINI_API_KEY": "k"}):
            os.environ.pop("VIDEO_AI_PROVIDER", None)
            self.assertEqual(video_ai.for_server().name, "sample")
            with patch.multiple(db, MODE="production", LOCAL=False):
                self.assertFalse(video_ai.available())

    def test_naming_a_paid_provider_does_not_switch_it_on(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY": "k", "VIDEO_AI_PROVIDER": "gemini"}):
            with self.assertRaises(HTTPException) as e:
                video_ai.for_server()
        self.assertEqual((e.exception.status_code, e.exception.detail), (503, video_ai.OFF))

    def test_the_sample_is_never_offered_to_real_users(self):
        with patch.dict(os.environ, {"VIDEO_AI_PROVIDER": "sample"}), patch.multiple(db, MODE="production", LOCAL=False):
            self.assertFalse(video_ai.available())

    def test_the_owner_can_still_load_one_by_name_to_score_real_clips(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY": "k"}):
            ai = video_ai.load("gemini")
            self.addCleanup(ai.close)
        self.assertEqual((ai.name, ai.max_clips, ai.paid), ("gemini", 1, True))


class ScoringTest(unittest.TestCase):
    def test_score_counts_the_best_answer_to_each_question(self):
        from ml.video_eval import overall, score_session

        out = interpret({"events": [event("oil", grams=50), event("chicken", amount=250, unit="g",
                                                                  evidence="label")]}, {}, "g", "m")
        s = score_session({"oil": 28.0, "chicken": 260.0}, out)
        oil, chicken = 8.84, 1.2  # kcal per gram
        truth = 28 * oil + 260 * chicken
        self.assertAlmostEqual(s["kcal_error_pct"], 100 * (22 * oil - 10 * chicken) / truth, delta=0.2)
        self.assertAlmostEqual(s["answered_kcal_error_pct"], -100 * 10 * chicken / truth, delta=0.2)
        self.assertLess(s["protein_error_g"], 0)
        self.assertEqual(overall({"a": s})["within_15pct_after_questions"], 1.0)

    def test_a_question_nobody_needs_to_answer_keeps_the_guess(self):
        from ml.video_eval import score_session

        out = interpret({"events": [event("oil", grams=34)]}, {}, "g", "m")
        self.assertEqual(len(out["questions"]), 1)
        self.assertEqual(score_session({"oil": 34.0}, out)["answered_kcal_error_pct"], 0)


if __name__ == "__main__":
    unittest.main()
