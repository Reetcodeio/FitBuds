"""Nutrition5k (Google Research, CC BY 4.0): real dishes with every ingredient weighed.

This is the only large public source where each photo comes with per-ingredient grams, so it
trains and tests the "which ingredients and how much" part, not just "what dish".

    python -m ml.sources.nutrition5k index
    python -m ml.sources.nutrition5k download --out var/datasets/nutrition5k
"""

import argparse
import csv
import io
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[2]
BUCKET = "https://storage.googleapis.com/nutrition5k_dataset/nutrition5k_dataset"
OUT = ROOT / "data/datasets/nutrition5k-dishes.csv"
COUNTS = ROOT / "data/datasets/nutrition5k-counts.json"


def text(path):
    with urlopen(f"{BUCKET}/{path}", timeout=120) as r:
        return r.read().decode()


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
    rows, mapped, total_ingr = [], 0, 0
    per_class = {}
    for cafe in ("cafe1", "cafe2"):
        for r in csv.reader(io.StringIO(text(f"metadata/dish_metadata_{cafe}.csv"))):
            dish, kcal, mass = r[0], float(r[1]), float(r[2])
            items = []
            for i in range(6, len(r) - 6, 7):
                name, grams = r[i + 1], float(r[i + 2])
                cid = map_ingredient(name, names)
                items.append({"name": name, "grams": round(grams, 2), "class_id": cid})
                total_ingr += 1
                if cid:
                    mapped += 1
                    per_class[cid] = per_class.get(cid, 0) + (dish in splits)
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
        "dishes_with_overhead_rgb": sum(1 for r in rows if r[2]),
        "ingredient_entries": total_ingr,
        "entries_mapped_to_taxonomy": mapped,
        "overhead_photos_per_class": dict(sorted(per_class.items(), key=lambda x: -x[1])),
    }
    COUNTS.write_text(json.dumps(counts, indent=1) + "\n")
    print(json.dumps({k: v for k, v in counts.items() if k != "overhead_photos_per_class"}))


def download(args):
    out = Path(args.out)
    (out / "images").mkdir(parents=True, exist_ok=True)
    dishes = [r for r in csv.DictReader(OUT.open()) if r["rgb_split"]]

    def fetch(r):
        p = out / "images" / f"{r['dish_id']}.png"
        if p.exists():
            return True
        try:
            with urlopen(
                f"{BUCKET}/imagery/realsense_overhead/{r['dish_id']}/rgb.png", timeout=60
            ) as x:
                p.write_bytes(x.read())
            return True
        except OSError:
            return False

    ok = []
    with ThreadPoolExecutor(args.workers) as pool:
        for done in pool.map(fetch, dishes):
            ok.append(done)
            if len(ok) % 500 == 0:
                print(f"  {len(ok):,} of {len(dishes):,} photos", flush=True)
    print(f"{sum(ok):,} of {len(dishes):,} overhead photos saved to {out}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("index")
    d = sub.add_parser("download")
    d.add_argument("--out", default="var/datasets/nutrition5k")
    d.add_argument("--workers", type=int, default=16)
    a = p.parse_args()
    {"index": index, "download": download}[a.cmd](a)
