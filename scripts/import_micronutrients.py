"""Build data/micronutrients.json: vitamins and minerals for every USDA food the app uses.

    python scripts/import_micronutrients.py SR_LEGACY_CSV_FOLDER retn06.txt

SR_LEGACY_CSV_FOLDER is the unzipped FoodData_Central_sr_legacy_food_csv_2018-04 archive from
https://fdc.nal.usda.gov/download-datasets. retn06.txt is the USDA Table of Nutrient Retention
Factors, Release 6, from
https://www.ars.usda.gov/ARSUserFiles/80400525/Data/retn/retn06.txt.
"""

import csv
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# key: (FoodData Central nutrient ID, retention table nutrient number or None if it has none)
NUTRIENTS = {
    "calcium": (1087, 301),
    "iron": (1089, 303),
    "magnesium": (1090, 304),
    "phosphorus": (1091, 305),
    "potassium": (1092, 306),
    "zinc": (1095, 309),
    "vit_a": (1106, 392),
    "b1": (1165, 404),
    "b2": (1166, 405),
    "b3": (1167, 406),
    "b6": (1175, 415),
    "folate": (1190, 417),
    "b12": (1178, 418),
    "vit_c": (1162, 401),
    "vit_d": (1114, None),
    "vit_e": (1109, None),
    "vit_k": (1185, None),
    "satfat": (1258, None),
    "cholesterol": (1253, None),
}


def main(folder, retention):
    ids = {str(n): i for i, (n, _) in enumerate(NUTRIENTS.values())}
    used = {str(f["fdc_id"]) for f in json.loads((ROOT / "data/usda-sr-legacy.json").read_text())["foods"]}
    foods = {k: [None] * len(NUTRIENTS) for k in sorted(used, key=int)}
    with (Path(folder) / "food_nutrient.csv").open() as fh:
        for r in csv.DictReader(fh):
            if r["nutrient_id"] in ids and r["fdc_id"] in foods:
                v = float(r["amount"])
                foods[r["fdc_id"]][ids[r["nutrient_id"]]] = int(v) if v == int(v) else v
    raw = Path(retention).read_bytes()
    table = {}
    for line in raw.decode("latin-1").splitlines():
        code, _, name, number, _, factor, *_ = [x.strip("~") for x in line.split("^")]
        if factor:
            table.setdefault(code, {"name": name, "f": {}})["f"][number] = int(float(factor))
    codes = {
        r["code"]
        for r in csv.DictReader(
            (ROOT / "data/cooking-retention.tsv").read_text().splitlines(), delimiter="\t"
        )
        if r["code"]
    }
    (ROOT / "data/micronutrients.json").write_text(
        json.dumps(
            {
                "source": "USDA FoodData Central, SR Legacy, 2018-04",
                "retention_source": "USDA Table of Nutrient Retention Factors, Release 6 (2007)",
                "retention_sha256": hashlib.sha256(raw).hexdigest(),
                "nutrients": list(NUTRIENTS),
                "retention": {
                    code: {
                        "name": table[code]["name"],
                        "percent": [
                            100 if n is None else table[code]["f"][str(n)]
                            for _, n in NUTRIENTS.values()
                        ],
                    }
                    for code in sorted(codes)
                },
                "foods": foods,
            },
            separators=(",", ":"),
        )
        + "\n"
    )


if __name__ == "__main__":
    main(*sys.argv[1:])
