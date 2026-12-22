"""Measure cook-mode accuracy against weighed cooking sessions.

1. Record a cooking video. Weigh every ingredient on a kitchen scale and write one row per
   addition in ml/cooking-sessions.csv (see docs/cook-mode.md).
2. Run the AI on every video:
       python -m ml.video_eval run --provider NAME --sessions ml/cooking-sessions.csv --videos path/to/videos
   This writes one prediction JSON per session to var/cook-eval/.
   A cook filmed in several clips: list the files in order, "dal-1.mov;dal-2.mov".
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
from contextlib import ExitStack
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


def protein(grams_by_key):
    return sum((ING[k]["per100"]["protein"] or 0) * g / 100 for k, g in grams_by_key.items())


def answered(truth, pred):
    """What the app would log once the person taps the best answer to each question it asked."""
    lines = [dict(x) for x in pred["lines"]]
    for q in pred.get("questions", []):
        x = lines[q["line"]]
        others = sum(
            y["grams"] or 0 for y in lines if y is not x and y["ingredient"] == x["ingredient"]
        )
        want = truth.get(x["ingredient"], 0) - others
        choices = [o["grams"] for o in q["options"]]
        if x["grams"] is not None:
            choices.append(x["grams"])  # They can leave the guess as it is.
        x["grams"] = min(choices, key=lambda g: abs(g - want))
    return predicted_grams({"lines": lines})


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
        "answered_kcal_error_pct": round(
            100 * (kcal(answered(truth, pred)) - t_kcal) / t_kcal, 1
        )
        if t_kcal
        else None,
        "questions": len(pred.get("questions", [])),
        "protein_true_g": round(protein(truth), 1),
        "protein_error_g": round(protein(answered(truth, pred)) - protein(truth), 1),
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
    after = [
        abs(r["answered_kcal_error_pct"])
        for r in results.values()
        if r["answered_kcal_error_pct"] is not None
    ]
    return {
        "median_abs_kcal_error_pct_after_questions": round(statistics.median(after), 1)
        if after
        else None,
        "within_15pct_after_questions": round(sum(e <= 15 for e in after) / n, 3) if n else None,
        "median_abs_protein_error_g": round(
            statistics.median(abs(r["protein_error_g"]) for r in results.values()), 1
        )
        if results
        else None,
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
    from api.cooking import SCHEMA, instructions, interpret
    from api.video_ai import Clip, load

    sessions = load_sessions(args.sessions)
    OUT.mkdir(parents=True, exist_ok=True)
    try:
        ai = load(args.provider)
    except LookupError as e:
        sys.exit(str(e))
    for sid, s in sessions.items():
        target = OUT / f"{sid}.json"
        if target.exists() and not args.force:
            print(f"{sid}: already predicted, skipping (use --force)")
            continue
        if not s["video"]:
            print(f"{sid}: no video_file in the CSV, skipping")
            continue
        # One cook filmed in several clips: put the file names in order, separated by ";".
        if len(s["video"].split(";")) > ai.max_clips:
            print(f"{sid}: {ai.name} takes {ai.max_clips} clip(s) per cook, skipping")
            continue
        with ExitStack() as files:
            clips = []
            for name in s["video"].split(";"):
                path = Path(args.videos) / name.strip()
                mime = mimetypes.guess_type(path.name)[0] or "video/mp4"
                clips.append(Clip(files.enter_context(path.open("rb")), mime, path.stat().st_size))
            sent = []
            try:
                raw = ai.analyze(clips, instructions(len(clips)), SCHEMA, sent.append).raw
            finally:
                for name in sent:
                    if not ai.delete(name):
                        print(f"{sid}: {ai.name} did not confirm that {name} is deleted. Delete it by hand.")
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
        pred = json.loads(f.read_text())
        if pred.get("demo") or pred.get("provider") == "sample":
            sys.exit(f"{sid}: this is the fixed demo list, not recognition. Delete {f} and run a real AI.")
        results[sid] = score_session(s["truth"], pred)
        r = results[sid]
        print(
            f"{sid}: true {r['true_kcal']} kcal, predicted {r['pred_kcal']} "
            f"({r['kcal_error_pct']:+}%), after {r['questions']} question(s) "
            f"{r['answered_kcal_error_pct']:+}%, protein {r['protein_error_g']:+} g, "
            f"fat {r['fat_error_g']:+} g, "
            f"missed {r['missed'] or '-'}"
        )
    report = {"overall": overall(results), "sessions": results}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "report.json").write_text(json.dumps(report, indent=1))
    print(json.dumps(report["overall"], indent=1))
    return report


def main(argv=None):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--sessions", required=True)
    r.add_argument("--videos", required=True)
    # Not the demo: it never looks at the video, so a score for it would mean nothing.
    r.add_argument("--provider", required=True, choices=("gemini",))
    r.add_argument("--force", action="store_true")
    s = sub.add_parser("score")
    s.add_argument("--sessions", required=True)
    a = p.parse_args(argv)
    run(a) if a.cmd == "run" else score(a)


if __name__ == "__main__":
    main()
