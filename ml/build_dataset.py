"""Plan the 80,000-100,000 image fitness-tracker dataset from licence-cleared sources.

    python -m ml.build_dataset plan --min 80000 --max 100000 --per-class 900
    python -m ml.build_dataset plan --rights commercial research-only     # research prototype only

Reads every source index, keeps only sources whose rights you allow, applies the label rules
in ml/label_rules.py, keeps every evaluation photo out, balances classes with a per-class cap,
and writes:
  data/datasets/selection.csv     one row per chosen training image: source, ref, classes, split
  data/datasets/plan.json         totals, per-class counts, what was set aside and why
  docs/dataset-coverage.md        the same as a readable report, with the household shot list

Only photos from a training split are chosen. Validation and test photos, the frozen holdout
(data/datasets/holdout-v2.csv, from ml.unseen_holdout) and any training photo that is a copy of a
holdout photo (data/datasets/near-duplicates.csv, from ml.near_duplicates) never enter the
selection, nor do photos that do not exist: Nutrition5k dishes without an overhead photo
(data/datasets/nutrition5k-overhead.csv) and photos a host has lost
(data/datasets/unavailable-photos.csv, from ml.fetch_photos). These are taken out after
choosing: every other choice stays as it was, and dropping a photo never brings in one that has
not been fetched and compared.
Live-animal photos teach no food class. Holdout counts per class follow the review ledger
(data/datasets/holdout-v1-review.csv): pending and excluded photos are not scored, and a repeated
holdout photo counts once.

Images are multi-label: one photo of dal, rice and salad counts for all three classes.
"""

import argparse
import csv
import json
import random
from collections import Counter, defaultdict
from pathlib import Path

from ml import label_rules, photo_pairs, unseen_holdout
from ml.sources import nutrition5k

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/datasets"
TRAIN_SPLITS = ("train",)
# A class with fewer holdout photos than this cannot be measured with any confidence.
MIN_TO_MEASURE = 10


def taxonomy():
    return json.loads((ROOT / "data/fitness_taxonomy.json").read_text())["classes"]


def sources():
    return {s["id"]: s for s in json.loads((DATA / "sources.json").read_text())["sources"]}


def load_items(stats=None):
    """(source, image_ref) -> {"classes": set, "split": str, "weighed": bool, "boxes": bool}

    ``stats``, when given, receives what the label rules set aside: live-animal photos
    (``live_animal_photos``: ref -> classes), Nutrition5k ingredient labels that are
    recipe-only or under the visible weight (``dropped_ingredient_labels``: class -> dishes),
    and training dishes without an overhead photo (``dishes_without_photo``: their keys). Those
    dishes are returned too, so that leaving them out does not reshuffle every other choice.
    """
    stats = {} if stats is None else stats
    animals = stats.setdefault("live_animal_photos", {})
    dropped = stats.setdefault("dropped_ingredient_labels", Counter())
    no_photo = stats.setdefault("dishes_without_photo", set())
    items = defaultdict(
        lambda: {"classes": set(), "split": "", "weighed": False, "boxes": False}
    )
    oi = DATA / "openimages-food-index.csv"
    if oi.exists():
        boxed = set()
        bx = DATA / "openimages-food-boxes.csv"
        if bx.exists():
            with bx.open() as f:
                boxed = {(r["image_id"], r["class_id"]) for r in csv.DictReader(f)}
        pairs, splits = defaultdict(set), {}
        with oi.open() as f:
            for r in csv.DictReader(f):
                pairs[r["image_id"]].add((r["class_id"], r["oi_label"]))
                splits[r["image_id"]] = r["split"]
        for image_id, ps in pairs.items():
            food, live = label_rules.openimages_photo(ps)
            if live:
                animals[("openimages", image_id)] = live
                continue
            it = items[("openimages", image_id)]
            it["classes"] |= food
            it["split"] = splits[image_id]
            it["boxes"] = any((image_id, c) in boxed for c in food)
    n5k = DATA / "nutrition5k-dishes.csv"
    if n5k.exists():
        skip = label_rules.recipe_only(label_rules.taxonomy())
        photos = nutrition5k.overhead_photos()
        with n5k.open() as f:
            for r in csv.DictReader(f):
                split = unseen_holdout.n5k_split(r)
                ingredients = json.loads(r["ingredients"])
                classes = label_rules.nutrition5k_dish(ingredients, skip)
                if r["dish_id"] not in photos:
                    if not classes or split not in TRAIN_SPLITS:
                        continue
                    no_photo.add(("nutrition5k", r["dish_id"]))
                dropped.update({i["class_id"] for i in ingredients if i["class_id"]} - classes)
                if classes:
                    it = items[("nutrition5k", r["dish_id"])]
                    it["classes"] |= classes
                    it["split"] = split
                    it["weighed"] = True
    for path in sorted(DATA.glob("*-index.csv")):
        source = path.name[: -len("-index.csv")]
        if source in ("openimages-food",):
            continue
        with path.open() as f:
            for r in csv.DictReader(f):
                it = items[(source, r["path"])]
                it["classes"].add(r["class_id"])
                it["boxes"] |= r.get("has_mask") == "1"
    manifest = ROOT / "ml/dataset-manifest.csv"
    if manifest.exists():
        with manifest.open() as f:
            for r in csv.DictReader(f):
                if r.get("cleared") == "1" and r.get("label"):
                    it = items[("household", r["path"])]
                    it["classes"].add(r["label"])
                    it["split"] = r.get("split", "")
                    it["weighed"] |= bool(r.get("weighed_grams"))
    return items


def holdout_counts(path, review=None, pairs=()):
    """Scored holdout photos per class after review (pending and excluded photos not scored,
    repeats scored once) and every frozen holdout key, scored or not."""
    path = Path(path)
    if not path.exists():
        return Counter(), set()
    rows = unseen_holdout.read_csv(path)
    keys = {(r["source"], r["image_ref"]) for r in rows}
    if review and Path(review).exists():
        decisions = unseen_holdout.read_csv(review)
        rows = unseen_holdout.effective_rows(rows, decisions, label_rules.taxonomy())
    skip = photo_pairs.repeats(pairs, photo_pairs.labels(rows))
    per_class = Counter(
        c
        for r in rows
        if r["review"] != "pending" and r["image_ref"] not in skip
        for c in r["class_ids"].split("|")
    )
    return per_class, keys


def near_duplicate_refs(path):
    """Training photos that are copies of a holdout photo."""
    return photo_pairs.training_copies(photo_pairs.read_csv(path))


def training_pool(items, holdout, train_splits=TRAIN_SPLITS):
    """Photos training may use, and counts of those set aside for evaluation.

    A photo is set aside when it is in the frozen holdout or comes from any split other than a
    training split. Photos with no split at all (extra indexes) stay eligible.
    """
    pool, set_aside = {}, Counter()
    for key, it in items.items():
        if key in holdout:
            set_aside["holdout"] += 1
        elif it["split"] and it["split"] not in train_splits:
            set_aside["validation_or_test_split"] += 1
        else:
            pool[key] = it
    return pool, set_aside


def leave_out(chosen, near, lost, no_photo):
    """The chosen photos that exist and are not copies of a holdout photo, and what was dropped."""
    unseen = chosen & no_photo
    copies = {k for k in chosen - unseen if k[1] in near}
    gone = (chosen & lost) - copies - unseen
    return chosen - unseen - copies - gone, {
        "nutrition5k_without_overhead_photo": len(unseen),
        "near_duplicate_of_holdout": len(copies),
        "lost_by_host": len(gone),
    }


def household_gaps(classes, count, held, min_per_class, skip=()):
    """Food classes that still need rights-cleared household photos, by category.

    Recipe-only classes (cooking oil, spices and staples) are not photo targets and are skipped.
    """
    gaps = defaultdict(list)
    for c in classes:
        if c["id"] in skip:
            continue
        train_short = count.get(c["id"], 0) < min_per_class
        test_short = held.get(c["id"], 0) < MIN_TO_MEASURE
        if train_short or test_short:
            gaps[c["category"]].append(
                {
                    "id": c["id"],
                    "name": c["name"],
                    "train": count.get(c["id"], 0),
                    "holdout": held.get(c["id"], 0),
                    "for": "training and evaluation"
                    if train_short and test_short
                    else ("training" if train_short else "evaluation"),
                }
            )
    return dict(gaps)


def plan(args):
    reg = sources()
    allowed = {s for s, v in reg.items() if v["rights"] in args.rights}
    allowed |= {p.name[: -len("-index.csv")] for p in DATA.glob("*-index.csv")} & set(
        args.extra_sources or []
    )
    stats = {}
    pairs = photo_pairs.read_csv(args.near_duplicates)
    held, holdout = holdout_counts(args.holdout, args.holdout_review, pairs)
    lost = {(r["source"], r["image_ref"]) for r in photo_pairs.read_csv(args.unavailable)}
    loaded = {k: v for k, v in load_items(stats).items() if k[0] in allowed}
    items, set_aside = training_pool(loaded, holdout, args.train_splits)
    classes = [c for c in taxonomy() if c["category"] != "Not food"]
    by_class = defaultdict(list)
    for key, it in items.items():
        for c in it["classes"]:
            by_class[c].append(key)
    rng = random.Random(args.seed)
    # Rarest classes pick first, so scarce photos are not crowded out by common ones.
    order = sorted(classes, key=lambda c: len(by_class.get(c["id"], [])))
    chosen, count = set(), defaultdict(int)
    for c in order:
        pool = by_class.get(c["id"], [])
        # Prefer weighed and boxed photos: they teach amounts and positions, not just names.
        rng.shuffle(pool)
        pool.sort(key=lambda k: (not items[k]["weighed"], not items[k]["boxes"]))
        for key in pool:
            if count[c["id"]] >= args.per_class or len(chosen) >= args.max:
                break
            if key in chosen:
                continue
            chosen.add(key)
            for other in items[key]["classes"]:
                count[other] += 1
    no_photo = stats["dishes_without_photo"]
    chosen, left_out = leave_out(chosen, photo_pairs.training_copies(pairs), lost, no_photo)
    set_aside.update(left_out)
    count = Counter(c for key in chosen for c in items[key]["classes"])
    by_class = {c: [k for k in ks if k not in no_photo] for c, ks in by_class.items()}
    hashed = {(r["source"], r["image_ref"]) for r in photo_pairs.read_csv(args.near_hashes)}
    with (DATA / "selection.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["source", "image_ref", "split", "class_ids", "weighed", "boxes", "rights"])
        for src, ref in sorted(chosen):
            it = items[(src, ref)]
            w.writerow(
                [
                    src,
                    ref,
                    it["split"],
                    "|".join(sorted(it["classes"])),
                    int(it["weighed"]),
                    int(it["boxes"]),
                    reg.get(src, {}).get("rights", "unknown"),
                ]
            )
    # Largest source first, then by name: never in set order, which changes per process.
    per_source = Counter(src for src, _ in chosen)
    per_source = dict(sorted(per_source.items(), key=lambda kv: (-kv[1], kv[0])))
    short = [
        {
            "id": c["id"],
            "name": c["name"],
            "category": c["category"],
            "have": count.get(c["id"], 0),
            "available": len(by_class.get(c["id"], [])),
        }
        for c in classes
        if count.get(c["id"], 0) < args.min_per_class
    ]
    live = Counter(
        "|".join(sorted(v)) for k, v in stats["live_animal_photos"].items() if k[0] in allowed
    )
    result = {
        "target_images": [args.min, args.max],
        "rights_allowed": sorted(args.rights),
        "train_splits": list(args.train_splits),
        "set_aside": dict(sorted(set_aside.items())),
        "live_animal_photos": dict(sorted(live.items())),
        "ingredient_labels_dropped": dict(
            sorted(stats["dropped_ingredient_labels"].items(), key=lambda kv: (-kv[1], kv[0]))
        ),
        "min_visible_grams": label_rules.MIN_VISIBLE_GRAMS,
        "selected_images": len(chosen),
        "meets_minimum": len(chosen) >= args.min,
        "weighed_images": sum(items[k]["weighed"] for k in chosen),
        "images_with_boxes_or_masks": sum(items[k]["boxes"] for k in chosen),
        "per_source": dict(per_source),
        "classes": len(classes),
        "classes_at_or_above_minimum": len(classes) - len(short),
        "min_per_class": args.min_per_class,
        "per_class_cap": args.per_class,
        "per_class": {c["id"]: count.get(c["id"], 0) for c in classes},
        "short_classes": sorted(short, key=lambda x: (x["category"], x["have"])),
        "holdout_per_class": {c["id"]: held.get(c["id"], 0) for c in classes},
        "holdout": Path(args.holdout).name,
        "training_photos_checked_for_near_duplicates": len(chosen & hashed),
        "min_holdout_photos_to_measure": MIN_TO_MEASURE,
        "recipe_only_classes": sorted(label_rules.recipe_only(label_rules.taxonomy())),
        "needs_household_photos": household_gaps(
            classes,
            count,
            held,
            args.min_per_class,
            label_rules.recipe_only(label_rules.taxonomy()),
        ),
    }
    (DATA / "plan.json").write_text(json.dumps(result, indent=1) + "\n")
    write_report(result, classes, by_class)
    print(
        json.dumps(
            {
                k: result[k]
                for k in (
                    "selected_images",
                    "meets_minimum",
                    "weighed_images",
                    "images_with_boxes_or_masks",
                    "per_source",
                    "classes_at_or_above_minimum",
                    "classes",
                )
            },
            indent=1,
        )
    )
    return result


def write_report(r, classes, by_class):
    cats = defaultdict(list)
    for c in classes:
        cats[c["category"]].append(c)
    aside = r["set_aside"]
    live = r["live_animal_photos"]
    dropped = r["ingredient_labels_dropped"]
    lines = [
        "# Dataset coverage (generated by `python -m ml.build_dataset plan`)",
        "",
        f"Sources allowed: {', '.join(r['rights_allowed'])}. "
        f"Selected **{r['selected_images']:,}** training images "
        f"(target {r['target_images'][0]:,}–{r['target_images'][1]:,}). "
        f"Weighed: {r['weighed_images']:,}. With boxes or masks: {r['images_with_boxes_or_masks']:,}.",
        "",
        "Per source: " + ", ".join(f"{k} {v:,}" for k, v in r["per_source"].items()),
        "",
        f"{r['classes_at_or_above_minimum']} of {r['classes']} food classes have at least "
        f"{r['min_per_class']} training images. The rest need the household photo drive or a "
        "licensed source.",
        "",
        "## Rules applied",
        "",
        f"- Training uses only the {', '.join(r['train_splits'])} split of each source. Set aside: "
        f"{aside.get('holdout', 0):,} frozen holdout photos (`data/datasets/{r['holdout']}`), "
        f"{aside.get('validation_or_test_split', 0):,} other validation and test photos, and "
        f"{aside.get('near_duplicate_of_holdout', 0):,} near duplicates of holdout photos "
        "(`data/datasets/near-duplicates.csv`, written by `ml.near_duplicates` once photos are "
        "downloaded). "
        + (
            "Compared with the holdout so far: "
            f"{r['training_photos_checked_for_near_duplicates']:,} selected training photos"
            + (
                ", so near duplicates across the two sets are not ruled out yet."
                if r["training_photos_checked_for_near_duplicates"] < r["selected_images"]
                else "."
            )
        )
        + " See `data/datasets/near-duplicate-runs.csv`.",
        "- Only photos that exist are chosen. Left out: "
        f"{aside.get('nutrition5k_without_overhead_photo', 0):,} Nutrition5k training dishes "
        "without an overhead photo (`data/datasets/nutrition5k-overhead.csv` lists the dishes "
        f"that have one), and {aside.get('lost_by_host', 0):,} photos their host has lost.",
        "- Live animals are not food. Open Images photos whose only food label is Chicken or "
        "Fish teach no food class: "
        + ", ".join(f"{k} {v:,}" for k, v in live.items())
        + ". They become not-food examples only after a person confirms them.",
        f"- Nutrition5k ingredients become photo labels only at {r['min_visible_grams']:g} g or "
        "more, and never for cooking oil or spices and staples. Labels dropped (dishes): "
        + ", ".join(f"{k} {v:,}" for k, v in list(dropped.items())[:8])
        + ".",
        "",
    ]
    gaps = r["needs_household_photos"]
    lines += [
        "## Still needs rights-cleared household photos",
        "",
        f"A class is listed when it has fewer than {r['min_per_class']} training images or "
        f"fewer than {r['min_holdout_photos_to_measure']} scored holdout photos. Cooking oil and "
        "spices and staples are recipe facts rather than photo targets, so they are not listed.",
        "",
        "| Category | Classes listed | For training | For evaluation | Examples |",
        "|---|---:|---:|---:|---|",
    ]
    for cat, cs in cats.items():
        listed = gaps.get(cat, [])
        if not listed:
            continue
        train = sum(1 for g in listed if "training" in g["for"])
        test = sum(1 for g in listed if "evaluation" in g["for"])
        examples = ", ".join(g["name"] for g in listed[:6])
        lines.append(f"| {cat} | {len(listed)} of {len(cs)} | {train} | {test} | {examples} |")
    lines.append("")
    for cat, cs in cats.items():
        lines += [
            f"## {cat}",
            "",
            "| Class | Selected | Available | Holdout | Status |",
            "|---|---:|---:|---:|---|",
        ]
        for c in cs:
            have = r["per_class"][c["id"]]
            held = r["holdout_per_class"][c["id"]]
            status = "ok" if have >= r["min_per_class"] else ("none" if not have else "short")
            if held < r["min_holdout_photos_to_measure"]:
                status += ", cannot be measured"
            lines.append(
                f"| {c['name']} | {have:,} | {len(by_class.get(c['id'], [])):,} | {held:,} | "
                f"{status} |"
            )
        lines.append("")
    (ROOT / "docs/dataset-coverage.md").write_text("\n".join(lines))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    pl = sub.add_parser("plan")
    pl.add_argument("--min", type=int, default=80_000)
    pl.add_argument("--max", type=int, default=100_000)
    pl.add_argument("--per-class", type=int, default=3000)
    pl.add_argument("--min-per-class", type=int, default=150)
    pl.add_argument(
        "--rights",
        nargs="+",
        default=["commercial"],
        choices=["commercial", "share-alike", "research-only"],
    )
    pl.add_argument(
        "--extra-sources", nargs="*", help="index names from coco_ingest to include"
    )
    pl.add_argument("--seed", type=int, default=7)
    pl.add_argument("--train-splits", nargs="+", default=list(TRAIN_SPLITS))
    pl.add_argument("--holdout", default=str(unseen_holdout.HOLDOUT))
    pl.add_argument("--near-duplicates", default=str(unseen_holdout.NEAR_PAIRS))
    pl.add_argument("--near-hashes", default=str(unseen_holdout.NEAR_HASHES))
    pl.add_argument("--holdout-review", default=str(unseen_holdout.REVIEW))
    pl.add_argument("--unavailable", default=str(unseen_holdout.UNAVAILABLE))
    a = p.parse_args()
    plan(a)
