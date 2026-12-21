"""Rules for pairs of look-alike photos. No photos and no image library are needed here.

``ml.near_duplicates`` hashes photos and writes the pairs; ``ml.build_dataset`` and
``ml.unseen_holdout`` read them with the same rules:

- a pair is a **copy** only when a person marked it ``same``. The finer hash suggests an answer
  (``confirmed`` or ``look``); it never decides;
- a pair **needs a look** until a person has marked it, whatever the hash suggests, if the
  answer would change something: a training photo, or two holdout photos with the same labels;
- two holdout photos with different labels are never repeats. Nutrition5k scans a plate again
  after every added item, so its look-alikes are usually different weighed meals.

One record is kept for every photo compared: its size, its MD5 (``host`` when it equals the one
its host publishes, ``file`` when the host publishes none), its SHA-256 and its 64-bit hash. The
photo itself can go; its record shows what was compared and lets every pair be found again.
"""

import csv
import os
from collections import defaultdict
from pathlib import Path

MAX_DISTANCE = 6
CONFIRM_DISTANCE = 40  # of 256 bits
REVIEWS = ("", "same", "different")
RECORD_FIELDS = ["source", "image_ref", "bytes", "md5", "md5_from", "sha256", "dhash"]
HEX_LENGTHS = {"md5": 32, "sha256": 64, "dhash": 16}
PAIR_FIELDS = [
    "holdout_ref",
    "other_ref",
    "other_set",
    "other_source",
    "distance",
    "distance_256",
    "verdict",
    "review",
]


def read_csv(path):
    path = Path(path)
    if not path.exists():
        return []
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def write_csv(path, fields, rows):
    """Replace the file in one step, so a crash leaves the old one and never half of a new one."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name(path.name + ".new")
    with new.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
        f.flush()
        os.fsync(f.fileno())
    new.replace(path)


def is_record(r):
    """Is this a whole record? A line cut short by a crash is not."""
    if None in r.values() or None in r or set(RECORD_FIELDS) - set(r):
        return False
    whole = all(
        len(r[k]) == n and not set(r[k]) - set("0123456789abcdef")
        for k, n in HEX_LENGTHS.items()
    )
    return whole and r["bytes"].isdecimal() and r["md5_from"] in ("host", "file")


def read_records(path):
    """(source, image_ref) -> record. Broken lines do not count; a later line wins."""
    return {(r["source"], r["image_ref"]): r for r in read_csv(path) if is_record(r)}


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


def find(holdout, train, max_distance=MAX_DISTANCE):
    """Pairs of a holdout photo with a training photo, then pairs inside the holdout."""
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


def is_copy(pair):
    """Has a person said this pair is the same picture?"""
    review = pair.get("review") or ""
    if review not in REVIEWS:
        raise ValueError(f"review must be 'same', 'different' or empty, not {review!r}")
    return review == "same"


def labels(holdout_rows):
    """What a repeat must share with the first photo: its classes and its weighed grams."""
    return {r["image_ref"]: (r.get("class_ids", ""), r.get("grams", "")) for r in holdout_rows}


def needs_look(pair, label):
    if pair.get("review"):
        return False
    if pair["other_set"] == "train":
        return True
    return label.get(pair["holdout_ref"]) == label.get(pair["other_ref"])


def training_copies(pairs):
    """Training photos that show the same picture as a holdout photo."""
    return {p["other_ref"] for p in pairs if p["other_set"] == "train" and is_copy(p)}


def repeats(pairs, label):
    """Holdout photos to leave out of scoring: the same picture and labels as a kept one."""
    dropped = set()
    inside = [p for p in pairs if p["other_set"] == "holdout" and is_copy(p)]
    for p in sorted(inside, key=lambda p: (p["holdout_ref"], p["other_ref"])):
        a, b = p["holdout_ref"], p["other_ref"]
        if a not in dropped and label.get(a) == label.get(b):
            dropped.add(b)
    return dropped
