"""Freeze the public holdout: photos that no training photo may share.

    python -m ml.unseen_holdout freeze   # writes data/datasets/holdout-v1.csv and .json, once
    python -m ml.unseen_holdout check    # IDs, review ledger and near-duplicate coverage

Every part comes from splits the training plan never uses: ``ml.build_dataset plan`` chooses
only 'train'-split photos, and also drops every holdout photo and every training photo listed
as its near duplicate by ``ml.near_duplicates``.

1. Open Images validation and test photos, rarest class first, at most 25 per class, seed 7.
   These are the same photos as the plate-model baseline sample, so its results carry over.
   Labels follow ``ml.label_rules``.
2. Every Nutrition5k test dish with a visible class, with its weighed grams, kcal and oil, for
   mixed-meal, chicken-dish and portion checks.
3. The baseline's label audit: 30 Chicken-only and 30 Fish-only photos as ``live-chicken`` and
   ``live-fish``, review=pending, and one baseline photo of a chick with eggs.

A frozen version never changes: not its photos, not its rows. A person's decision on each
pending photo goes in holdout-v1-review.csv: ``label`` with the classes the full-size photo
shows, ``exclude`` when it should not be scored, or ``pending``, each with the evidence it
rests on (the full-size photo, a source title). ``effective_rows`` applies those decisions;
live animals and not-food never share a photo with a food class. Different photos mean a new
file (holdout-v2.csv).
"""

import argparse
import csv
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

from ml import label_rules

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/datasets"
HOLDOUT = DATA / "holdout-v1.csv"
REVIEW = DATA / "holdout-v1-review.csv"
NEAR_RUNS = DATA / "near-duplicate-runs.csv"
DECISIONS = ("label", "exclude", "pending")
FIELDS = [
    "source",
    "image_ref",
    "split",
    "class_ids",
    "primary_class",
    "category",
    "tags",
    "mixed",
    "weighed",
    "grams",
    "kcal",
    "oil_grams",
    "review",
    "notes",
]
OI_SPLITS = ("validation", "test")
N5K_SPLIT = "test"
PER_CLASS = 25
AUDIT_PER_LABEL = 30
SEED = 7
MIN_TO_MEASURE = 10


def read_csv(path):
    with Path(path).open(newline="") as f:
        return list(csv.DictReader(f))


def openimages_pairs(index_rows, splits=OI_SPLITS):
    pairs = defaultdict(set)
    for r in index_rows:
        if r["split"] in splits:
            pairs[(r["image_id"], r["split"])].add((r["class_id"], r["oi_label"]))
    return pairs


def baseline_view(pairs):
    """The baseline sampler's view: all classes, minus photos labelled only Chicken or Fish."""
    truth, left_out = {}, {}
    for key, ps in pairs.items():
        if all(m in label_rules.ANIMAL_LABELS for _, m in ps):
            left_out[key] = ps
        else:
            truth[key] = {c for c, _ in ps}
    return truth, left_out


def pick(truth, per_class, seed):
    """Up to per_class photos per class, rarest class first (as ml/plate_baseline.py)."""
    by_class = defaultdict(list)
    for key, classes in truth.items():
        for c in classes:
            by_class[c].append(key)
    rng = random.Random(seed)
    chosen = {}
    for c in sorted(by_class, key=lambda c: (len(by_class[c]), c)):
        items = sorted(by_class[c])
        rng.shuffle(items)
        have = sum(1 for k in items if k in chosen)
        for k in items:
            if have >= per_class:
                break
            if k not in chosen:
                chosen[k] = c
                have += 1
    return chosen


def audit(left_out, per_label, seed):
    """The baseline's label audit: a few photos per animal label, in the same order."""
    rng = random.Random(seed)
    picked, seen = [], set()
    for mid in sorted(label_rules.ANIMAL_LABELS):
        keys = sorted(k for k, ps in left_out.items() if any(m == mid for _, m in ps))
        rng.shuffle(keys)
        for key in [k for k in keys if k not in seen][:per_label]:
            seen.add(key)
            picked.append((key, mid))
    return picked


def row(source, ref, split, classes, primary, tax, **extra):
    tags = label_rules.photo_tags(classes, tax)
    if extra.get("weighed"):
        tags.add("weighed")
    foods = [c for c in classes if tax[c]["category"] != "Not food"]
    base = {
        "source": source,
        "image_ref": ref,
        "split": split,
        "class_ids": "|".join(sorted(classes)),
        "primary_class": primary,
        "category": tax[primary]["category"],
        "tags": "|".join(sorted(tags)),
        "mixed": int(len(foods) > 1),
        "weighed": 0,
        "grams": "",
        "kcal": "",
        "oil_grams": "",
        "review": "",
        "notes": "",
    }
    base.update(extra)
    return base


def live_animal_row(key, animals, tax, note):
    image_id, split = key
    animal = sorted(animals)[0]
    return row(
        "openimages",
        image_id,
        split,
        set(animals),
        animal,
        tax,
        review="pending",
        notes=note,
    )


def build(index_rows, n5k_rows, tax):
    """All holdout rows, in a fixed order, and counts of what was set aside."""
    pairs = openimages_pairs(index_rows)
    truth, left_out = baseline_view(pairs)
    rows, counts = [], Counter()
    for key, picked_for in sorted(pick(truth, PER_CLASS, SEED).items()):
        food, animals = label_rules.openimages_photo(pairs[key])
        if animals:
            rows.append(
                live_animal_row(key, animals, tax, "baseline photo: chicken and eggs only")
            )
            counts["baseline_photos_now_live_animal"] += 1
            continue
        primary = picked_for if picked_for in food else sorted(food)[0]
        rows.append(row("openimages", key[0], key[1], food, primary, tax))
    for key, mid in audit(left_out, AUDIT_PER_LABEL, SEED):
        _, animals = label_rules.openimages_photo(pairs[key])
        label = label_rules.ANIMAL_LABELS[mid]["label"]
        rows.append(live_animal_row(key, animals, tax, f"only Open Images label is {label}"))
    skip = label_rules.recipe_only(tax)
    for r in n5k_rows:
        if r["rgb_split"] != N5K_SPLIT:
            continue
        ingredients = json.loads(r["ingredients"])
        classes = label_rules.nutrition5k_dish(ingredients, skip)
        if not classes:
            counts["nutrition5k_test_dishes_without_visible_class"] += 1
            continue
        rows.append(
            row(
                "nutrition5k",
                r["dish_id"],
                N5K_SPLIT,
                classes,
                label_rules.heaviest(ingredients, classes),
                tax,
                weighed=1,
                grams=r["total_mass_g"],
                kcal=r["total_kcal"],
                oil_grams=label_rules.oil_grams(ingredients),
                notes=r["cafe"],
            )
        )
    counts["photos_left_out_as_live_animals"] = len(left_out)
    return rows, counts


def summarize(rows, counts, tax):
    scored = [r for r in rows if r["review"] != "pending"]
    per_class = Counter(c for r in scored for c in r["class_ids"].split("|"))
    foods = [c for c, v in tax.items() if v["category"] != "Not food"]
    return {
        "version": "v1",
        "photos": len(rows),
        "scored_now": len(scored),
        "pending_review": len(rows) - len(scored),
        "by_source": dict(sorted(Counter(r["source"] for r in rows).items())),
        "by_slice": dict(
            sorted(Counter(t for r in scored for t in r["tags"].split("|") if t).items())
        ),
        "by_category": dict(sorted(Counter(r["category"] for r in scored).items())),
        "pending_by_class": dict(
            sorted(Counter(r["class_ids"] for r in rows if r["review"] == "pending").items())
        ),
        "food_classes_with_photos": sum(1 for c in foods if per_class[c]),
        "food_classes_measurable": sum(1 for c in foods if per_class[c] >= MIN_TO_MEASURE),
        "food_classes": len(foods),
        "min_photos_to_measure_a_class": MIN_TO_MEASURE,
        "per_class": {c: per_class[c] for c in sorted(per_class)},
        "set_aside": dict(sorted(counts.items())),
    }


def load_sources():
    tax = label_rules.taxonomy()
    index_rows = read_csv(DATA / "openimages-food-index.csv")
    n5k_rows = read_csv(DATA / "nutrition5k-dishes.csv")
    return index_rows, n5k_rows, tax


def write(rows, summary, out):
    out = Path(out)
    with out.open("x", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    out.with_suffix(".json").write_text(json.dumps(summary, indent=1) + "\n")


def holdout_keys(path=HOLDOUT):
    """(source, image_ref) of every frozen holdout photo, pending ones included."""
    path = Path(path)
    if not path.exists():
        return set()
    return {(r["source"], r["image_ref"]) for r in read_csv(path)}


def problems(frozen, fresh, selection_rows, near_rows=()):
    """Reasons the frozen holdout cannot be trusted; empty when it is sound."""
    found = []
    as_text = [{k: str(v) for k, v in r.items()} for r in fresh]
    if frozen != as_text:
        found.append("the frozen holdout no longer matches the rules or the indexes")
    keys = {(r["source"], r["image_ref"]) for r in frozen}
    leaked = [k for k in ((r["source"], r["image_ref"]) for r in selection_rows) if k in keys]
    if leaked:
        found.append(f"{len(leaked)} holdout photos are in selection.csv, e.g. {leaked[0]}")
    allowed = {"openimages": set(OI_SPLITS), "nutrition5k": {N5K_SPLIT}}
    wrong = [r for r in frozen if r["split"] not in allowed.get(r["source"], set())]
    if wrong:
        found.append(f"{len(wrong)} holdout photos come from a training split")
    chosen = {r["image_ref"] for r in selection_rows}
    near = [r for r in near_rows if r["other_set"] == "train" and r["other_ref"] in chosen]
    if near:
        found.append(f"{len(near)} training photos are near duplicates of holdout photos")
    return found


def review_problems(frozen, decisions, tax):
    """Reasons the review ledger cannot be applied to the frozen holdout; empty when sound."""
    pending = {r["image_ref"] for r in frozen if r["review"] == "pending"}
    seen = Counter(d["image_ref"] for d in decisions)
    found = [f"{ref} is reviewed {n} times" for ref, n in sorted(seen.items()) if n > 1]
    for d in decisions:
        ref, kind = d["image_ref"], d["decision"]
        classes = [c for c in d["class_ids"].split("|") if c]
        if ref not in pending:
            found.append(f"{ref} is not a pending photo of the frozen holdout")
        if not d.get("evidence", "").strip():
            found.append(f"{ref}: a decision needs evidence")
        if kind not in DECISIONS:
            found.append(f"{ref}: unknown decision {kind!r}")
        elif kind != "label" and classes:
            found.append(f"{ref}: a {kind} decision takes no classes")
        elif kind == "label" and (not classes or any(c not in tax for c in classes)):
            found.append(f"{ref}: a label needs known classes, not {d['class_ids']!r}")
        elif kind == "label" and len({tax[c]["category"] == "Not food" for c in classes}) > 1:
            found.append(f"{ref}: live animals and not-food never share a photo with food")
    return found


def effective_rows(frozen, decisions, tax):
    """The frozen rows with review decisions applied; excluded photos are left out."""
    decided = {d["image_ref"]: d for d in decisions}
    out = []
    for r in frozen:
        d = decided.get(r["image_ref"]) if r["review"] == "pending" else None
        if d is None or d["decision"] == "pending":
            out.append(r)
        elif d["decision"] == "label":
            classes = set(d["class_ids"].split("|"))
            new = row(
                r["source"],
                r["image_ref"],
                r["split"],
                classes,
                sorted(classes)[0],
                tax,
                review="confirmed",
                notes=d["note"],
            )
            out.append({k: str(v) for k, v in new.items()})
    return out


def review_summary(frozen, decisions, tax):
    """What the review changed: decisions, and what is scored, pending or left out now."""
    rows = effective_rows(frozen, decisions, tax)
    s = summarize(rows, Counter(), tax)
    return {
        "reviewed": len(decisions),
        "decisions": dict(sorted(Counter(d["decision"] for d in decisions).items())),
        "labelled_as": dict(
            sorted(
                Counter(d["class_ids"] for d in decisions if d["decision"] == "label").items()
            )
        ),
        "scored_now": s["scored_now"],
        "still_pending": s["pending_review"],
        "excluded": len(frozen) - len(rows),
        "by_category": s["by_category"],
        "by_slice": s["by_slice"],
    }


def near_coverage(runs, frozen, selected):
    """What the recorded near-duplicate runs compared. Complete only when one run hashed every
    holdout photo and every selected training photo."""
    total = Counter(r["source"] for r in frozen)
    lines = []
    for run in runs:
        parts = [
            f"{src} holdout {int(run[src + '_holdout_photos']):,} of {n:,}"
            for src, n in sorted(total.items())
        ]
        lines.append(
            f"near-duplicate run {run['run_date']} ({run['recorded_by']}): "
            + ", ".join(parts)
            + f", selected training {int(run['train_photos']):,} of {selected:,}; pairs within "
            f"{run['max_distance']} bits: {run['holdout_pairs']} inside the holdout, "
            f"{run['train_pairs']} with training"
        )
    complete = any(
        int(run["train_photos"]) >= selected
        and all(int(run[src + "_holdout_photos"]) >= n for src, n in total.items())
        for run in runs
    )
    lines.append(
        "cross-set near-duplicate check: "
        + (
            "complete"
            if complete
            else "NOT complete; no run has compared every holdout photo with the training photos"
        )
    )
    return lines, complete


def main(argv=None):
    p = argparse.ArgumentParser(description="Freeze or check the public holdout.")
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("freeze")
    f.add_argument("--out", default=str(HOLDOUT))
    c = sub.add_parser("check")
    c.add_argument("--holdout", default=str(HOLDOUT))
    c.add_argument("--selection", default=str(DATA / "selection.csv"))
    c.add_argument("--near-duplicates", default=str(DATA / "near-duplicates.csv"))
    c.add_argument("--review", default=str(REVIEW))
    c.add_argument("--near-runs", default=str(NEAR_RUNS))
    a = p.parse_args(argv)
    index_rows, n5k_rows, tax = load_sources()
    rows, counts = build(index_rows, n5k_rows, tax)
    summary = summarize(rows, counts, tax)
    if a.cmd == "freeze":
        write(rows, summary, a.out)
        print(json.dumps({k: v for k, v in summary.items() if k != "per_class"}, indent=1))
        return 0
    near_path = Path(a.near_duplicates)
    frozen, selection = read_csv(a.holdout), read_csv(a.selection)
    decisions = read_csv(a.review) if Path(a.review).exists() else []
    found = problems(
        frozen, rows, selection, read_csv(near_path) if near_path.exists() else ()
    ) + review_problems(frozen, decisions, tax)
    for line in found:
        print("problem:", line)
    if not found:
        print(
            f"holdout IDs sound: {summary['photos']:,} photos, none in selection.csv "
            "or a training split"
        )
        r = review_summary(frozen, decisions, tax)
        print("review:", json.dumps({k: v for k, v in r.items() if not k.startswith("by_")}))
    runs = read_csv(a.near_runs) if Path(a.near_runs).exists() else []
    for line in near_coverage(runs, frozen, len(selection))[0]:
        print(line)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
