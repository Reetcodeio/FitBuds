import csv
import hashlib
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from ml.servings import audit, require_target
from scripts.ios_simulator import choose_iphone


class ServingTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.ledger = self.root / "weights.csv"
        self.ledger.write_text(
            "serving_id,measurement_ref,source_label,weighed_grams,method,cuisine\n"
            "a,record1,roti,51,scale,Indian\nb,record2,roti,51,scale,Indian\n"
        )
        self.photos = []
        for i in range(3):
            path = self.root / f"{i}.png"
            Image.new("RGB", (32, 32), (120, 30 + i, 50)).save(path)
            self.photos.append(
                dict(
                    path=path.name,
                    sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                    label="roti",
                    source_label="roti",
                    serving_id="a",
                    measurement_ref="record1",
                    weighed_grams="51.0",
                    source="household",
                    household_id="h",
                    split="train",
                    cleared="yes",
                    reviewed="yes",
                    consent_active="yes",
                    rights_ref="test",
                    photo_type="closeup",
                )
            )

    def test_equal_weight_and_alternate_views(self):
        self.photos[-1].update(serving_id="b", measurement_ref="record2")
        result = audit(self.photos + [self.photos[0]], self.ledger, self.root)
        self.assertEqual((result["unique_weighed_servings"], result["matching_photos"]), (2, 3))
        self.assertEqual(result["remaining"], 79998)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            require_target(result)

    def test_conflicts_and_unverified_items(self):
        self.assertEqual(
            audit([dict(self.photos[0], consent_active="no")], self.ledger, self.root)[
                "unique_weighed_servings"
            ],
            0,
        )
        for change in [
            dict(weighed_grams="nan"),
            dict(weighed_grams="99"),
            dict(split="holdout"),
            dict(serving_id="b", measurement_ref="record2"),
            dict(sha256="0" * 64),
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                audit([self.photos[0], dict(self.photos[0], **change)], self.ledger, self.root)
        with self.ledger.open("a") as f:
            csv.writer(f).writerow(["c", "record1", "roti", "51", "scale", "Indian"])
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            audit([], self.ledger, self.root)

    def test_iphone_and_runtime(self):
        r = "com.apple.CoreSimulator.SimRuntime.iOS-26-4"
        d = {
            r: [
                dict(name="iPhone 17 Pro", udid="P", state="Shutdown", isAvailable=True),
                dict(name="iPhone 17 Pro Max", udid="M", state="Booted", isAvailable=True),
            ]
        }
        runtimes = [dict(identifier=r, version="26.4", isAvailable=True)]
        self.assertEqual(choose_iphone(d, runtimes, name="iPhone 17 Pro", ios="26.4")[-1], "P")
        with self.assertRaises(RuntimeError):
            choose_iphone(d, runtimes, ios="27.1")
