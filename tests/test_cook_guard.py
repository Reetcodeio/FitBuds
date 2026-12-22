"""Consent, age, daily limits, spending, retries and clean-up around cooking-video analysis."""

import os
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
from fastapi import HTTPException
from fastapi.testclient import TestClient

from api import cook_guard, db, recognition, video_ai
from api.main import buckets
from api.tracker import app
from tests.videos import BODY, allow, mp4, plain_settings, until

GHEE = {"t": 1, "ingredient": "ghee", "name": "ghee", "grams": 13, "evidence": "spoken", "confidence": 0.9}


class PaidAI:
    """A made-up company. It behaves the way a real provider has to."""

    name, model, max_clips, paid, expires, demo = "madeup", "m", 6, True, None, False
    notice = {"version": "madeup-1", "company": "Made-up AI Ltd", "kept": "It deletes the clips at once."}

    def __init__(self):
        self.asked, self.kept, self.deletes = 0, set(), []
        self.price, self.bill, self.fail, self.refuse_deletes = 0.10, 0.04, None, 0
        self.gate = self.on_ask = None

    def ceiling(self, seconds, clips):
        return self.price

    def analyze(self, clips, prompt, schema, sending):
        self.asked += 1
        for i, clip in enumerate(clips):
            remote = f"copy-{self.asked}-{i}"
            sending(remote)
            self.kept.add(remote)
            clip.file.read()
        if self.on_ask:
            self.on_ask()
        if self.gate:
            self.gate.wait(10)
        if self.fail:
            raise self.fail
        return video_ai.Answer({"dish_name": f"Dal {self.asked}", "events": [GHEE]}, self.bill)

    def delete(self, remote):
        self.deletes.append(remote)
        if self.refuse_deletes:
            self.refuse_deletes -= 1
            return False
        self.kept.discard(remote)
        return True


class GuardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ai = PaidAI()
        for p in (
            *plain_settings(),
            patch.multiple(db, DB_PATH=self.tmp.name + "/db"),
            patch.object(recognition, "PHOTO_ROOT", Path(self.tmp.name) / "private"),
            patch.object(video_ai, "available", return_value=True),
            patch.object(video_ai, "for_server", return_value=self.ai),
            patch.object(video_ai, "load", return_value=self.ai),
            patch.object(cook_guard, "PAUSE", 0),
        ):
            self.enterContext(p)
        buckets.clear()
        self.start()

    def start(self):
        self.c = self.enterContext(TestClient(app))
        self.sign_in()

    def sign_in(self, **who):
        token = self.c.post("/v1/dev/session").json()["access_token"]
        self.c.headers["Authorization"] = "Bearer " + token
        if who.get("age", 30):
            allow(self.c, age=who.get("age", 30))

    def send(self, *clips, key=None, headers=None):
        files = [("video", (f"{i}.mp4", c, "video/mp4")) for i, c in enumerate(clips or [mp4(60)])]
        return self.c.post(f"/v1/cook/analyze?id={key or uuid4()}", files=files, headers=headers)

    def status(self):
        return self.c.get("/v1/cook/status").json()

    def rows(self, query, *args):
        with db.transaction() as t:
            return t.rows(query, args)

    def spent(self):
        return sum(r["micros"] for r in self.rows("select micros from cook_spend")) / 1e6


class ConsentTest(GuardTest):
    def test_nothing_is_accepted_before_consent(self):
        self.sign_in(age=None)
        self.c.put("/v1/profile", json={"body": BODY})
        before = self.status()
        self.assertEqual((before["available"], before["reason"]), (False, "consent"))
        self.assertEqual(before["notice"]["company"], "Made-up AI Ltd")
        r = self.send()
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.ai.asked, 0)
        self.assertEqual(self.c.put("/v1/cook/consent", json={"version": "madeup-1"}).status_code, 200)
        self.assertTrue(self.status()["available"])
        self.assertEqual(self.send().status_code, 200)

    def test_consent_records_what_was_agreed_and_when(self):
        saved = self.c.get("/v1/profile").json()["cook_consent"]
        self.assertEqual(saved["version"], "madeup-1")
        self.assertRegex(saved["at"], r"^20\d\d-\d\d-\d\dT")

    def test_another_company_needs_a_new_yes(self):
        self.ai.notice = {**PaidAI.notice, "version": "other-1", "company": "Other"}
        self.assertEqual(self.status()["reason"], "consent")
        self.assertEqual(self.send().status_code, 403)
        self.assertEqual(self.c.put("/v1/cook/consent", json={"version": "madeup-1"}).status_code, 409)
        self.assertEqual(self.send().status_code, 403)

    def test_consent_cannot_be_set_through_the_ordinary_profile(self):
        self.sign_in(age=None)
        r = self.c.put("/v1/profile", json={"cook_consent": {"version": "madeup-1"}})
        self.assertEqual(r.status_code, 422)

    def test_consent_to_share_photos_is_not_consent_to_send_video(self):
        self.sign_in(age=None)
        self.c.put("/v1/profile", json={"body": BODY, "share_photos": True})
        self.assertEqual(self.send().status_code, 403)

    def test_withdrawing_stops_uploads_and_removes_kept_answers(self):
        key = uuid4()
        self.send(key=key)
        self.assertEqual(self.c.delete("/v1/cook/consent").status_code, 200)
        self.assertEqual(self.send().status_code, 403)
        self.assertEqual(self.c.get(f"/v1/cook/analyses/{key}").status_code, 404)
        self.assertNotIn("cook_consent", self.c.get("/v1/profile").json())
        self.assertEqual(self.ai.asked, 1)

    def test_withdrawing_does_not_give_the_days_analyses_back(self):
        for _ in range(3):
            self.assertEqual(self.send().status_code, 200)
        self.c.delete("/v1/cook/consent")
        allow(self.c)
        self.assertEqual(self.send().status_code, 429)

    def test_withdrawing_while_a_video_waits_to_be_sent_stops_it(self):
        real = cook_guard.reserve

        def withdrawn_just_before(ctx, *args):
            cook_guard.withdraw(ctx[0], ctx[1], ctx[2])
            ctx[2].pop("cook_consent", None)
            return real(ctx, *args)

        with patch.object(cook_guard, "reserve", withdrawn_just_before):
            self.assertEqual(self.send().status_code, 403)
        self.assertEqual(self.ai.asked, 0)


class AgeTest(GuardTest):
    def test_under_18_cannot_upload_or_agree(self):
        self.sign_in(age=17)
        s = self.status()
        self.assertEqual((s["available"], s["reason"]), (False, "age"))
        self.assertEqual(self.c.put("/v1/cook/consent", json={"version": "madeup-1"}).status_code, 403)
        self.assertEqual(self.send().status_code, 403)
        self.assertIs(self.c.get("/v1/profile").json()["cook_video"], False)
        self.assertEqual(self.ai.asked, 0)

    def test_eighteen_can(self):
        self.sign_in(age=18)
        self.assertEqual(self.send().status_code, 200)

    def test_an_unknown_age_is_not_an_adult(self):
        self.sign_in(age=None)
        self.assertEqual(self.status()["reason"], "age_unknown")
        self.assertEqual(self.c.put("/v1/cook/consent", json={"version": "madeup-1"}).status_code, 403)
        self.assertEqual(self.send().status_code, 403)

    def test_an_age_corrected_to_under_18_overrides_an_earlier_yes(self):
        self.c.put("/v1/profile", json={"body": {**BODY, "age": 16}})
        self.assertEqual(self.send().status_code, 403)
        self.assertEqual(self.ai.asked, 0)


class DailyLimitTest(GuardTest):
    def test_three_a_day_then_no_more(self):
        self.assertEqual(self.status()["left"], {"analyses": 3, "seconds": 600})
        for n in (2, 1, 0):
            self.assertEqual(self.send().status_code, 200)
            self.assertEqual(self.status()["left"]["analyses"], n)
        r = self.send()
        self.assertEqual(r.status_code, 429)
        self.assertIn("3 cooking videos", r.json()["detail"])
        self.assertEqual(self.status()["reason"], "limit")
        self.assertEqual(self.ai.asked, 3)

    def test_a_restart_does_not_reset_the_count(self):
        for _ in range(3):
            self.send()
        header = self.c.headers["Authorization"]
        buckets.clear()
        self.c = self.enterContext(TestClient(app))
        self.c.headers["Authorization"] = header
        self.assertEqual(self.send().status_code, 429)

    def test_ten_minutes_a_day_across_analyses(self):
        self.assertEqual(self.send(mp4(300), mp4(200)).status_code, 200)
        self.assertEqual(self.status()["left"], {"analyses": 2, "seconds": 100})
        r = self.send(mp4(101))
        self.assertEqual(r.status_code, 429)
        self.assertIn("1 min 40 s", r.json()["detail"])
        self.assertEqual(self.send(mp4(100)).status_code, 200)
        self.assertEqual(self.status()["reason"], "limit")

    def test_one_cook_longer_than_the_day_allows_is_never_accepted(self):
        self.assertEqual(self.send(mp4(601)).status_code, 422)
        self.assertEqual(self.send(*[mp4(150)] * 5).status_code, 422)
        self.assertEqual(self.status()["left"]["analyses"], 3)

    def test_the_file_decides_its_length_not_its_header(self):
        self.assertEqual(self.send(mp4(3600, claims=5)).status_code, 422)
        self.assertEqual(self.ai.asked, 0)

    def test_a_video_that_cannot_be_measured_is_refused(self):
        r = self.send(b"not a video")
        self.assertEqual(r.status_code, 422)
        self.assertIn("length", r.json()["detail"])
        webm = self.c.post(f"/v1/cook/analyze?id={uuid4()}", files={"video": ("a.webm", mp4(5), "video/webm")})
        self.assertEqual(webm.status_code, 415)
        self.assertEqual(self.ai.asked, 0)

    def test_each_account_has_its_own_limit(self):
        for _ in range(3):
            self.send()
        self.sign_in()
        self.assertEqual(self.send().status_code, 200)

    def test_a_new_day_starts_again_at_midnight_in_india(self):
        for _ in range(3):
            self.send()
        with patch.object(cook_guard, "now", return_value=cook_guard.now() + 86400):
            self.assertEqual(self.send().status_code, 200)
        for clock, day in ((1766341799, "2025-12-21"), (1766341800, "2025-12-22")):
            with patch.object(cook_guard, "now", return_value=clock):
                self.assertEqual(cook_guard.today(), day)

    def test_the_last_slot_goes_to_one_of_two_simultaneous_requests(self):
        self.send(), self.send()
        self.ai.gate = threading.Event()
        got = []
        both = [threading.Thread(target=lambda: got.append(self.send().status_code)) for _ in range(2)]
        for t in both:
            t.start()
        until(lambda: got)
        self.ai.gate.set()
        for t in both:
            t.join()
        self.assertEqual(sorted(got), [200, 429])
        self.assertEqual(self.ai.asked, 3)


class SpendingTest(GuardTest):
    def test_the_whole_app_stops_at_the_limit(self):
        self.ai.price = self.ai.bill = 0.30
        for _ in range(3):
            self.sign_in()
            self.assertEqual(self.send().status_code, 200)
        self.sign_in()
        r = self.send()
        self.assertEqual(r.status_code, 503)
        self.assertEqual(self.ai.asked, 3)
        self.assertLessEqual(self.spent(), 1)
        self.assertEqual(self.status()["left"]["analyses"], 3, "the person should not lose an analysis to this")

    def test_the_most_it_could_cost_is_held_before_asking_and_settled_after(self):
        held = []
        self.ai.on_ask = lambda: held.append(self.spent())
        self.send()
        self.assertEqual((held, self.spent()), ([0.10], 0.04))

    def test_the_hold_stays_when_nobody_knows_what_was_charged(self):
        self.ai.fail = httpx.ReadTimeout("slow")
        self.assertEqual(self.send().status_code, 502)
        self.assertEqual(self.spent(), 0.10)
        self.ai.fail, self.ai.bill = None, None
        self.send()
        self.assertEqual(self.spent(), 0.20)

    def test_a_long_video_that_does_not_fit_what_is_left_is_refused(self):
        self.ai.bill = None
        self.ai.ceiling = lambda seconds, clips: seconds * 0.002
        self.assertEqual(self.send(mp4(400)).status_code, 200)
        self.sign_in()
        self.assertEqual(self.send(mp4(101)).status_code, 503)
        self.assertEqual(self.status()["left"], {"analyses": 3, "seconds": 600})
        self.assertEqual(self.send(mp4(100)).status_code, 200)
        self.assertEqual((self.ai.asked, self.spent()), (2, 1.0))

    def test_a_provider_that_breaks_may_still_have_charged(self):
        response = httpx.Response(500, request=httpx.Request("POST", "http://x"))
        self.ai.fail = httpx.HTTPStatusError("", request=response.request, response=response)
        self.assertEqual(self.send().status_code, 502)
        self.assertEqual((self.spent(), self.status()["left"]["analyses"]), (0.10, 2))

    def test_a_bill_above_the_promised_most_is_counted_in_full(self):
        self.ai.bill = 0.95
        self.send()
        self.assertEqual(self.spent(), 0.95)
        self.assertEqual(self.send().status_code, 503)

    def test_a_bill_that_makes_no_sense_does_not_free_any_money(self):
        for n, bill in enumerate((-5, float("nan"), float("inf"), float("-inf"), "free", True), 1):
            self.ai.bill = bill
            self.sign_in()
            self.assertEqual(self.send().status_code, 200, bill)
            self.assertEqual(round(self.spent(), 2), round(n * 0.10, 2), bill)

    def test_a_limit_of_zero_switches_video_off(self):
        with patch.object(cook_guard, "BUDGET", 0):
            self.assertEqual(self.status()["reason"], "budget")
            self.assertEqual(self.send().status_code, 503)
        self.assertEqual(self.ai.asked, 0)

    def test_a_setting_that_makes_no_sense_means_zero(self):
        for text in ("", "one", "-1", "nan", "inf"):
            with patch.dict(os.environ, {"X": text}):
                self.assertEqual(cook_guard.setting("X", 5), 0, text)
        self.assertEqual(cook_guard.setting("NOT_SET", 5), 5)

    def test_a_paid_provider_that_cannot_say_its_most_is_never_asked(self):
        for ceiling in (None, lambda *a: 0, lambda *a: float("nan")):
            with patch.object(self.ai, "ceiling", ceiling):
                self.assertEqual(self.send().status_code, 503)
        self.assertEqual(self.ai.asked, 0)

    def test_a_refusal_before_any_work_costs_nobody_anything(self):
        busy = httpx.HTTPStatusError("", request=httpx.Request("POST", "http://x"), response=httpx.Response(429))
        for fail, code in ((busy, 429), (httpx.ConnectError("down"), 502), (video_ai.NotStarted("no"), 502)):
            self.ai.fail = fail
            self.assertEqual(self.send().status_code, code)
        self.assertEqual((self.spent(), self.status()["left"]), (0, {"analyses": 3, "seconds": 600}))

    def test_simultaneous_requests_from_many_accounts_cannot_overspend(self):
        self.ai.price = self.ai.bill = 0.30
        headers = []
        for _ in range(8):
            self.sign_in()
            headers.append(dict(self.c.headers))
        buckets.clear()
        got = []
        all_at_once = [threading.Thread(target=lambda h=h: got.append(self.send(headers=h).status_code)) for h in headers]
        for t in all_at_once:
            t.start()
        for t in all_at_once:
            t.join()
        self.assertEqual(sorted(got), [200] * 3 + [503] * 5)
        self.assertEqual((self.ai.asked, round(self.spent(), 2)), (3, 0.90))


class RetryTest(GuardTest):
    def test_the_same_request_again_returns_the_first_answer(self):
        key = uuid4()
        first = self.send(key=key).json()
        again = self.send(key=key)
        self.assertEqual((again.status_code, again.json()), (200, first))
        self.assertEqual((self.ai.asked, self.spent()), (1, 0.04))
        self.assertEqual(self.status()["left"]["analyses"], 2)

    def test_a_third_request_can_still_be_repeated_when_none_are_left(self):
        key = uuid4()
        self.send(), self.send()
        first = self.send(key=key).json()
        self.assertEqual(self.send(key=key).json(), first)

    def test_a_second_try_while_the_first_is_running_does_not_start_another(self):
        key, got = uuid4(), []
        self.ai.gate = threading.Event()
        t = threading.Thread(target=lambda: got.append(self.send(key=key).status_code))
        t.start()
        until(lambda: self.ai.asked)
        self.assertEqual(self.c.get(f"/v1/cook/analyses/{key}").json(), {"state": "running", "result": None})
        self.assertEqual(self.send(key=key).status_code, 409)
        self.ai.gate.set()
        t.join()
        self.assertEqual((got, self.ai.asked), ([200], 1))
        self.assertEqual(self.c.get(f"/v1/cook/analyses/{key}").json()["result"]["dish_name"], "Dal 1")

    def test_two_copies_of_a_request_that_both_got_past_the_door_run_once(self):
        key, got = uuid4(), []
        self.ai.gate = threading.Event()
        with patch.object(cook_guard, "before_upload", return_value=None):
            t = threading.Thread(target=lambda: got.append(self.send(key=key).json()))
            t.start()
            until(lambda: self.ai.asked)
            self.assertEqual(self.send(key=key).status_code, 409)
            self.ai.gate.set()
            t.join()
            self.assertEqual(self.send(key=key).json(), got[0])
        self.assertEqual((self.ai.asked, self.status()["left"]["analyses"]), (1, 2))

    def test_a_failed_try_can_be_repeated_and_counts_again(self):
        key, self.ai.fail = uuid4(), httpx.ReadTimeout("slow")
        self.assertEqual(self.send(key=key).status_code, 502)
        self.assertEqual(self.c.get(f"/v1/cook/analyses/{key}").json()["state"], "failed")
        self.ai.fail = None
        self.assertEqual(self.send(key=key).status_code, 200)
        self.assertEqual(self.status()["left"]["analyses"], 1)

    def test_an_analysis_cut_off_by_a_crash_is_not_running_for_ever(self):
        key = uuid4()
        self.ai.fail = httpx.ReadTimeout("the server stopped before it could say so")
        with patch.object(cook_guard, "finish"):
            self.send(key=key)
        self.ai.fail = None
        self.assertEqual(self.send(key=key).status_code, 409)
        with patch.object(cook_guard, "now", return_value=cook_guard.now() + cook_guard.LOST + 1):
            self.assertEqual(self.c.get(f"/v1/cook/analyses/{key}").json()["state"], "failed")
            self.assertEqual(self.send(key=key).status_code, 200)

    def test_an_unexpected_error_does_not_leave_it_running(self):
        key, self.ai.fail = uuid4(), RuntimeError("bug")
        with self.assertRaises(RuntimeError):
            self.send(key=key)
        self.assertEqual(self.c.get(f"/v1/cook/analyses/{key}").json()["state"], "failed")

    def test_an_answer_is_private_to_the_account(self):
        key = uuid4()
        self.send(key=key)
        self.sign_in()
        self.assertEqual(self.c.get(f"/v1/cook/analyses/{key}").status_code, 404)
        self.assertEqual(self.send(key=key).json()["dish_name"], "Dal 2")

    def test_a_request_without_an_id_is_refused(self):
        r = self.c.post("/v1/cook/analyze", files={"video": ("a.mp4", mp4(5), "video/mp4")})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.ai.asked, 0)

    def test_kept_answers_go_after_a_day_or_once_the_cook_is_saved(self):
        old, new = uuid4(), uuid4()
        self.send(key=old)
        with patch.object(cook_guard, "now", return_value=cook_guard.now() + cook_guard.KEEP + 1):
            self.assertEqual(self.c.get(f"/v1/cook/analyses/{old}").status_code, 404)
            self.status()
        self.assertEqual(self.rows("select * from cook_analyses"), [])
        self.send(key=new)
        cook = {"name": "Dal", "lines": [{"ingredient": "ghee", "grams": 13}]}
        self.assertEqual(self.c.post("/v1/cooks", json=cook).status_code, 200)
        self.assertEqual(self.c.get(f"/v1/cook/analyses/{new}").status_code, 404)

    def test_the_account_export_and_deletion_cover_it(self):
        self.send()
        out = self.c.get("/v1/account/export").json()
        self.assertEqual((len(out["cook_analyses"]), out["cook_days"][0]["analyses"]), (1, 1))
        self.assertEqual(out["cook_analyses"][0]["data"]["result"]["dish_name"], "Dal 1")
        self.c.delete("/v1/account")
        self.assertEqual(self.rows("select * from cook_analyses") + self.rows("select * from cook_days"), [])
        self.assertEqual(self.spent(), 0.04, "deleting an account must not free the app's money")


class CleanupTest(GuardTest):
    def pending(self):
        return [r["remote"] for r in self.rows("select remote from cook_uploads order by remote")]

    def test_copies_are_written_down_before_they_can_exist_and_removed_after(self):
        seen = []
        self.ai.on_ask = lambda: seen.append(self.pending())
        self.send(mp4(5), mp4(6))
        self.assertEqual(seen, [["copy-1-0", "copy-1-1"]])
        self.assertEqual((self.pending(), self.ai.kept), ([], set()))

    def test_copies_go_when_the_analysis_fails(self):
        for fail in (httpx.ReadTimeout("slow"), ValueError("unreadable"), HTTPException(422, "no")):
            self.ai.fail = fail
            self.send(key=uuid4())
            self.assertEqual((self.pending(), self.ai.kept), ([], set()), fail)

    def test_a_copy_that_may_exist_is_deleted_even_if_the_upload_broke(self):
        def breaks(clips, prompt, schema, sending):
            sending("half-sent")
            raise httpx.ReadTimeout("cut off")

        with patch.object(self.ai, "analyze", breaks):
            self.send()
        self.assertEqual((self.ai.deletes, self.pending()), (["half-sent"], []))

    def test_a_delete_that_fails_twice_is_tried_again(self):
        self.ai.refuse_deletes = 2
        self.assertEqual(self.send().status_code, 200)
        self.assertEqual((self.ai.deletes, self.pending()), (["copy-1-0"] * 3, []))

    def test_a_delete_that_keeps_failing_stays_on_the_list_until_it_works(self):
        self.ai.refuse_deletes = 5
        out = StringIO()
        with redirect_stdout(out):
            self.assertEqual(self.send().status_code, 200, "the person still gets their list")
        self.assertEqual(self.pending(), ["copy-1-0"])
        self.assertIn("[cook] a video copy is not deleted yet", out.getvalue())
        self.assertNotIn("copy-1-0", out.getvalue())
        with patch.object(cook_guard, "now", return_value=cook_guard.now() + cook_guard.LOST + 1):
            cook_guard.sweep()
            self.assertEqual(self.pending(), ["copy-1-0"])
            cook_guard.sweep()
            cook_guard.sweep()
        self.assertEqual((self.pending(), self.ai.kept), ([], set()))

    def test_an_error_while_deleting_is_a_failed_delete(self):
        with patch.object(self.ai, "delete", side_effect=httpx.ConnectError("down")):
            self.assertEqual(self.send().status_code, 200)
        self.assertEqual(self.pending(), ["copy-1-0"])

    def test_the_sweep_leaves_a_running_analysis_alone(self):
        self.ai.on_ask = cook_guard.sweep
        self.assertEqual(self.send().status_code, 200)
        self.assertEqual(self.ai.deletes, ["copy-1-0"])

    def test_a_restart_finishes_what_a_crash_left(self):
        with db.transaction() as t:
            t.sql("insert into cook_uploads values ('left','madeup',?,0)", (cook_guard.now() - cook_guard.LOST - 1,))
        self.ai.kept.add("left")
        self.enterContext(TestClient(app))
        self.assertEqual((self.pending(), self.ai.kept), ([], set()))

    def test_a_copy_the_company_has_expired_is_dropped_from_the_list(self):
        self.ai.refuse_deletes, self.ai.expires = 99, 48 * 3600
        self.send()
        with patch.object(cook_guard, "now", return_value=cook_guard.now() + 47 * 3600):
            cook_guard.sweep()
            self.assertEqual(self.pending(), ["copy-1-0"])
        with patch.object(cook_guard, "now", return_value=cook_guard.now() + 50 * 3600):
            cook_guard.sweep()
            self.assertEqual(self.pending(), [])

    def test_a_provider_that_can_no_longer_be_loaded_keeps_its_list(self):
        self.ai.refuse_deletes = 99
        self.send()
        with (
            patch.object(video_ai, "load", side_effect=LookupError("no key")),
            patch.object(cook_guard, "now", return_value=cook_guard.now() + cook_guard.LOST + 1),
        ):
            cook_guard.sweep()
        self.assertEqual(self.pending(), ["copy-1-0"])

    def test_the_list_of_copies_names_no_account(self):
        self.ai.refuse_deletes = 99
        self.send()
        self.assertEqual(set(self.rows("select * from cook_uploads")[0]), {"remote", "provider", "created", "attempts"})

    def test_a_deleted_account_still_gets_its_copies_removed(self):
        self.ai.refuse_deletes = 3
        self.send()
        self.c.delete("/v1/account")
        with patch.object(cook_guard, "now", return_value=cook_guard.now() + cook_guard.LOST + 1):
            cook_guard.sweep()
        self.assertEqual((self.pending(), self.ai.kept), ([], set()))


class OffTest(unittest.TestCase):
    """The guard is not a way in: whatever it allows, no paid provider can be chosen."""

    def test_no_setting_reaches_a_paid_provider(self):
        for env in ({"VIDEO_AI_PROVIDER": "gemini"}, {"VIDEO_AI_PROVIDER": "sample", "COOK_DAILY_BUDGET_USD": "99"}):
            with patch.dict(os.environ, {"GEMINI_API_KEY": "k", **env}):
                try:
                    self.assertFalse(video_ai.for_server().paid)
                except HTTPException as e:
                    self.assertEqual(e.status_code, 503)


if __name__ == "__main__":
    unittest.main()
