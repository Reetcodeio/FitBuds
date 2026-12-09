import hashlib
import json

import numpy as np

from api.food import CAT, LABELS


def evaluate(truth, probs, ids, latencies=None):
    y = np.asarray(truth)
    p = np.asarray(probs)
    non = len(LABELS) - 1
    if (
        p.shape != (len(y), len(LABELS))
        or len(ids) != len(y)
        or not len(y)
        or not np.isfinite(p).all()
        or np.any(p < 0)
        or not np.allclose(p.sum(1), 1, atol=1e-4)
    ):
        raise ValueError("Invalid probabilities or holdout.")
    if set(y) != set(range(len(LABELS))):
        raise ValueError("Every class must be represented on fixed holdout.")
    pred = p.argmax(1)
    food = y != non
    conf = p.max(1)
    ece = 0
    for i in range(15):
        take = (conf >= i / 15) & ((conf < (i + 1) / 15) if i < 14 else (conf <= 1))
        if take.any():
            ece += float(take.mean() * abs(conf[take].mean() - (pred[take] == y[take]).mean()))
    names = sorted({v["group"] for v in CAT.values()})
    group_scores = np.stack(
        [
            p[:, [i for i, k in enumerate(LABELS[:-1]) if CAT[k]["group"] == g]].sum(1)
            for g in names
        ],
        1,
    )
    groups = np.array([names.index(CAT[LABELS[i]]["group"]) for i in y[food]])
    confusions = {}
    for a, b in zip(y, pred, strict=True):
        if a != b:
            key = LABELS[a] + " → " + LABELS[b]
            confusions[key] = confusions.get(key, 0) + 1
    return {
        "holdout": hashlib.sha256(
            json.dumps(sorted(zip(ids, y.tolist(), strict=True))).encode()
        ).hexdigest(),
        "n": len(y),
        "top1": float((pred[food] == y[food]).mean()),
        "top3": float((np.argsort(-p[food], axis=1)[:, :3] == y[food, None]).any(1).mean()),
        "group": float((group_scores[food].argmax(1) == groups).mean()),
        "ece": ece,
        "nonfood": float((p[y == non, non] >= 0.5).mean()),
        "latency_p95_s": float(np.percentile(latencies, 95)) if latencies else None,
        "per_class": {k: float((pred[y == i] == i).mean()) for i, k in enumerate(LABELS)},
        "confusions": dict(sorted(confusions.items(), key=lambda x: -x[1])),
    }


def weighed_report(rows):
    if not rows:
        return {"n": 0, "status": "unmeasured"}
    result = {"n": len(rows)}
    for k in ("default", "calibrated", "adjusted"):
        diff = [float(r[k + "_kcal"]) - float(r["reference_kcal"]) for r in rows]
        result[k] = {
            "mae_kcal": float(np.abs(diff).mean()),
            "bias_kcal": float(np.mean(diff)),
        }
    return result
