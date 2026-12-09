"""Deterministic ONNX interface check, unrelated to recognition accuracy."""

import hashlib
import json
from pathlib import Path

import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper

from api.food import LABELS


def make(out):
    out = Path(out)
    out.mkdir(exist_ok=True, parents=True)
    scores = np.zeros((1, 45), dtype="float32")
    scores[0, LABELS.index("yellow-dal")] = 4
    vec = np.ones((1, 128), dtype="float32") / np.sqrt(np.float32(128))
    nodes = [
        helper.make_node("Constant", [], [n], value=numpy_helper.from_array(a))
        for n, a in [("logits", scores), ("embedding", vec)]
    ]

    def value(n, d):
        return helper.make_tensor_value_info(n, TensorProto.FLOAT, d)

    model = helper.make_model(
        helper.make_graph(
            nodes,
            "development_fixture",
            [value("image", [1, 3, 224, 224])],
            [value("logits", [1, 45]), value("embedding", [1, 128])],
        ),
        opset_imports=[helper.make_opsetid("", 17)],
    )
    model.ir_version = 8
    onnx.checker.check_model(model)
    onnx.save(model, out / "model.onnx")
    (out / "model.json").write_text(
        json.dumps(
            {
                "fixture": True,
                "approved_release": False,
                "version": "onnx-fixture",
                "labels": LABELS,
                "temperature": 1,
                "sha256": hashlib.sha256((out / "model.onnx").read_bytes()).hexdigest(),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    make(Path(__file__).parent / "fixture")
