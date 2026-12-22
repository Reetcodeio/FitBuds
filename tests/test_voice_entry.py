"""A spoken diary entry: plain rules read it, a person checks it, and only then is it saved."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from api import db, tracker
from api.voice_entry import digits, read

DAY = "2026-12-22"


def one(text):
    """The only food in an entry, as (label, grams, said)."""
    (item,) = read(text)["items"]
    return item["label"], item["grams"], item["said"]


class RulesTest(unittest.TestCase):
    def test_the_owners_sentences(self):
        self.assertEqual(read("add 150 grams of rice to lunch"), {
            "meal": "lunch", "items": [{"label": "rice", "grams": 150, "said": None}]})  # fmt: skip
        self.assertEqual(read("Add 80 g chicken in dinner")["meal"], "dinner")

    def test_weights_become_grams(self):
        for text, grams in {
            "150 g rice": 150,
            "150g rice": 150,
            "rice 150 grams.": 150,
            "1.5 kg rice": 1500,
            "2 kilos of rice": 2000,
            "8 ounces of rice": 226.8,
            "1 lb rice": 453.6,
            "1,000 g rice": 1000,
        }.items():
            self.assertEqual(one(text), ("rice", grams, None), text)

    def test_numbers_said_as_words(self):
        for text, grams in {
            "one fifty grams of rice": 150,
            "two hundred and fifty grams of rice": 250,
            "three twenty five grams of rice": 325,
            "twenty-five grams of rice": 25,
            "a hundred grams of rice": 100,
            "fifteen hundred grams of rice": 1500,
            "one thousand two hundred grams of rice": 1200,
            "half a kilo of rice": 500,
            "one and a half kilos of rice": 1500,
            "a quarter of a kilo of rice": 250,
            "a pound of rice": 453.6,
        }.items():
            self.assertEqual(one(text), ("rice", grams, None), text)

    def test_a_number_inside_a_name_stays_a_name(self):
        self.assertEqual(one("five spice powder 10 grams"), ("five spice powder", 10, None))
        self.assertEqual(digits("five spice powder and two eggs"), "five spice powder and two eggs")

    def test_what_is_not_a_weight_is_passed_on_as_said(self):
        self.assertEqual(one("2 cups of rice"), ("rice", None, "2 cups"))
        self.assertEqual(one("a tablespoon of ghee"), ("ghee", None, "1 tablespoon"))
        self.assertEqual(one("half a cup of yogurt"), ("yogurt", None, "0.5 cup"))
        self.assertEqual(one("2 eggs"), ("eggs", None, "2"))
        self.assertEqual(one("two eggs"), ("eggs", None, "2"))
        self.assertEqual(one("rice"), ("rice", None, None))

    def test_a_weight_too_large_for_one_entry_is_not_guessed_down(self):
        self.assertEqual(one("9000 g rice"), ("rice", None, "9000 g"))
        self.assertEqual(one("5 kg rice"), ("rice", 5000, None))

    def test_several_foods(self):
        got = read("150 g banana and 80 g apple, two eggs plus a cup of milk\n30 grams almonds")
        self.assertEqual(
            [(i["label"], i["grams"], i["said"]) for i in got["items"]],
            [("banana", 150, None), ("apple", 80, None), ("eggs", None, "2"), ("milk", None, "1 cup"), ("almonds", 30, None)],
        )
        self.assertEqual(len(read(", ".join(f"{n} g rice" for n in range(1, 30)))["items"]), 10)

    def test_the_and_inside_a_number_does_not_split_the_food(self):
        got = read("two hundred and fifty grams of chicken and eighty grams of beans")
        self.assertEqual([(i["label"], i["grams"]) for i in got["items"]], [("chicken", 250), ("beans", 80)])

    def test_the_meal(self):
        for text, meal in {
            "150 g rice to lunch": "lunch",
            "150 g rice in my dinner": "dinner",
            "for breakfast 150 g rice": "breakfast",
            "150 g rice as a snack": None,
            "150 g rice as snack": "snacks",
            "150 g rice for supper": "dinner",
            "150 g rice at Lunch": "lunch",
            "150 g rice": None,
        }.items():
            self.assertEqual(read(text)["meal"], meal, text)
        self.assertEqual(one("150 g rice for today's lunch")[0], "rice")

    def test_a_meal_word_in_a_food_name_is_not_the_meal(self):
        self.assertEqual(read("100 g breakfast cereal"), {
            "meal": None, "items": [{"label": "breakfast cereal", "grams": 100, "said": None}]})  # fmt: skip

    def test_two_meals_are_left_for_the_person_to_choose(self):
        got = read("200 g dal for lunch and 100 g rice for dinner")
        self.assertIsNone(got["meal"])
        self.assertEqual([i["label"] for i in got["items"]], ["dal", "rice"])

    def test_words_around_the_entry_are_dropped(self):
        for text in (
            "add 150 g rice",
            "please log 150 g of rice",
            "I had 150 g rice",
            "I just ate 150 g of some rice",
            "I'm having 150 g rice",
            "I\u2019m having 150 g rice",
            "and then add 150 g rice.",
            "150 g rice, stop listening",
            "150 g rice I'm done",
        ):
            self.assertEqual(one(text), ("rice", 150, None), text)

    def test_nothing_said_is_nothing_found(self):
        for text in ("", "  ", "to lunch", "stop listening", "add", ", ,"):
            self.assertEqual(read(text)["items"], [], text)

    def test_what_the_rules_cannot_know(self):
        """Written down so nobody takes the rules for understanding. An AI is meant to do better."""
        self.assertEqual([i["label"] for i in read("200 g mac and cheese")["items"]], ["mac", "cheese"])
        self.assertEqual(one("seven up"), ("up", None, "7"))


class RouteTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.enterContext(patch.object(db, "DB_PATH", str(Path(self.tmp.name) / "diary.sqlite")))
        self.enterContext(patch.dict(os.environ, {"OFF_LOOKUP": "0"}))
        self.c = self.enterContext(TestClient(tracker.app))
        self.c.headers["Authorization"] = "Bearer " + self.c.post("/v1/dev/session").json()["access_token"]
        self.c.get("/v1/profile")

    def hear(self, text):
        r = self.c.post("/v1/capture/voice", json={"text": text})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def diary(self):
        return self.c.get("/v1/diary?date=" + DAY).json()["entries"]

    def test_it_proposes_and_saves_nothing(self):
        got = self.hear("add 150 grams of banana to lunch")
        self.assertEqual((got["engine"], got["meal"]), ("rules", "lunch"))
        (item,) = got["items"]
        self.assertEqual((item["label"], item["grams"], item["said"]), ("banana", 150, None))
        self.assertIn("banana-fruit", [f["id"] for f in item["options"]])
        self.assertEqual(self.diary(), [])

    def test_an_app_from_before_still_gets_what_it_reads(self):
        groups = self.hear("150 g banana and 80 g apple")["items"]
        self.assertEqual([g["grams"] for g in groups], [150, 80])
        self.assertTrue(all({"label", "grams", "options"} <= set(g) for g in groups))

    def test_calories_come_from_the_food_once_the_person_confirms(self):
        got = self.hear("150 g banana for breakfast")
        entry = {"id": str(uuid4()), "date": DAY, "meal": got["meal"], "food_id": "banana-fruit",
                 "grams": got["items"][0]["grams"], "source": "search"}  # fmt: skip
        preview = self.c.post("/v1/nutrition/preview", json={"food_id": "banana-fruit", "grams": 150}).json()
        self.assertEqual(self.c.post("/v1/capture/log", json={"entries": [entry]}).status_code, 200)
        (saved,) = self.diary()
        self.assertEqual((saved["meal"], saved["grams"]), ("breakfast", 150))
        self.assertEqual(saved["nutrients"]["kcal"], preview["nutrients"]["kcal"])
        self.assertGreater(saved["nutrients"]["kcal"], 0)

    def test_no_key_sends_the_words_to_anyone(self):
        keys = {k: "not-a-real-key" for k in ("GEMINI_API_KEY", "ELEVENLABS_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY")} | {"VOICE_AI": "on"}
        outside = AssertionError("the words left the server")
        with (
            patch.dict(os.environ, {**keys, "FITBUDS_PHOTO_MODEL": "gemini-3.8-flash"}),
            patch("socket.getaddrinfo", side_effect=outside),
            patch("socket.socket.connect", side_effect=outside),
            patch("httpx.post", side_effect=outside),
        ):
            self.assertEqual(self.hear("150 g banana to lunch")["engine"], "rules")

    def test_an_empty_or_endless_entry_is_refused(self):
        self.assertEqual(self.c.post("/v1/capture/voice", json={"text": ""}).status_code, 422)
        self.assertEqual(self.c.post("/v1/capture/voice", json={"text": "x" * 651}).status_code, 422)
        self.assertEqual(self.hear("stop listening"), {"engine": "rules", "meal": None, "items": []})


if __name__ == "__main__":
    unittest.main()
