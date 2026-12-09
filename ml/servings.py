"""Count different scale-weighed Indian servings with matching classifier photos."""

import argparse
import csv
import hashlib
import json
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path

from PIL import Image

from api.food import LABELS

TARGET = 80_000
PHOTO_SOURCES = {"household", "shared_scan", "licensed_collection"}
FOOD_LABELS = set(LABELS) - {"not-food"}


def positive_grams(value):
    try:
        grams = Decimal(value or "")
    except (InvalidOperation, TypeError) as exc:
        raise ValueError("Invalid scale reading") from exc
    if not grams.is_finite() or grams <= 0:
        raise ValueError("Scale reading must be positive and finite")
    return grams


def scale_records(path):
    records = {}
    sources = set()
    with Path(path).open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        required = {
            "serving_id",
            "measurement_ref",
            "source_label",
            "weighed_grams",
            "method",
            "cuisine",
        }
        if not required.issubset(reader.fieldnames or ()):
            raise ValueError("Scale ledger requires " + ", ".join(sorted(required)))
        for row in reader:
            sid, ref = row["serving_id"].strip(), row["measurement_ref"].strip()
            if (
                not sid
                or not ref
                or not row["source_label"].strip()
                or sid in records
                or ref in sources
            ):
                raise ValueError(
                    f"Duplicate or missing scale-record identifier at line {reader.line_num}"
                )
            sources.add(ref)
            records[sid] = (
                ref,
                row["source_label"],
                positive_grams(row["weighed_grams"]),
                row["method"],
                row["cuisine"],
            )
    return records


def audit(rows, ledger, images):
    readings = scale_records(ledger)
    root = Path(images).resolve()
    servings, photo_owners = {}, {}
    excluded = Counter()
    by_split = Counter()
    by_food = Counter()
    kitchen_splits = {}
    for row in rows:
        sid = (row.get("serving_id") or "").strip()
        if row["label"] not in FOOD_LABELS:
            excluded["non-food or outside classifier catalog"] += 1
            continue
        if (
            row.get("cleared") != "yes"
            or row.get("reviewed") != "yes"
            or row.get("consent_active") != "yes"
            or not row.get("rights_ref", "").strip()
            or row.get("photo_type") != "closeup"
            or row.get("source") not in PHOTO_SOURCES
        ):
            excluded["photo ineligible"] += 1
            continue
        if not sid:
            excluded["no linked weighing"] += 1
            continue
        if sid not in readings:
            raise ValueError(f"Serving {sid} has no scale record")
        ref, name, grams, method, cuisine = readings[sid]
        if method != "scale" or cuisine.casefold() != "indian":
            excluded["outside measured Indian servings"] += 1
            continue
        if (
            ref != row.get("measurement_ref")
            or name != row.get("source_label")
            or positive_grams(row.get("weighed_grams")) != grams
        ):
            raise ValueError(f"Photo annotation disagrees with scale record for {sid}")
        kitchen, split = row.get("household_id"), row.get("split")
        if not kitchen or split not in {"train", "calibration", "holdout"}:
            raise ValueError(f"Missing kitchen or split for {sid}")
        if kitchen_splits.setdefault(kitchen, split) != split:
            raise ValueError(f"Kitchen assigned to two splits for {sid}")
        path = (root / row["path"]).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError(f"Missing or invalid source image for {sid}")
        with path.open("rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
        if digest != row["sha256"]:
            raise ValueError(f"Image changed for {sid}")
        if digest in photo_owners:
            if photo_owners[digest] != sid:
                raise ValueError("One photograph claimed for different servings")
            continue
        with Image.open(path) as image:
            image.verify()
        photo_owners[digest] = sid
        identity = (kitchen, split, row["label"])
        if sid in servings and servings[sid] != identity:
            raise ValueError(f"Conflicting kitchen, split or label for {sid}")
        if sid not in servings:
            servings[sid] = identity
            by_split[split] += 1
            by_food[row["label"]] += 1
    return {
        "target": TARGET,
        "unique_weighed_servings": len(servings),
        "matching_photos": len(photo_owners),
        "remaining": max(0, TARGET - len(servings)),
        "by_split": dict(sorted(by_split.items())),
        "by_food": dict(sorted(by_food.items())),
        "excluded_photo_rows": dict(excluded),
    }


def require_target(report):
    if report["unique_weighed_servings"] < TARGET:
        raise ValueError(
            f"Measured dataset incomplete: {report['unique_weighed_servings']:,} / {TARGET:,} different servings."
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest")
    parser.add_argument("ledger")
    parser.add_argument("images")
    parser.add_argument("--require-target", action="store_true")
    args = parser.parse_args()
    with open(args.manifest, newline="") as f:
        report = audit(csv.DictReader(f), args.ledger, args.images)
    print(json.dumps(report, indent=2))
    if args.require_target and report["remaining"]:
        raise SystemExit(1)
