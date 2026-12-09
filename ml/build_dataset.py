"""Plan the 80,000-100,000 image fitness-tracker dataset from licence-cleared sources.

    python -m ml.build_dataset plan --min 80000 --max 100000 --per-class 900
    python -m ml.build_dataset plan --rights commercial research-only     # research prototype only

Reads every source index, keeps only sources whose rights you allow, balances classes with a
per-class cap, and writes:
  data/datasets/selection.csv     one row per chosen image: source, image ref, classes, split
  data/datasets/plan.json         totals, per-class counts, classes still short of the minimum
  docs/dataset-coverage.md        the same as a readable report

Images are multi-label: one photo of dal, rice and salad counts for all three classes.
"""

import argparse
import csv
import json
import random
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/datasets"


def taxonomy():
    return json.loads((ROOT / "data/fitness_taxonomy.json").read_text())["classes"]


def sources():
    return {s["id"]: s for s in json.loads((DATA / "sources.json").read_text())["sources"]}


def load_items():
    """(source, image_ref) -> {"classes": set, "split": str, "weighed": bool, "boxes": bool}"""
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
        with oi.open() as f:
            for r in csv.DictReader(f):
                it = items[("openimages", r["image_id"])]
                it["classes"].add(r["class_id"])
                it["split"] = r["split"]
                it["boxes"] |= (r["image_id"], r["class_id"]) in boxed
    n5k = DATA / "nutrition5k-dishes.csv"
    if n5k.exists():
        with n5k.open() as f:
            for r in csv.DictReader(f):
                if not r["rgb_split"]:
                    continue
                classes = {i["class_id"] for i in json.loads(r["ingredients"]) if i["class_id"]}
                if classes:
                    it = items[("nutrition5k", r["dish_id"])]
                    it["classes"] |= classes
                    it["split"] = r["rgb_split"]
                    it["weighed"] = True
    for path in DATA.glob("*-index.csv"):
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


def plan(args):
    reg = sources()
    allowed = {s for s, v in reg.items() if v["rights"] in args.rights}
    allowed |= {p.name[: -len("-index.csv")] for p in DATA.glob("*-index.csv")} & set(
        args.extra_sources or []
    )
    items = {k: v for k, v in load_items().items() if k[0] in allowed}
    classes = [c for c in taxonomy() if c["id"] != "not-food"]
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
    per_source = defaultdict(int)
    for src, _ in chosen:
        per_source[src] += 1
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
    result = {
        "target_images": [args.min, args.max],
        "rights_allowed": sorted(args.rights),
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
    lines = [
        "# Dataset coverage (generated by `python -m ml.build_dataset plan`)",
        "",
        f"Sources allowed: {', '.join(r['rights_allowed'])}. "
        f"Selected **{r['selected_images']:,}** images "
        f"(target {r['target_images'][0]:,}–{r['target_images'][1]:,}). "
        f"Weighed: {r['weighed_images']:,}. With boxes or masks: {r['images_with_boxes_or_masks']:,}.",
        "",
        "Per source: " + ", ".join(f"{k} {v:,}" for k, v in r["per_source"].items()),
        "",
        f"{r['classes_at_or_above_minimum']} of {r['classes']} classes have at least "
        f"{r['min_per_class']} images. The rest need the household photo drive or a licensed source.",
        "",
    ]
    for cat, cs in cats.items():
        lines += [
            f"## {cat}",
            "",
            "| Class | Selected | Available | Status |",
            "|---|---:|---:|---|",
        ]
        for c in cs:
            have = r["per_class"][c["id"]]
            status = "ok" if have >= r["min_per_class"] else ("none" if not have else "short")
            lines.append(
                f"| {c['name']} | {have:,} | {len(by_class.get(c['id'], [])):,} | {status} |"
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
    a = p.parse_args()
    plan(a)
