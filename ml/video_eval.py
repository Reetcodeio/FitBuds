"""Measure cook-mode accuracy against weighed cooking sessions.

1. Record a cooking video. Weigh every ingredient on a kitchen scale and write one row per
   addition in ml/cooking-sessions.csv (see docs/cook-mode.md).
2. Run the AI on every video:
       python -m ml.video_eval run --sessions ml/cooking-sessions.csv --videos path/to/videos
   This writes one prediction JSON per session to var/cook-eval/.
3. Score:
       python -m ml.video_eval score --sessions ml/cooking-sessions.csv
   Prints per-session and overall errors and writes var/cook-eval/report.json.
"""

import argparse
import csv
import json
import mimetypes
import statistics
import sys
from collections import defaultdict
from pathlib import Path

from api.food import ING

OUT = Path("var/cook-eval")
FATS = {k for k, v in ING.items() if v["per100"]["fat"] and v["per100"]["fat"] > 80}


def load_sessions(path):
    sessions = defaultdict(lambda: {"truth": defaultdict(float), "video": None, "cooked": None})
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if not r.get("session_id") or r["session_id"].startswith("#"):
                continue
            s = sessions[r["session_id"]]
            s["video"] = r.get("video_file") or s["video"]
            if r.get("cooked_weight_g"):
                s["cooked"] = float(r["cooked_weight_g"])
            key = r["ingredient"].strip()
            if key == "water":
                continue
            if key not in ING:
                raise SystemExit(f"{r['session_id']}: unknown ingredient key {key!r}")
            s["truth"][key] += float(r["grams"])
    return sessions


def kcal(grams_by_key):
    return sum(ING[k]["per100"]["kcal"] * g / 100 for k, g in grams_by_key.items())


def predicted_grams(pred):
    out = defaultdict(float)
    for line in pred["lines"]:
        if line["ingredient"] and line["ingredient"] != "water" and line["grams"] is not None:
            out[line["ingredient"]] += line["grams"]
    return out


def score_session(truth, pred):
    got = predicted_grams(pred)
    t_kcal, p_kcal = kcal(truth), kcal(got)
    t_fat = sum(truth[k] for k in truth if k in FATS)
    p_fat = sum(got[k] for k in got if k in FATS)
    keys = set(truth) | set(got)
    return {
        "true_kcal": round(t_kcal, 1),
        "pred_kcal": round(p_kcal, 1),
        "kcal_error_pct": round(100 * (p_kcal - t_kcal) / t_kcal, 1) if t_kcal else None,
        "fat_true_g": round(t_fat, 1),
        "fat_pred_g": round(p_fat, 1),
        "fat_error_g": round(p_fat - t_fat, 1),
        "recall": round(len(set(truth) & set(got)) / len(truth), 3) if truth else None,
        "precision": round(len(set(truth) & set(got)) / len(got), 3) if got else None,
        "missed": sorted(set(truth) - set(got)),
        "extra": sorted(set(got) - set(truth)),
        "by_ingredient": {
            k: {"true_g": round(truth.get(k, 0), 1), "pred_g": round(got.get(k, 0), 1)}
            for k in sorted(keys)
        },
    }


def overall(results):
    errs = [
        abs(r["kcal_error_pct"]) for r in results.values() if r["kcal_error_pct"] is not None
    ]
    fat = [abs(r["fat_error_g"]) for r in results.values()]
    n = len(errs)
    return {
        "sessions": len(results),
        "median_abs_kcal_error_pct": round(statistics.median(errs), 1) if errs else None,
        "mean_abs_kcal_error_pct": round(statistics.fmean(errs), 1) if errs else None,
        "within_10pct": round(sum(e <= 10 for e in errs) / n, 3) if n else None,
        "within_20pct": round(sum(e <= 20 for e in errs) / n, 3) if n else None,
        "median_abs_fat_error_g": round(statistics.median(fat), 1) if fat else None,
        "mean_recall": round(statistics.fmean(r["recall"] for r in results.values()), 3)
        if results
        else None,
    }


def run(args):
    from api.cooking import interpret, provider

    sessions = load_sessions(args.sessions)
    OUT.mkdir(parents=True, exist_ok=True)
    ai = provider()
    for sid, s in sessions.items():
        target = OUT / f"{sid}.json"
        if target.exists() and not args.force:
            print(f"{sid}: already predicted, skipping (use --force)")
            continue
        if not s["video"]:
            print(f"{sid}: no video_file in the CSV, skipping")
            continue
        path = Path(args.videos) / s["video"]
        mime = mimetypes.guess_type(path.name)[0] or "video/mp4"
        raw = ai.analyze(path.read_bytes(), mime)
        pred = interpret(raw, {}, ai.name, ai.model)
        target.write_text(json.dumps({"raw": raw, **pred}, indent=1, ensure_ascii=False))
        print(f"{sid}: {pred['totals']['kcal']} kcal predicted with {ai.name}/{ai.model}")


def score(args):
    sessions = load_sessions(args.sessions)
    results = {}
    for sid, s in sessions.items():
        f = OUT / f"{sid}.json"
        if not f.exists():
            print(f"{sid}: no prediction yet, run the 'run' step first", file=sys.stderr)
            continue
        results[sid] = score_session(s["truth"], json.loads(f.read_text()))
        r = results[sid]
        print(
            f"{sid}: true {r['true_kcal']} kcal, predicted {r['pred_kcal']} "
            f"({r['kcal_error_pct']:+}%), fat {r['fat_error_g']:+} g, "
            f"missed {r['missed'] or '-'}"
        )
    report = {"overall": overall(results), "sessions": results}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "report.json").write_text(json.dumps(report, indent=1))
    print(json.dumps(report["overall"], indent=1))
    return report


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--sessions", required=True)
    r.add_argument("--videos", required=True)
    r.add_argument("--force", action="store_true")
    s = sub.add_parser("score")
    s.add_argument("--sessions", required=True)
    a = p.parse_args()
    run(a) if a.cmd == "run" else score(a)
