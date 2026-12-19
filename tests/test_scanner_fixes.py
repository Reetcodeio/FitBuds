"""Focused checks for photo-scan matching and cloud consent."""

import unittest

from api.meal_capture import cloud_consent
from api.photo_scan import match_photo


class PhotoMatchTests(unittest.TestCase):
    def test_ginger_is_a_search_fallback_not_a_confident_match(self):
        r = match_photo([("ginger", 0.9)], [], "apple-vision")
        self.assertEqual(r["route"], "search")
        self.assertEqual(r["matches"], [])
        self.assertEqual(r["search_term"], "ginger")

    def test_salt_and_sugar_route_to_search(self):
        for term in ("salt", "sugar"):
            r = match_photo([(term, 0.8)], [], "apple-vision")
            self.assertEqual(r["route"], "search")
            self.assertEqual(r["search_term"], term)

    def test_mixed_dish_label_does_not_confirm_biryani(self):
        r = match_photo([("biryani", 0.9)], [], "apple-vision")
        self.assertNotIn("biryani", [m["id"] for m in r["matches"]])
        self.assertNotEqual(r["route"], "confirm")

    def test_dal_with_rice_keeps_room_for_several_foods(self):
        r = match_photo([("rice", 0.9), ("dal", 0.6), ("ginger", 0.4)], [], "apple-vision")
        ids = [m["id"] for m in r["matches"]]
        self.assertIn("plain-rice", ids)
        self.assertLessEqual(len(r["matches"]), 3)
        self.assertIn("ginger", r["search_terms"])

    def test_no_weight_is_claimed_from_one_photo(self):
        r = match_photo([("rice", 0.9)], [], "apple-vision")
        for m in r["matches"]:
            self.assertNotIn("grams", m)
            self.assertNotIn("default_g", m)


class CloudConsentTests(unittest.TestCase):
    def test_requires_both_allow_cloud_and_share_photos(self):
        self.assertTrue(cloud_consent(True, {"share_photos": True}))
        self.assertFalse(cloud_consent(True, {"share_photos": False}))
        self.assertFalse(cloud_consent(True, {}))
        self.assertFalse(cloud_consent(False, {"share_photos": True}))
        self.assertFalse(cloud_consent(True, None))


if __name__ == "__main__":
    unittest.main()
