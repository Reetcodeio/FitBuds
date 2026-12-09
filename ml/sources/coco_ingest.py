"""Bring any COCO-format food dataset into the fitness taxonomy.

Use it for MyFoodRepo-273 (CC BY 4.0, download the official release from AIcrowd), for your own
household photos labelled in CVAT or Label Studio, or for any dataset you hold a licence for.

    python -m ml.sources.coco_ingest --source myfoodrepo --license "CC BY 4.0" \\
        --annotations path/to/annotations.json --images path/to/images

Writes data/datasets/<source>-index.csv (one row per image and class) and
data/datasets/<source>-unmapped.csv (category names that need a taxonomy alias).
"""

import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

from ml.sources.nutrition5k import map_ingredient, taxonomy_lookup

ROOT = Path(__file__).resolve().parents[2]


def ingest(source, license_name, annotations, images, rights="commercial"):
    names = taxonomy_lookup()
    coco = json.loads(Path(annotations).read_text())
    cats = {}
    unmapped = Counter()
    for c in coco["categories"]:
        label = c.get("name_readable") or c["name"]
        cats[c["id"]] = (
            label,
            map_ingredient(label.replace("_", " ").replace("-", " "), names),
        )
    files = {i["id"]: i["file_name"] for i in coco["images"]}
    per_image = defaultdict(set)
    has_mask = defaultdict(bool)
    for a in coco["annotations"]:
        label, cid = cats[a["category_id"]]
        if not cid:
            unmapped[label] += 1
            continue
        per_image[a["image_id"]].add(cid)
        has_mask[(a["image_id"], cid)] |= bool(a.get("segmentation"))
    out = ROOT / f"data/datasets/{source}-index.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["path", "source", "license", "rights", "class_id", "has_mask"])
        for img, cids in per_image.items():
            path = str(Path(images) / files[img])
            for cid in sorted(cids):
                w.writerow([path, source, license_name, rights, cid, int(has_mask[(img, cid)])])
    with (ROOT / f"data/datasets/{source}-unmapped.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["category", "annotations"])
        w.writerows(unmapped.most_common())
    print(f"{len(per_image):,} images mapped; {len(unmapped)} categories need an alias")
    return len(per_image), unmapped


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--source", required=True)
    p.add_argument("--license", required=True)
    p.add_argument(
        "--rights", choices=["commercial", "share-alike", "research-only"], default="commercial"
    )
    p.add_argument("--annotations", required=True)
    p.add_argument("--images", required=True)
    a = p.parse_args()
    ingest(a.source, a.license, a.annotations, a.images, a.rights)
