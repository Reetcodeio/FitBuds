"""Build an eligible manifest from reviewed close-ups and a frozen household plan."""

import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from PIL import Image, ImageFilter, ImageOps, ImageStat

from api.food import LABELS
from ml.servings import PHOTO_SOURCES

FIELDS = [
    "path",
    "household_id",
    "contributor_id",
    "scan_id",
    "label",
    "photo_type",
    "source",
    "rights_ref",
    "cleared",
    "consent_active",
    "split",
    "sha256",
    "dhash",
    "weight",
    "reviewed",
    "serving_id",
    "measurement_ref",
    "source_label",
    "weighed_grams",
]


def prepare(form, plan_path, root, out, cap=30):
    plan = json.loads(Path(plan_path).read_text())
    if not set(plan.values()) == {"train", "calibration", "holdout"}:
        raise ValueError("Freeze train, calibration and holdout households first.")
    root = Path(root).resolve()
    accepted = []
    seen = set()
    # Within three changed bits, at least one of four 16-bit blocks is identical.
    hash_blocks = defaultdict(list)
    counts = Counter()
    dropped = Counter()
    with open(form) as f:
        rows = list(csv.DictReader(f))
    for r in sorted(rows, key=lambda v: (v["decision"] != "corrected", v["path"])):
        hh = r["household_id"]
        label = r["label"]
        uid = r["contributor_id"]
        if hh not in plan or not hh or not uid:
            raise ValueError("Unknown household or contributor")
        if (
            r["cleared"] != "yes"
            or r["consent_active"] != "yes"
            or not r["rights_ref"]
            or r["photo_type"] != "closeup"
            or r["source"] not in PHOTO_SOURCES
            or label not in LABELS
            or r["reviewed"] != "yes"
        ):
            dropped["rights, review or scope"] += 1
            continue
        if r["decision"] not in ("corrected", "reviewed", "accepted") or (
            r["decision"] == "accepted"
            and float(r["confidence"] or 0) < 0.8
            and r["human_checked"] != "yes"
        ):
            dropped["weak label"] += 1
            continue
        path = (root / r["path"]).resolve()
        if not path.is_relative_to(root):
            raise ValueError("Path outside collection")
        if r["source"] == "shared_scan":
            from ml.eligibility import shared_record

            blob = shared_record(r)
            if (
                hashlib.sha256(blob).hexdigest()
                != hashlib.sha256(path.read_bytes()).hexdigest()
            ):
                raise ValueError("Shared photo does not match approved source")
        if counts[uid, label] >= cap and plan[hh] == "train":
            dropped["contributor cap"] += 1
            continue
        data = path.read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        with Image.open(path) as image:
            im = ImageOps.exif_transpose(image).convert("L")
            if (
                min(im.size) < 96
                or ImageStat.Stat(
                    im.resize((224, 224)).filter(ImageFilter.FIND_EDGES).crop((3, 3, 221, 221))
                ).var[0]
                < 35
            ):
                dropped["low detail"] += 1
                continue
            small = list(im.resize((9, 8)).get_flattened_data())
            dh = sum(
                (small[i] > small[i + 1]) << j
                for j, i in enumerate(i for i in range(72) if i % 9 != 8)
            )
        blocks = [(shift, (dh >> shift) & 0xFFFF) for shift in (0, 16, 32, 48)]
        if sha in seen or any(
            (dh ^ other).bit_count() <= 3 for b in blocks for other in hash_blocks[b]
        ):
            dropped["duplicate"] += 1
            continue
        for block in blocks:
            hash_blocks[block].append(dh)
        seen.add(sha)
        counts[uid, label] += 1
        accepted.append(
            {
                **{k: r[k] for k in FIELDS if k in r},
                "split": plan[hh],
                "sha256": sha,
                "dhash": f"{dh:016x}",
                "weight": 2 if r["decision"] == "corrected" else 1,
            }
        )
    with open(out, "w") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(accepted)
    print(json.dumps({"accepted": len(accepted), "excluded": dropped}))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for name in ("form", "plan", "root", "out"):
        p.add_argument(name)
    prepare(**vars(p.parse_args()))
