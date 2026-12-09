"""Zero-shot food names from the bundled CPU image encoder. No network or estimated amounts."""

from functools import lru_cache
from importlib.util import find_spec
import io
import json
from PIL import Image, ImageOps
from .food import ROOT

DIRECTORY = ROOT / "ml/plate-model"
VERSION = "CLIP ViT-B/32 · FitBuds vocabulary 1"
MEAN = (0.48145466, 0.4578275, 0.40821073)
STD = (0.26862954, 0.26130258, 0.27577711)


def available():
    return find_spec("onnxruntime") is not None and all(
        (DIRECTORY / name).is_file()
        for name in ("vision.onnx", "labels.npy", "vocabulary.json")
    )


@lru_cache(maxsize=1)
def model():
    import numpy as np
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    runtime = ort.InferenceSession(
        str(DIRECTORY / "vision.onnx"), options, providers=["CPUExecutionProvider"]
    )
    vocab = json.loads((DIRECTORY / "vocabulary.json").read_text())
    vectors = np.load(DIRECTORY / "labels.npy", allow_pickle=False)
    if vectors.shape != (len(vocab["foods"]) + len(vocab["background"]), 512):
        raise ValueError("The model and food vocabulary do not match.")
    return runtime, vocab["foods"], vectors


def suggest(jpeg):
    if not available():
        return []
    import numpy as np

    session, labels, vectors = model()
    with Image.open(io.BytesIO(jpeg)) as file:
        image = ImageOps.exif_transpose(file).convert("RGB")
    w, h = image.size
    # Whole view plus four overlapping square regions. Multiple regions may vote for one food.
    side = max(1, int(min(w, h) * 0.70))
    centered = ImageOps.fit(image, (224, 224), method=Image.Resampling.BICUBIC)
    regions = [centered]
    for x, y in ((0.28, 0.28), (0.72, 0.28), (0.28, 0.72), (0.72, 0.72)):
        x0 = max(0, min(w - side, int(w * x - side / 2)))
        y0 = max(0, min(h - side, int(h * y - side / 2)))
        regions.append(
            image.crop((x0, y0, x0 + side, y0 + side)).resize(
                (224, 224), Image.Resampling.BICUBIC
            )
        )
    batch = np.asarray(regions, dtype="float32") / 255
    batch = (batch - np.asarray(MEAN, dtype="float32")) / np.asarray(STD, dtype="float32")
    embeddings = session.run(
        ["image_embeds"], {"pixel_values": np.ascontiguousarray(batch.transpose(0, 3, 1, 2))}
    )[0]
    embeddings /= np.maximum(1e-8, np.linalg.norm(embeddings, axis=1, keepdims=True))
    scores = embeddings @ vectors.T
    findings = {}
    for i, row in enumerate(scores):
        top = int(row[: len(labels)].argmax())
        strength = float(row[top])
        background = float(row[len(labels) :].max())
        if strength >= 0.18 and strength - background >= 0.013:
            value = strength + (0.012 if i == 0 else 0)
            findings[labels[top]] = max(value, findings.get(labels[top], 0))
    return sorted(findings, key=findings.get, reverse=True)[:4]
