"""Nutrition5k (Google Research, CC BY 4.0): real dishes with every ingredient weighed.

This is the only large public source where each photo comes with per-ingredient grams, so it
trains and tests the "which ingredients and how much" part, not just "what dish".

    python -m ml.sources.nutrition5k overhead --check   # the committed photo list is still true
    python -m ml.sources.nutrition5k overhead           # rewrite it from the bucket's listing
    python -m ml.sources.nutrition5k index
    python -m ml.sources.nutrition5k download --out var/datasets/nutrition5k

Only some dishes have an overhead photo. The official ``rgb_*_ids.txt`` splits list the dishes
with side-angle *videos*; they say nothing about overhead photos. The dataset's own README says
overhead images exist "when available", and dish_ids/README that depth (the same RealSense
capture) covers a subset of the dishes. Of 5,006 dishes, 3,490 have
``imagery/realsense_overhead/<dish>/rgb.png``. data/datasets/nutrition5k-overhead.csv lists
them with the byte size and MD5 that Cloud Storage publishes; everything that needs a photo
goes by that list, never by a split file.
"""

import argparse
import base64
import csv
import hashlib
import io
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[2]
BUCKET = "https://storage.googleapis.com/nutrition5k_dataset/nutrition5k_dataset"
OUT = ROOT / "data/datasets/nutrition5k-dishes.csv"
COUNTS = ROOT / "data/datasets/nutrition5k-counts.json"
OVERHEAD = ROOT / "data/datasets/nutrition5k-overhead.csv"
LISTING = "https://storage.googleapis.com/storage/v1/b/nutrition5k_dataset/o"
OVERHEAD_PREFIX = "nutrition5k_dataset/imagery/realsense_overhead/"
OVERHEAD_FIELDS = ["dish_id", "bytes", "md5_base64"]


def text(path):
    with urlopen(f"{BUCKET}/{path}", timeout=120) as r:
        return r.read().decode()


def overhead_url(dish_id):
    return f"{BUCKET}/imagery/realsense_overhead/{dish_id}/rgb.png"


def list_overhead(listing=LISTING):
    """Every overhead rgb.png the bucket holds now, from its public listing, sorted by dish."""
    query = {
        "prefix": OVERHEAD_PREFIX,
        "matchGlob": OVERHEAD_PREFIX + "*/rgb.png",
        "fields": "items(name,size,md5Hash),nextPageToken",
        "maxResults": "1000",
    }
    found = []
    while True:
        with urlopen(f"{listing}?{urlencode(query)}", timeout=120) as r:
            page = json.load(r)
        for item in page.get("items", []):
            dish = item["name"][len(OVERHEAD_PREFIX) :].split("/")[0]
            found.append(
                {"dish_id": dish, "bytes": item["size"], "md5_base64": item["md5Hash"]}
            )
        if not page.get("nextPageToken"):
            return sorted(found, key=lambda r: r["dish_id"])
        query["pageToken"] = page["nextPageToken"]


def overhead_photos(path=OVERHEAD):
    """dish_id -> {"bytes": int, "md5": hex} for every dish with an overhead photo."""
    with Path(path).open(newline="") as f:
        return {
            r["dish_id"]: {
                "bytes": int(r["bytes"]),
                "md5": base64.b64decode(r["md5_base64"]).hex(),
            }
            for r in csv.DictReader(f)
        }


def overhead(args):
    """Rewrite the committed photo list from the bucket, or say how the two differ."""
    live = list_overhead(args.listing)
    if not args.check:
        with Path(args.file).open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=OVERHEAD_FIELDS)
            w.writeheader()
            w.writerows(live)
        print(f"{len(live):,} overhead photos listed in {args.file}")
        return 0
    with Path(args.file).open(newline="") as f:
        ours = {r["dish_id"]: r for r in csv.DictReader(f)}
    theirs = {r["dish_id"]: r for r in live}
    gone, new = sorted(set(ours) - set(theirs)), sorted(set(theirs) - set(ours))
    changed = sorted(d for d in set(ours) & set(theirs) if ours[d] != theirs[d])
    for what, dishes in (("gone", gone), ("new", new), ("changed", changed)):
        if dishes:
            print(f"{len(dishes):,} {what}: {', '.join(dishes[:10])}")
    if gone or new or changed:
        print("overhead photo list: DIFFERS from the bucket; stop and report this")
        return 1
    size = sum(int(r["bytes"]) for r in live)
    print(f"overhead photo list: matches the bucket ({len(live):,} photos, {size:,} bytes)")
    return 0


def taxonomy_lookup():
    classes = json.loads((ROOT / "data/fitness_taxonomy.json").read_text())["classes"]
    names = {}
    for c in classes:
        for a in [c["id"].replace("-", " "), c["name"].lower(), *c["aliases"]]:
            names.setdefault(a.lower(), c["id"])
    return names


def singular(w):
    if w.endswith("oes") or w.endswith("ches"):
        return w[:-2]
    if w.endswith("ies"):
        return w[:-3] + "y"
    return w[:-1] if w.endswith("s") and not w.endswith("ss") else w


def map_ingredient(name, names):
    """Match the whole name, then the head noun (last words), then any other word."""
    words = [w for w in name.lower().replace(",", " ").split() if w]
    candidates = [" ".join(words), " ".join(map(singular, words))]
    for size in (2, 1):
        tail = words[-size:]
        candidates += [" ".join(tail), " ".join(map(singular, tail))]
    for size in (2, 1):
        for i in range(len(words) - size + 1):
            part = words[i : i + size]
            candidates += [" ".join(part), " ".join(map(singular, part))]
    for c in candidates:
        if c in names:
            return names[c]
    return None


def index(args):
    names = taxonomy_lookup()
    splits = {}
    for split in ("train", "test"):
        for d in text(f"dish_ids/splits/rgb_{split}_ids.txt").split():
            splits[d] = split
    photos = overhead_photos()
    rows, mapped, total_ingr = [], 0, 0
    per_class = {}
    for cafe in ("cafe1", "cafe2"):
        for r in csv.reader(io.StringIO(text(f"metadata/dish_metadata_{cafe}.csv"))):
            dish, kcal, mass = r[0], float(r[1]), float(r[2])
            items, ingredient_kcal = [], 0.0
            for i in range(6, len(r) - 6, 7):
                name, grams = r[i + 1], float(r[i + 2])
                cid = map_ingredient(name, names)
                items.append({"name": name, "grams": round(grams, 2), "class_id": cid})
                ingredient_kcal += float(r[i + 3])
                total_ingr += 1
                if cid:
                    mapped += 1
                    per_class[cid] = per_class.get(cid, 0) + (dish in photos)
            # Cafe 2 publishes 0 as every dish total but does give each ingredient's calories.
            kcal = kcal or ingredient_kcal
            rows.append(
                [
                    dish,
                    cafe,
                    splits.get(dish, ""),
                    round(kcal, 1),
                    round(mass, 1),
                    len(items),
                    json.dumps(items, ensure_ascii=False),
                ]
            )
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "dish_id",
                "cafe",
                "rgb_split",
                "total_kcal",
                "total_mass_g",
                "n_ingredients",
                "ingredients",
            ]
        )
        w.writerows(rows)
    counts = {
        "source": "Nutrition5k (Google Research), CC BY 4.0",
        "dishes": len(rows),
        "dishes_in_official_rgb_split": sum(1 for r in rows if r[2]),
        "dishes_with_overhead_rgb": sum(1 for r in rows if r[0] in photos),
        "ingredient_entries": total_ingr,
        "entries_mapped_to_taxonomy": mapped,
        "overhead_photos_per_class": dict(sorted(per_class.items(), key=lambda x: -x[1])),
    }
    COUNTS.write_text(json.dumps(counts, indent=1) + "\n")
    print(json.dumps({k: v for k, v in counts.items() if k != "overhead_photos_per_class"}))


def download(args):
    out = Path(args.out)
    (out / "images").mkdir(parents=True, exist_ok=True)
    photos = overhead_photos()
    with OUT.open(newline="") as f:
        dishes = [r for r in csv.DictReader(f) if r["rgb_split"]]
    with_photo = [r for r in dishes if r["dish_id"] in photos]

    def fetch(r):
        p = out / "images" / f"{r['dish_id']}.png"
        if p.exists():
            return True
        try:
            with urlopen(overhead_url(r["dish_id"]), timeout=60) as x:
                data = x.read()
        except OSError:
            return False
        if hashlib.md5(data).hexdigest() != photos[r["dish_id"]]["md5"]:
            return False
        p.write_bytes(data)
        return True

    ok = []
    with ThreadPoolExecutor(args.workers) as pool:
        for done in pool.map(fetch, with_photo):
            ok.append(done)
            if len(ok) % 500 == 0:
                print(f"  {len(ok):,} of {len(with_photo):,} photos", flush=True)
    print(f"{sum(ok):,} of {len(with_photo):,} overhead photos saved to {out}")
    print(f"{len(dishes) - len(with_photo):,} split dishes have no overhead photo")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("index")
    o = sub.add_parser("overhead")
    o.add_argument("--check", action="store_true", help="compare only; write nothing")
    o.add_argument("--file", default=str(OVERHEAD))
    o.add_argument("--listing", default=LISTING)
    d = sub.add_parser("download")
    d.add_argument("--out", default="var/datasets/nutrition5k")
    d.add_argument("--workers", type=int, default=16)
    a = p.parse_args()
    sys.exit({"index": index, "download": download, "overhead": overhead}[a.cmd](a))
