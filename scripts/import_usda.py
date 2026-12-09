"""Extract the named SR Legacy records from the official USDA CSV release."""

import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
NUTRIENTS = {
    "1008": "kcal",
    "1003": "protein",
    "1005": "carbs",
    "1004": "fat",
    "1079": "fiber",
    "2000": "sugar",
    "1093": "sodium",
}


def extract(path):
    wanted = json.loads((ROOT / "data/ingredient_ids.json").read_text())
    by_id = {str(v): k for k, v in wanted.items()}
    with ZipFile(path) as z:

        def rows(name):
            key = next(s for s in z.namelist() if s.endswith("/" + name + ".csv"))
            with z.open(key) as f:
                yield from csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig"))

        result = {
            by_id[r["fdc_id"]]: {
                "name": r["description"],
                "source": "USDA FoodData Central",
                "source_id": r["fdc_id"],
                "version": "SR Legacy 2018-04",
                "updated_at": r["publication_date"],
                "per100": dict.fromkeys(NUTRIENTS.values()),
            }
            for r in rows("food")
            if r["fdc_id"] in by_id
        }
        for r in rows("food_nutrient"):
            if r["fdc_id"] in by_id and r["nutrient_id"] in NUTRIENTS and r["amount"]:
                result[by_id[r["fdc_id"]]]["per100"][NUTRIENTS[r["nutrient_id"]]] = float(
                    r["amount"]
                )
    if len(result) != len(wanted):
        raise ValueError("Missing FDC records")
    out = {
        "archive_sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest(),
        "ingredients": result,
    }
    (ROOT / "data/ingredients.json").write_text(json.dumps(out, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("archive")
    extract(parser.parse_args().archive)
