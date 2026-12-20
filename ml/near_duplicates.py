"""Find photos that are the same picture as a holdout photo, or nearly so.

    python -m ml.near_duplicates --holdout var/plate-baseline/images \
        --train var/datasets/openimages/images --out data/datasets/near-duplicates.csv

Each photo gets a 64-bit difference hash (dHash): a 9x8 grey thumbnail, one bit per pair of
neighbouring pixels. Resizing, recompression and light edits leave it within a few bits;
different photos differ in about half of the 64. Pairs within MAX_DISTANCE bits are written
with the file names (without extension) as refs. Holdout photos are also compared with each
other, so a frozen set does not count the same plate twice.

``ml.build_dataset plan`` drops every training ref listed against a holdout photo. Run this
again whenever new training photos are downloaded. It needs the photos, so it never runs on
the indexes alone. Each run adds a row to data/datasets/near-duplicate-runs.csv saying how
many holdout photos (per source) and selected training photos it hashed, so
``ml.unseen_holdout check`` can say what has and has not been compared.
"""

import argparse
import csv
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from PIL import Image, ImageOps

from ml import unseen_holdout

MAX_DISTANCE = 6
RUN_FIELDS = [
    "run_date",
    "recorded_by",
    "openimages_holdout_photos",
    "nutrition5k_holdout_photos",
    "train_photos",
    "max_distance",
    "holdout_pairs",
    "train_pairs",
]
SUFFIXES = (".jpg", ".jpeg", ".png", ".webp")


def dhash(image, size=8):
    """Difference hash of a PIL image as an int of size*size bits."""
    grey = ImageOps.exif_transpose(image).convert("L")
    small = grey.resize((size + 1, size), Image.Resampling.LANCZOS)
    px = small.tobytes()
    bits = 0
    for y in range(size):
        row = y * (size + 1)
        for x in range(size):
            bits = (bits << 1) | (px[row + x] > px[row + x + 1])
    return bits


def hamming(a, b):
    return (a ^ b).bit_count()


def close_pairs(left, right, max_distance=MAX_DISTANCE):
    """(left ref, right ref, distance) for every pair within max_distance bits.

    Two 64-bit hashes that differ in at most 7 bits agree exactly on at least one of their
    eight bytes, so only photos sharing a byte in the same place are compared.
    """
    if not 0 <= max_distance <= 7:
        raise ValueError("max_distance must be 0-7 for the byte index")
    buckets = defaultdict(list)
    for ref, h in right.items():
        for band in range(8):
            buckets[(band, (h >> (8 * band)) & 0xFF)].append(ref)
    found = set()
    for lref, lh in left.items():
        seen = set()
        for band in range(8):
            for rref in buckets.get((band, (lh >> (8 * band)) & 0xFF), ()):
                if rref in seen or rref == lref:
                    continue
                seen.add(rref)
                d = hamming(lh, right[rref])
                if d <= max_distance:
                    found.add((lref, rref, d))
    return sorted(found)


def hash_folder(folder):
    hashes = {}
    for path in sorted(Path(folder).rglob("*")):
        if path.suffix.lower() in SUFFIXES:
            with Image.open(path) as im:
                hashes[path.stem] = dhash(im)
    return hashes


def find(holdout, train, max_distance=MAX_DISTANCE):
    """Rows for the CSV: holdout photo, other photo, which set it is in, distance."""
    rows = [
        {"holdout_ref": a, "other_ref": b, "other_set": "train", "distance": d}
        for a, b, d in close_pairs(holdout, train, max_distance)
    ]
    inside = {
        tuple(sorted((a, b))) + (d,) for a, b, d in close_pairs(holdout, holdout, max_distance)
    }
    rows += [
        {"holdout_ref": a, "other_ref": b, "other_set": "holdout", "distance": d}
        for a, b, d in sorted(inside)
    ]
    return rows


def record_run(path, holdout, train, rows, max_distance, by, keys, selected):
    """Append what this run compared: holdout photos per source, selected training photos."""
    sources = Counter(src for src, ref in keys if ref in holdout)
    pairs = Counter(r["other_set"] for r in rows)
    run = {
        "run_date": date.today().isoformat(),
        "recorded_by": by,
        "openimages_holdout_photos": sources["openimages"],
        "nutrition5k_holdout_photos": sources["nutrition5k"],
        "train_photos": len(selected & set(train)),
        "max_distance": max_distance,
        "holdout_pairs": pairs["holdout"],
        "train_pairs": pairs["train"],
    }
    path = Path(path)
    new = not path.exists()
    with path.open("a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=RUN_FIELDS)
        if new:
            w.writeheader()
        w.writerow(run)
    return run


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--holdout", nargs="+", required=True, help="Folders of holdout photos")
    p.add_argument("--train", nargs="+", default=[], help="Folders of training photos")
    p.add_argument("--out", default="data/datasets/near-duplicates.csv")
    p.add_argument("--max-distance", type=int, default=MAX_DISTANCE)
    p.add_argument("--runs", default="data/datasets/near-duplicate-runs.csv")
    p.add_argument("--recorded-by", default="ml.near_duplicates")
    p.add_argument("--holdout-csv", default="data/datasets/holdout-v1.csv")
    p.add_argument("--selection", default="data/datasets/selection.csv")
    a = p.parse_args(argv)
    holdout = {}
    for folder in a.holdout:
        holdout.update(hash_folder(folder))
    train = {}
    for folder in a.train:
        train.update(hash_folder(folder))
    rows = find(holdout, train, a.max_distance)
    with open(a.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["holdout_ref", "other_ref", "other_set", "distance"])
        w.writeheader()
        w.writerows(rows)
    keys = unseen_holdout.holdout_keys(a.holdout_csv)
    selection = Path(a.selection)
    selected = set()
    if selection.exists():
        with selection.open(newline="") as f:
            selected = {r["image_ref"] for r in csv.DictReader(f)}
    run = record_run(
        a.runs, holdout, train, rows, a.max_distance, a.recorded_by, keys, selected
    )
    print(
        f"{len(holdout):,} holdout and {len(train):,} training photos hashed; recorded: {run}"
    )


if __name__ == "__main__":
    main()
