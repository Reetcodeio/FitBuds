"""Freeze the public holdout: photos that no training photo may share.

    python -m ml.unseen_holdout freeze --version v2   # writes holdout-v2.csv and .json, once
    python -m ml.unseen_holdout check    # IDs, review ledger and near-duplicate coverage

``check`` exits 0 only when everything is sound and the cross-set check is complete, 1 when it
finds a problem, and 2 when nothing is wrong but the cross-set check is not complete.

Every part comes from splits the training plan never uses: ``ml.build_dataset plan`` chooses
only 'train'-split photos, and also drops every holdout photo and every training photo listed
as its near duplicate by ``ml.near_duplicates``.

1. Open Images validation and test photos, rarest class first, at most 25 per class, seed 7.
   These are the same photos as the plate-model baseline sample, so its results carry over.
   Labels follow ``ml.label_rules``.
2. Nutrition5k dishes with a visible class, with their weighed grams, kcal and oil, for
   mixed-meal, chicken-dish and portion checks. Which dishes depends on the version, below.
3. The baseline's label audit: 30 Chicken-only and 30 Fish-only photos as ``live-chicken`` and
   ``live-fish``, review=pending, and one baseline photo of a chick with eggs.

A frozen version never changes: not its photos, not its rows. Different photos mean a new file.

- **v1** took every Nutrition5k test dish. 186 of its 680 have side-angle video but no overhead
  photo, so v1 can never be fetched, scored or compared in full. It stays as it was frozen.
- **v2** is v1 without those 186 dishes, plus every Cafe 2 dish that has an overhead photo and a
  visible class. Cafe 2 is a second cafeteria, in no official split and never used for
  training. All other rows are the same in both versions.

A person's decision on each pending photo goes in holdout-v1-review.csv: ``label`` with the
classes the full-size photo shows, ``exclude`` when it should not be scored, or ``pending``, each
with the evidence it rests on (the full-size photo, a source title). Those photos and rows are
the same in v2, so the ledger serves both. ``effective_rows`` applies the decisions; live animals
and not-food never share a photo with a food class.
"""

import argparse
import csv
import hashlib
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

from ml import label_rules, photo_pairs
from ml.photo_pairs import read_csv
from ml.sources import nutrition5k

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/datasets"
VERSIONS = ("v1", "v2")
VERSION = "v2"  # the one training avoids, ``check`` covers and models are compared on
HOLDOUT = DATA / f"holdout-{VERSION}.csv"
REVIEW = DATA / "holdout-v1-review.csv"
SELECTION = DATA / "selection.csv"
UNAVAILABLE = DATA / "unavailable-photos.csv"
NEAR_PAIRS = DATA / "near-duplicates.csv"
NEAR_RECORDS = DATA / "compared-photos.csv"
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
# The approved list to compare: holdout v2, then every photo of the training selection approved
# with it. The cross-set check is complete only when exactly these photos are accounted for, so a
# shorter selection cannot pass for a finished check. Approving another list means changing this.
PLAN_PHOTOS = 47_260
PLAN_SHA256 = "ea4086c9a509deba1f086707e985f75825fe6a2346851240437dfa04c60e8617"
LOST_STATUSES = {"404", "410", "undecodable"}  # answers that another download cannot change
N5K_SPLIT = "test"
CAFE2 = "cafe2"  # Nutrition5k's second cafeteria: in no official split
PER_CLASS = 25
AUDIT_PER_LABEL = 30
SEED = 7
MIN_TO_MEASURE = 10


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


def n5k_split(r):
    """A dish's official split, or its cafeteria when it is in none."""
    return r["rgb_split"] or r["cafe"]


def build(index_rows, n5k_rows, tax, photos=None):
    """All holdout rows, in a fixed order, and counts of what was set aside.

    Without ``photos`` this is v1. With the dishes that have an overhead photo it is v2: test
    dishes that have one, then every Cafe 2 dish that has one.
    """
    splits = (N5K_SPLIT,) if photos is None else (N5K_SPLIT, CAFE2)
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
        split = n5k_split(r)
        if split not in splits:
            continue
        ingredients = json.loads(r["ingredients"])
        classes = label_rules.nutrition5k_dish(ingredients, skip)
        if not classes:
            counts[f"nutrition5k_{split}_dishes_without_visible_class"] += 1
            continue
        if photos is not None and r["dish_id"] not in photos:
            counts[f"nutrition5k_{split}_dishes_without_overhead_photo"] += 1
            continue
        rows.append(
            row(
                "nutrition5k",
                r["dish_id"],
                split,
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


def summarize(rows, counts, tax, version=VERSION):
    scored = [r for r in rows if r["review"] != "pending"]
    per_class = Counter(c for r in scored for c in r["class_ids"].split("|"))
    foods = [c for c, v in tax.items() if v["category"] != "Not food"]
    return {
        "version": version,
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


def build_version(version, index_rows, n5k_rows, tax):
    photos = None if version == "v1" else set(nutrition5k.overhead_photos())
    return build(index_rows, n5k_rows, tax, photos)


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
    allowed = {"openimages": set(OI_SPLITS), "nutrition5k": {N5K_SPLIT, CAFE2}}
    wrong = [r for r in frozen if r["split"] not in allowed.get(r["source"], set())]
    if wrong:
        found.append(f"{len(wrong)} holdout photos come from a training split")
    chosen = {r["image_ref"] for r in selection_rows}
    near = photo_pairs.training_copies(near_rows) & chosen
    if near:
        found.append(f"{len(near)} training photos are near duplicates of holdout photos")
    return found


def without_photo(rows, photos):
    """Nutrition5k dishes in these rows that have no overhead photo to fetch."""
    return sorted(
        r["image_ref"]
        for r in rows
        if r["source"] == "nutrition5k" and r["image_ref"] not in photos
    )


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


def plan_digest(holdout_rows, training):
    """SHA-256 of a list to compare: the holdout's rows, then training (source, ref) keys."""

    def lines(which, photos):
        for source, ref, split in sorted(photos, key=lambda x: (x[0] != "openimages", x[1])):
            yield f"{which},{source},{split},{ref}\n"

    held = [(r["source"], r["image_ref"], r["split"]) for r in holdout_rows]
    text = "".join(lines("holdout", held))
    text += "".join(lines("train", [(source, ref, "train") for source, ref in training]))
    return hashlib.sha256(text.encode()).hexdigest()


def lost_photos(rows):
    """(source, ref) of the photos recorded as gone from their host."""
    return {(r["source"], r["image_ref"]) for r in rows if r["status"] in LOST_STATUSES}


def bad_reviews(pairs):
    """Pairs whose review is not an answer."""
    return [
        f"{p['holdout_ref']} / {p['other_ref']}: review must be same, different or empty"
        for p in pairs
        if p["review"] not in photo_pairs.REVIEWS
    ]


def pair_problems(pairs, records, holdout_rows):
    """Why a finished comparison's pairs file cannot be trusted: the hashes give other pairs.

    ``plan`` may have dropped training photos since the run, so every hashed photo that is not in
    the holdout counts as training here.
    """
    held = {r["image_ref"] for r in holdout_rows}
    hashes = {ref: int(r["dhash"], 16) for (_, ref), r in records.items()}
    fresh = photo_pairs.find(
        {k: h for k, h in hashes.items() if k in held},
        {k: h for k, h in hashes.items() if k not in held},
    )

    def key(p):
        return p["holdout_ref"], p["other_ref"], p["other_set"], int(p["distance"])

    ours, theirs = {key(p) for p in pairs}, {key(p) for p in fresh}
    if ours == theirs:
        return []
    return [
        f"near-duplicates.csv disagrees with the hashes: {len(theirs - ours)} pairs missing, "
        f"{len(ours - theirs)} extra; run ml.near_duplicates stream again"
    ]


def near_coverage(
    records, pairs, holdout_rows, selection_rows, lost=(), listed=None, blocked=False
):
    """What has been compared, photo by photo, and whether that is everything.

    Complete only when every holdout photo and every selected training photo has a record, the
    records match the MD5s the Nutrition5k bucket lists (``listed``), the photos with a record or
    recorded as ``lost`` are exactly the approved list, a person has reviewed every pair that
    could change something, and nothing else was found wrong (``blocked``).
    """
    lines, why, missing = [], ["the problems above"] * blocked, 0
    for name, rows in (("holdout", holdout_rows), ("training", selection_rows)):
        keys = [(r["source"], r["image_ref"]) for r in rows]
        total, have = Counter(k[0] for k in keys), Counter(k[0] for k in keys if k in records)
        missing += len(keys) - sum(have.values())
        lines.append(
            f"processed {name}: "
            + ", ".join(f"{src} {have[src]:,} of {n:,}" for src, n in sorted(total.items()))
        )
    if missing:
        why.append(f"{missing:,} photos not processed")
    wrong = [
        ref
        for (source, ref), r in records.items()
        if source == "nutrition5k" and listed and r["md5"] != listed.get(ref, {}).get("md5")
    ]
    if wrong:
        why.append(f"{len(wrong):,} records differ from the bucket's MD5, e.g. {min(wrong)}")
    held = {(r["source"], r["image_ref"]) for r in holdout_rows}
    training = (set(records) | set(lost)) - held
    approved = plan_digest(holdout_rows, training) == PLAN_SHA256
    own = sum(r["md5_from"] == "file" for r in records.values())
    lines.append(
        f"approved list: {len(held & set(records)) + len(training):,} of {PLAN_PHOTOS:,} photos "
        f"accounted for, {len(training & set(lost) - set(records)):,} of them lost by their host; "
        f"{len(records) - own:,} match their host's MD5, {own:,} have no published MD5"
    )
    if not missing and not approved:
        why.append("the photos processed are not the approved list")
    label = photo_pairs.labels(holdout_rows)
    look = sum(photo_pairs.needs_look(p, label) for p in pairs)
    copies = photo_pairs.training_copies(pairs)
    sources = Counter(
        {p["other_ref"]: p["other_source"] for p in pairs if p["other_ref"] in copies}.values()
    )
    cross = sum(p["other_set"] == "train" for p in pairs)
    lines.append(
        f"candidate pairs: {cross:,} with training ({len(copies):,} training photos are copies"
        + "".join(f", {src} {n:,}" for src, n in sorted(sources.items()))
        + f"), {len(pairs) - cross:,} inside the holdout "
        f"({len(photo_pairs.repeats(pairs, label)):,} repeats scored once), "
        f"{look:,} waiting for a review"
    )
    if look:
        why.append(f"{look:,} pairs waiting for a review")
    lines.append(
        "cross-set near-duplicate check: "
        + (f"NOT complete; {', '.join(why)}" if why else "complete")
    )
    return lines, not why


def main(argv=None):
    p = argparse.ArgumentParser(description="Freeze or check the public holdout.")
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("freeze")
    f.add_argument("--version", choices=VERSIONS, default=VERSION)
    f.add_argument("--out")
    c = sub.add_parser("check")
    c.add_argument("--selection", default=str(SELECTION))
    c.add_argument("--near-duplicates", default=str(NEAR_PAIRS))
    c.add_argument("--near-records", default=str(NEAR_RECORDS))
    c.add_argument("--unavailable", default=str(UNAVAILABLE))
    c.add_argument("--review", default=str(REVIEW))
    a = p.parse_args(argv)
    index_rows, n5k_rows, tax = load_sources()
    if a.cmd == "freeze":
        rows, counts = build_version(a.version, index_rows, n5k_rows, tax)
        summary = summarize(rows, counts, tax, a.version)
        write(rows, summary, a.out or DATA / f"holdout-{a.version}.csv")
        print(json.dumps({k: v for k, v in summary.items() if k != "per_class"}, indent=1))
        return 0
    photos = nutrition5k.overhead_photos()
    selection, pairs = read_csv(a.selection), read_csv(a.near_duplicates)
    records, decisions = photo_pairs.read_records(a.near_records), read_csv(a.review)
    lost_by_host = lost_photos(read_csv(a.unavailable))
    bad = complete = False
    for version in VERSIONS:
        frozen = read_csv(DATA / f"holdout-{version}.csv")
        fresh, _ = build_version(version, index_rows, n5k_rows, tax)
        current = version == VERSION
        unusable = bad_reviews(pairs) if current else []
        near = pairs if current and not unusable else ()
        found = problems(frozen, fresh, selection, near) + unusable
        # The pairs are written once every photo is recorded; until then there is nothing to match.
        photos_done = all(
            (r["source"], r["image_ref"]) in records for r in [*frozen, *selection]
        )
        if current and photos_done:
            found += pair_problems(pairs, records, frozen)
        found += review_problems(frozen, decisions, tax)
        lost = without_photo(frozen, photos)
        if current:
            if lost:
                found.append(f"{len(lost)} holdout dishes have no overhead photo: {lost[0]}")
            untrainable = without_photo(selection, photos)
            if untrainable:
                found.append(f"{len(untrainable)} selected dishes have no overhead photo")
        for line in found:
            print(f"problem in {version}:", line)
        bad = bad or bool(found)
        if not found:
            print(
                f"holdout {version} IDs sound: {len(frozen):,} photos, none in selection.csv "
                "or a training split"
            )
        if lost and not current:
            print(f"  superseded: {len(lost):,} of its dishes have no overhead photo to fetch")
        if current and not found:
            r = review_summary(frozen, decisions, tax)
            print("review:", json.dumps({k: v for k, v in r.items() if k[:3] != "by_"}))
        if current and not unusable:
            lines, complete = near_coverage(
                records, pairs, frozen, selection, lost_by_host, photos, blocked=bad
            )
            print("\n".join(lines))
    return 1 if bad else 0 if complete else 2


if __name__ == "__main__":
    sys.exit(main())
