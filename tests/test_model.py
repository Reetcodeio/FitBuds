import csv
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from api.food import LABELS, ROOT
from ml.evaluation import evaluate, weighed_report
from ml.prepare import prepare
from ml.registry import selected, transition


class Models(unittest.TestCase):
    def report(self):
        return {
            **evaluate(np.arange(45), np.eye(45), [str(i) for i in range(45)], [0.8]),
            "test_conditions": "synthetic gate test",
        }

    def test_gate_and_rollback(self):
        s = {}
        r = self.report()
        r["top1"] = 0.8
        for act in ("evaluate", "shadow", "ten", "live"):
            transition(s, act, "a", r)
        beaten = {**r, "top1": 0.81, "per_class": {**r["per_class"], "roti": 0.975}}
        transition(s, "evaluate", "regression", beaten)
        self.assertEqual(s["candidates"]["regression"]["stage"], "failed")
        with self.assertRaises(ValueError):
            transition(s, "shadow", "regression")
        new = {**r, "top1": 0.81}
        for act in ("evaluate", "shadow", "ten"):
            transition(s, act, "b", new)
        n = sum(selected(s, str(i)) == "b" for i in range(1000))
        self.assertTrue(70 < n < 130)
        transition(s, "live", "b")
        transition(s, "rollback", "a")
        self.assertEqual(s["live"], "a")
        transition(s, "evaluate", "unmeasured", {**r, "latency_p95_s": None})
        self.assertIn("latency", s["candidates"]["unmeasured"]["failures"])

    def test_onnx_interface(self):
        import onnxruntime as ort

        path = ROOT / "ml/fixture"
        self.assertTrue(json.loads((path / "model.json").read_text())["fixture"])
        s = ort.InferenceSession(str(path / "model.onnx"), providers=["CPUExecutionProvider"])
        out, emb = s.run(None, {"image": np.zeros((1, 3, 224, 224), "float32")})
        self.assertEqual(out.shape, (1, 45))
        self.assertEqual(emb.shape, (1, 128))
        self.assertEqual(LABELS[out.argmax()], "yellow-dal")

    def test_weighed(self):
        self.assertEqual(weighed_report([])["status"], "unmeasured")
        r = weighed_report(
            [dict(default_kcal=300, calibrated_kcal=270, adjusted_kcal=255, reference_kcal=250)]
        )
        self.assertEqual(r["adjusted"]["mae_kcal"], 5)

    def test_manifest(self):
        with tempfile.TemporaryDirectory() as temp:
            t = Path(temp)
            rng = np.random.default_rng(7)
            for i in range(4):
                Image.fromarray(rng.integers(0, 255, (240, 240, 3), dtype=np.uint8)).save(
                    t / f"{i}.png"
                )
            (t / "plan").write_text(
                json.dumps({"a": "train", "b": "calibration", "c": "holdout"})
            )
            base = dict(
                label="roti",
                household_id="a",
                contributor_id="u",
                photo_type="closeup",
                source="household",
                rights_ref="sample",
                cleared="yes",
                consent_active="yes",
                reviewed="yes",
                decision="corrected",
                confidence="",
                human_checked="yes",
            )
            rows = [
                dict(base, path="0.png"),
                dict(base, path="0.png"),
                dict(base, path="1.png", consent_active="no"),
                dict(base, path="2.png", household_id="b"),
                dict(base, path="3.png", household_id="c"),
            ]
            with (t / "form").open("w") as f:
                w = csv.DictWriter(f, fieldnames=rows[0])
                w.writeheader()
                w.writerows(rows)
            prepare(t / "form", t / "plan", t, t / "manifest")
            with (t / "manifest").open() as f:
                res = list(csv.DictReader(f))
            self.assertEqual({r["split"] for r in res}, {"train", "calibration", "holdout"})
            self.assertEqual(len(res), 3)
