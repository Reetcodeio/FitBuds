"""Extract every SR Legacy food (about 7,800) as a fallback for ingredients outside the core list.

Usage: python -m scripts.import_usda_all path/to/FoodData_Central_sr_legacy_food_csv_2018-04.zip
Writes data/usda-sr-legacy.json.
"""

import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
from zipfile import ZipFile

from scripts.import_usda import NUTRIENTS

ROOT = Path(__file__).resolve().parents[1]


def extract(path):
    with ZipFile(path) as z:

        def rows(name):
            key = next(s for s in z.namelist() if s.endswith("/" + name + ".csv"))
            with z.open(key) as f:
                yield from csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig"))

        cats = {r["id"]: r["description"] for r in rows("food_category")}
        foods = {
            r["fdc_id"]: {
                "fdc_id": int(r["fdc_id"]),
                "name": r["description"],
                "category": cats.get(r["food_category_id"], ""),
                "per100": dict.fromkeys(NUTRIENTS.values()),
            }
            for r in rows("food")
        }
        for r in rows("food_nutrient"):
            if r["fdc_id"] in foods and r["nutrient_id"] in NUTRIENTS and r["amount"]:
                foods[r["fdc_id"]]["per100"][NUTRIENTS[r["nutrient_id"]]] = float(r["amount"])
    out = {
        "source": "USDA FoodData Central SR Legacy 2018-04",
        "archive_sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest(),
        "foods": sorted(
            (f for f in foods.values() if f["per100"]["kcal"] is not None),
            key=lambda f: f["fdc_id"],
        ),
    }
    (ROOT / "data/usda-sr-legacy.json").write_text(
        json.dumps(out, ensure_ascii=False, separators=(",", ":")) + "\n"
    )
    return len(out["foods"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("archive")
    print(extract(parser.parse_args().archive), "foods")
