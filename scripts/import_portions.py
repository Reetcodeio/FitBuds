"""Extract USDA household measures (tsp, tbsp, cup, pieces) for the named ingredients.

Usage: python -m scripts.import_portions path/to/FoodData_Central_sr_legacy_food_csv_2018-04.zip
"""

import argparse
import csv
import hashlib
import io
import json
import re
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
# Standard US volume relationships: 1 cup = 16 tbsp, 1 tbsp = 3 tsp.
PER_CUP = {"tbsp": 16, "tsp": 48}
PIECE_WORDS = ("medium", "clove", "pepper", "piece", "large", "small")


def unit_of(modifier):
    m = modifier.strip().lower()
    for unit in ("tbsp", "tsp", "cup"):
        if re.match(rf"^{unit}\b", m) or (unit == "cup" and m.startswith("cup")):
            return unit
    for word in PIECE_WORDS:
        if m.startswith(word):
            return "piece:" + word
    return None


def extract(path):
    wanted = json.loads((ROOT / "data/ingredient_ids.json").read_text())
    by_id = {str(v): k for k, v in wanted.items()}
    raw = {k: [] for k in wanted}
    with ZipFile(path) as z:
        name = next(s for s in z.namelist() if s.endswith("/food_portion.csv"))
        with z.open(name) as f:
            for r in csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig")):
                if r["fdc_id"] in by_id and r["gram_weight"]:
                    raw[by_id[r["fdc_id"]]].append(
                        {
                            "amount": float(r["amount"]),
                            "modifier": r["modifier"],
                            "grams": float(r["gram_weight"]),
                        }
                    )
    out = {}
    for key, rows in raw.items():
        units, derived = {}, []
        for r in rows:
            u = unit_of(r["modifier"])
            if u and r["amount"] > 0:
                g = round(r["grams"] / r["amount"], 2)
                if u.startswith("piece:"):
                    # Prefer "medium", then the first other piece-like measure.
                    word = u.split(":")[1]
                    if "piece" not in units or word == "medium":
                        units["piece"] = g
                elif u == "cup" and "chopped" in r["modifier"].lower():
                    units["cup"] = g
                else:
                    units.setdefault(u, g)
        if "cup" in units:
            for u, n in PER_CUP.items():
                if u not in units:
                    units[u] = round(units["cup"] / n, 2)
                    derived.append(u)
        if "tbsp" in units and "tsp" not in units:
            units["tsp"] = round(units["tbsp"] / 3, 2)
            derived.append("tsp")
        if "tsp" in units and "tbsp" not in units:
            units["tbsp"] = round(units["tsp"] * 3, 2)
            derived.append("tbsp")
        out[key] = {"units": units, "derived": derived, "usda": rows}
    doc = {
        "source": "USDA FoodData Central SR Legacy 2018-04, food_portion.csv",
        "archive_sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest(),
        "note": "Derived units use 1 cup = 16 tbsp = 48 tsp.",
        "portions": out,
    }
    (ROOT / "data/ingredient_portions.json").write_text(
        json.dumps(doc, indent=1, ensure_ascii=False) + "\n"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("archive")
    extract(parser.parse_args().archive)
