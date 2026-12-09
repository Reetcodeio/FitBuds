"""Index Open Images V7 photos that show the fitness-tracker classes.

Open Images annotations are CC BY 4.0 and its images are listed as CC BY 2.0 (Flickr).
Only human-verified positive labels (Confidence = 1) are used.

    python -m ml.sources.openimages_food index      # streams ~2.8 GB of label CSVs, writes the index
    python -m ml.sources.openimages_food download --per-class 600 --out var/datasets/openimages
    python -m ml.sources.openimages_food attribution   # author, URL and license for every downloaded image

The index lists image IDs only. Images are fetched from the public Open Images bucket.
"""

import argparse
import csv
import io
import json
import random
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
BASE = "https://storage.googleapis.com/openimages"
LABELS = {
    "train": f"{BASE}/v7/oidv7-train-annotations-human-imagelabels.csv",
    "validation": f"{BASE}/v7/oidv7-val-annotations-human-imagelabels.csv",
    "test": f"{BASE}/v7/oidv7-test-annotations-human-imagelabels.csv",
}
BOXES = {
    "train": f"{BASE}/v6/oidv6-train-annotations-bbox.csv",
    "validation": f"{BASE}/v5/validation-annotations-bbox.csv",
    "test": f"{BASE}/v5/test-annotations-bbox.csv",
}
CLASSES = f"{BASE}/v7/oidv7-class-descriptions.csv"
IMAGE_INFO = {
    "train": f"{BASE}/2018_04/train/train-images-boxable-with-rotation.csv",
    "validation": f"{BASE}/2018_04/validation/validation-images-with-rotation.csv",
    "test": f"{BASE}/2018_04/test/test-images-with-rotation.csv",
}
EXTRA_INFO = f"{BASE}/v6/oidv6-train-images-with-labels-with-rotation.csv"
IMAGE_URL = "https://open-images-dataset.s3.amazonaws.com/{split}/{image_id}.jpg"
INDEX = ROOT / "data/datasets/openimages-food-index.csv"
COUNTS = ROOT / "data/datasets/openimages-food-counts.json"
BOX_INDEX = ROOT / "data/datasets/openimages-food-boxes.csv"


def lines(url):
    with urlopen(
        Request(url, headers={"User-Agent": "ai-calorie-tracker-dataset"}), timeout=120
    ) as r:
        yield from io.TextIOWrapper(r, encoding="utf-8")


def taxonomy():
    return json.loads((ROOT / "data/fitness_taxonomy.json").read_text())["classes"]


def class_map():
    names = {}
    for row in csv.reader(lines(CLASSES)):
        if len(row) == 2 and row[0].startswith(("/m/", "/g/")):
            names.setdefault(row[1].strip().lower(), []).append(row[0])
    mids = defaultdict(set)
    for c in taxonomy():
        for alias in c["aliases"]:
            for mid in names.get(alias.lower(), []):
                mids[mid].add(c["id"])
    return mids


def index(args):
    mids = class_map()
    per_class = defaultdict(set)
    rows = 0
    INDEX.parent.mkdir(parents=True, exist_ok=True)
    with INDEX.open("w", newline="") as f:
        out = csv.writer(f)
        out.writerow(["image_id", "split", "class_id", "oi_label"])
        for split, url in LABELS.items():
            t0, seen = time.monotonic(), 0
            reader = csv.reader(lines(url))
            next(reader)
            for image_id, _source, mid, confidence in reader:
                seen += 1
                if confidence != "1" or mid not in mids:
                    continue
                for cid in mids[mid]:
                    key = (image_id, cid)
                    if key in per_class[cid]:
                        continue
                    per_class[cid].add(key)
                    out.writerow([image_id, split, cid, mid])
                    rows += 1
            print(
                f"{split}: {seen:,} labels read in {time.monotonic() - t0:.0f}s",
                file=sys.stderr,
            )
        # Bounding boxes locate each item in the photo. A box is also a verified positive.
        boxes = 0
        with BOX_INDEX.open("w", newline="") as bf:
            bw = csv.writer(bf)
            bw.writerow(
                [
                    "image_id",
                    "split",
                    "class_id",
                    "oi_label",
                    "xmin",
                    "xmax",
                    "ymin",
                    "ymax",
                    "is_group_of",
                ]
            )
            for split, url in BOXES.items():
                t0, seen = time.monotonic(), 0
                reader = csv.reader(lines(url))
                next(reader)
                for r in reader:
                    seen += 1
                    if r[2] not in mids:
                        continue
                    for cid in mids[r[2]]:
                        bw.writerow([r[0], split, cid, r[2], *r[4:8], r[10]])
                        boxes += 1
                        if (r[0], cid) not in per_class[cid]:
                            per_class[cid].add((r[0], cid))
                            out.writerow([r[0], split, cid, r[2]])
                            rows += 1
                print(
                    f"{split}: {seen:,} boxes read in {time.monotonic() - t0:.0f}s",
                    file=sys.stderr,
                )
    images = {img for s in per_class.values() for img, _ in s}
    counts = {
        "source": "Open Images V7 human-verified image-level labels (Confidence = 1)",
        "license": "Annotations CC BY 4.0 (Google). Images listed as CC BY 2.0; attribution required.",
        "matched_labels": {mid: sorted(c) for mid, c in sorted(mids.items())},
        "unique_images": len(images),
        "class_image_pairs": rows,
        "boxes": boxes,
        "images_with_boxes": len({r[0] for r in csv.reader(BOX_INDEX.open())}) - 1,
        "per_class": {
            c["id"]: len(per_class.get(c["id"], ()))
            for c in taxonomy()
            if c["id"] != "not-food"
        },
    }
    COUNTS.write_text(json.dumps(counts, indent=1) + "\n")
    print(json.dumps({k: counts[k] for k in ("unique_images", "class_image_pairs")}))


def download(args):
    """Fetch the photos chosen by ml.build_dataset (selection.csv), or a per-class sample."""
    chosen = {}
    selection = ROOT / "data/datasets/selection.csv"
    if selection.exists() and not args.ignore_selection:
        with selection.open() as f:
            for r in csv.DictReader(f):
                if r["source"] == "openimages":
                    chosen[(r["image_ref"], r["split"])] = set(r["class_ids"].split("|"))
    else:
        by_class = defaultdict(list)
        with INDEX.open() as f:
            for r in csv.DictReader(f):
                by_class[r["class_id"]].append((r["image_id"], r["split"]))
        rng = random.Random(7)
        for _cid, items in sorted(by_class.items()):
            rng.shuffle(items)
            for image_id, split in items[: args.per_class]:
                chosen.setdefault((image_id, split), set()).add(_cid)
    out = Path(args.out)
    (out / "images").mkdir(parents=True, exist_ok=True)

    def fetch(item):
        (image_id, split), _ = item
        path = out / "images" / f"{image_id}.jpg"
        if path.exists():
            return True
        try:
            with urlopen(IMAGE_URL.format(split=split, image_id=image_id), timeout=60) as r:
                data = r.read()
            from PIL import Image

            img = Image.open(io.BytesIO(data)).convert("RGB")
            img.thumbnail((args.max_side, args.max_side))
            img.save(path, quality=90)
            return True
        except Exception:  # noqa: BLE001 - a bad or missing image is skipped and reported
            return False

    ok = []
    with ThreadPoolExecutor(args.workers) as pool:
        for done in pool.map(fetch, chosen.items()):
            ok.append(done)
            if len(ok) % 1000 == 0:
                print(f"  {len(ok):,} of {len(chosen):,} photos", flush=True)
    with (out / "labels.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["path", "image_id", "split", "class_ids"])
        for ((image_id, split), cids), good in zip(chosen.items(), ok, strict=True):
            if good:
                w.writerow([f"images/{image_id}.jpg", image_id, split, "|".join(sorted(cids))])
    print(f"{sum(ok):,} of {len(ok):,} images saved to {out} (longest side {args.max_side} px)")


def attribution(args):
    out = Path(args.out)
    wanted = {r["image_id"] for r in csv.DictReader((out / "labels.csv").open())}
    found = 0
    with (out / "attribution.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["image_id", "original_url", "landing_url", "license", "author", "title"])
        for url in [*IMAGE_INFO.values(), EXTRA_INFO]:
            reader = csv.DictReader(lines(url))
            for r in reader:
                if r["ImageID"] in wanted:
                    wanted.discard(r["ImageID"])
                    found += 1
                    w.writerow(
                        [
                            r["ImageID"],
                            r["OriginalURL"],
                            r["OriginalLandingURL"],
                            r["License"],
                            r["Author"],
                            r["Title"],
                        ]
                    )
            if not wanted:
                break
    print(f"attribution for {found:,} images; {len(wanted):,} missing")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("index")
    d = sub.add_parser("download")
    d.add_argument("--per-class", type=int, default=600)
    d.add_argument("--out", default="var/datasets/openimages")
    d.add_argument("--workers", type=int, default=16)
    d.add_argument("--max-side", type=int, default=768)
    d.add_argument("--ignore-selection", action="store_true")
    a = sub.add_parser("attribution")
    a.add_argument("--out", default="var/datasets/openimages")
    args = p.parse_args()
    {"index": index, "download": download, "attribution": attribution}[args.cmd](args)
