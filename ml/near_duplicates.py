"""Find photos that are the same picture as a holdout photo, or nearly so.

    python -m ml.near_duplicates --workers 8 --recorded-by "<who, where>" \\
        --holdout var/near-dup/holdout/openimages var/near-dup/holdout/nutrition5k \\
        --train var/near-dup/train/openimages var/near-dup/train/nutrition5k

``ml.fetch_photos`` downloads those folders. Each photo gets a 64-bit difference hash (dHash): a
9x8 grey thumbnail, one bit per pair of neighbouring pixels. Resizing, recompression and light
edits leave it within a few bits; different photos differ in about half of the 64. Pairs within
MAX_DISTANCE bits are measured again with a 256-bit hash: within CONFIRM_DISTANCE bits the pair
is ``confirmed``, otherwise it is marked ``look`` for a person. (On 20 real Nutrition5k plates,
which share one background, the closest of 190 pairs of different plates was 14 bits apart on
the first hash and 65 on the second.)

Written:
  data/datasets/near-duplicate-hashes.csv   every 64-bit hash, so coverage is exact and the
                                            pairs can be recomputed without the photos
  data/datasets/near-duplicates.csv         the pairs; put same or different in ``review``.
                                            Reviews are kept when this runs again
  data/datasets/near-duplicate-runs.csv     one line per run: how many photos it hashed
  var/near-dup/pairs.html                   the pairs side by side, those to look at first

Only photos in the holdout file and the selection are hashed; anything else in the folders is
ignored. ``ml.photo_pairs`` holds the rules for what a pair means. ``ml.build_dataset plan``
then drops the training copies and ``ml.unseen_holdout check`` says what is still missing.
"""

import argparse
import csv
import html
import os
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from pathlib import Path

from PIL import Image, ImageOps

from ml import photo_pairs, unseen_holdout
from ml.photo_pairs import CONFIRM_DISTANCE, MAX_DISTANCE, close_pairs, find, hamming

__all__ = ["close_pairs", "dhash", "find", "hamming"]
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


def photo_files(folders, refs):
    """ref -> path for the wanted photos in these folders."""
    found = {}
    for folder in folders:
        for path in sorted(Path(folder).rglob("*")):
            if path.suffix.lower() in SUFFIXES and path.stem in refs:
                found[path.stem] = path
    return found


def hash_file(path, size=8):
    with Image.open(path) as im:
        return dhash(im, size)


def hash_files(files, workers=1):
    refs = sorted(files)
    paths = [files[r] for r in refs]
    if workers <= 1:
        return dict(zip(refs, map(hash_file, paths), strict=True))
    with ProcessPoolExecutor(workers) as pool:
        return dict(zip(refs, pool.map(hash_file, paths, chunksize=32), strict=True))


def confirm(rows, files, sources, previous=()):
    """Add the finer distance, the verdict and any review a person already gave."""
    reviews = {
        (p["holdout_ref"], p["other_ref"], p["other_set"]): p["review"] for p in previous
    }
    fine = {}

    def fine_hash(ref):
        if ref not in fine:
            fine[ref] = hash_file(files[ref], 16)
        return fine[ref]

    for r in rows:
        d = hamming(fine_hash(r["holdout_ref"]), fine_hash(r["other_ref"]))
        r["other_source"] = sources[r["other_ref"]]
        r["distance_256"] = d
        r["verdict"] = "confirmed" if d <= CONFIRM_DISTANCE else "look"
        r["review"] = reviews.get((r["holdout_ref"], r["other_ref"], r["other_set"]), "")
    return rows


def write_csv(path, fields, rows):
    with Path(path).open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def write_sheet(path, pairs, files, label):
    """Side-by-side page of every pair that matters: those needing a look come first."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    shown = [
        p
        for p in pairs
        if p["other_set"] == "train" or label.get(p["holdout_ref"]) == label.get(p["other_ref"])
    ]
    shown.sort(key=lambda p: (not photo_pairs.needs_look(p, label), p["other_set"] != "train"))
    out = [
        "<!doctype html><meta charset=utf-8><title>Look-alike pairs</title>",
        "<style>body{font:14px system-ui;margin:24px}img{width:380px}"
        "figure{margin:0 0 28px;border-top:1px solid #ccc;padding-top:8px}</style>",
        f"<h1>{len(shown):,} pairs</h1><p>For each pair marked <b>look</b>, write same or "
        "different in the review column of data/datasets/near-duplicates.csv.</p>",
    ]
    for p in shown:
        state = p["review"] or p["verdict"]
        title = (
            f"{state}: holdout {p['holdout_ref']} / {p['other_set']} {p['other_ref']} "
            f"({p['distance']} of 64 bits, {p['distance_256']} of 256)"
        )
        images = "".join(
            f'<img loading=lazy src="{html.escape(os.path.relpath(files[ref], path.parent))}"> '
            for ref in (p["holdout_ref"], p["other_ref"])
        )
        out.append(f"<figure><figcaption>{html.escape(title)}</figcaption>{images}</figure>")
    path.write_text("\n".join(out))
    return len(shown)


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
    p.add_argument("--out", default=str(unseen_holdout.NEAR_PAIRS))
    p.add_argument("--hashes", default=str(unseen_holdout.NEAR_HASHES))
    p.add_argument("--runs", default=str(unseen_holdout.NEAR_RUNS))
    p.add_argument("--sheet", default="var/near-dup/pairs.html")
    p.add_argument("--workers", type=int, default=1)
    p.add_argument("--recorded-by", default="ml.near_duplicates")
    p.add_argument("--holdout-csv", default=str(unseen_holdout.HOLDOUT))
    p.add_argument("--selection", default=str(unseen_holdout.SELECTION))
    a = p.parse_args(argv)
    frozen = photo_pairs.read_csv(a.holdout_csv)
    selection = photo_pairs.read_csv(a.selection)
    keys = {(r["source"], r["image_ref"]) for r in frozen}
    selected = {r["image_ref"] for r in selection}
    sources = {r["image_ref"]: r["source"] for r in [*selection, *frozen]}
    held_files = photo_files(a.holdout, {ref for _, ref in keys})
    train_files = photo_files(a.train, selected)
    holdout, train = hash_files(held_files, a.workers), hash_files(train_files, a.workers)
    files = {**train_files, **held_files}
    label = photo_pairs.labels(frozen)
    rows = confirm(find(holdout, train), files, sources, photo_pairs.read_csv(a.out))
    write_csv(
        a.hashes,
        photo_pairs.HASH_FIELDS,
        (
            {"source": sources[ref], "image_ref": ref, "dhash": f"{h:016x}"}
            for ref, h in sorted({**train, **holdout}.items())
        ),
    )
    write_csv(a.out, photo_pairs.PAIR_FIELDS, rows)
    shown = write_sheet(a.sheet, rows, files, label)
    run = record_run(a.runs, holdout, train, rows, MAX_DISTANCE, a.recorded_by, keys, selected)
    print(
        f"hashed {len(holdout):,} of {len(keys):,} holdout and {len(train):,} of "
        f"{len(selected):,} training photos; recorded: {run}"
    )
    look = sum(photo_pairs.needs_look(r, label) for r in rows)
    print(f"{len(rows):,} pairs, {look:,} to look at; {shown:,} shown in {a.sheet}")


if __name__ == "__main__":
    main()
