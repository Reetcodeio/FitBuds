"""Build data/everyday-foods.json from data/everyday-foods.tsv and USDA SR Legacy.

Usage: python -m scripts.build_everyday path/to/FoodData_Central_sr_legacy_food_csv_2018-04.zip

Every nutrient value is copied from data/usda-sr-legacy.json by FDC ID. Every portion
weight comes from the same archive's food_portion.csv:
  usda:<text>[÷n]  the first USDA household measure containing <text> (ending "=" means the
                   whole measure must equal <text>), divided by n
  ml:<n>           n millilitres, using the density from USDA's fl oz or cup measure
  g:<n>            a fixed gram weight, explained in the row's note
The script also adds the ingredient keys that recipes need to data/ingredients.json.
"""

import csv
import hashlib
import io
import json
import re
import sys
from zipfile import ZipFile

from api.food import ROOT

FL_OZ_ML = 29.5735
VERSION, UPDATED = "SR Legacy 2018-04", "2019-04-01"
# Recipe-only ingredients (not foods on their own). Key: FDC ID, note.
EXTRA = {
    "maida": (168894, "All-purpose white flour."),
    "jowar_flour": (168943, ""),
    "bajra_flour": (172023, "USDA generic millet flour stands in for pearl millet (bajra)."),
    "quinoa_raw": (168874, ""),
    "dalia_raw": (170688, "Bulgur is used for dalia (broken wheat)."),
    "murmura": (173912, "Puffed rice (murmura)."),
    "pav": (172793, "Plain dinner rolls stand in for pav."),
}


def portions(archive):
    """FDC ID -> [(amount, modifier, grams)] from the archive's food_portion.csv."""
    with ZipFile(archive) as z:
        name = next(s for s in z.namelist() if s.endswith("/food_portion.csv"))
        with z.open(name) as f:
            out = {}
            for r in csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig")):
                out.setdefault(int(r["fdc_id"]), []).append(
                    (float(r["amount"]), r["modifier"].strip(), float(r["gram_weight"]))
                )
            return out


def label(amount, modifier):
    return f"{amount:g} {modifier}"


def density(measures):
    """Grams per millilitre from a USDA fl oz or cup measure, e.g. "8 fl oz" or "1 can 8.4 fl oz"."""
    for amount, modifier, grams in measures:
        m = re.search(r"([\d.]+) fl oz", modifier)
        if m or modifier == "fl oz":
            floz = amount * (float(m.group(1)) if m else 1)
            return grams / (floz * FL_OZ_ML), f"{label(amount, modifier)} ({grams:g} g)"
    for amount, modifier, grams in measures:
        if modifier == "cup":
            return grams / (amount * 8 * FL_OZ_ML), f"{label(amount, modifier)} ({grams:g} g)"
    raise ValueError(f"no fl oz or cup measure: {measures}")


def resolve(spec, measures):
    kind, _, value = spec.partition(":")
    if kind == "g":
        return float(value), "A fixed serving, not a USDA measure."
    if kind == "ml":
        per_ml, basis = density(measures)
        return round(float(value) * per_ml, 1), f"{value} ml at the density of USDA's {basis}."
    if kind == "usda":
        text, _, div = value.partition("÷")
        exact = text.endswith("=")
        text = text.rstrip("=").lower()
        for amount, modifier, grams in measures:
            name = label(amount, modifier)
            if (text in (name.lower(), modifier.lower())) if exact else text in name.lower():
                basis = f"USDA lists {name} as {grams:g} g" + (
                    f", divided by {div}." if div else "."
                )
                return round(grams / float(div or 1), 1), basis
        raise ValueError(f"no USDA measure contains {text!r}: {measures}")
    raise ValueError(f"unknown portion spec {spec!r}")


def main(archive):
    usda = json.loads((ROOT / "data/usda-sr-legacy.json").read_text())
    by_id = {f["fdc_id"]: f for f in usda["foods"]}
    measures = portions(archive)
    sha = hashlib.sha256(open(archive, "rb").read()).hexdigest()
    rows = list(
        csv.DictReader(
            (ROOT / "data/everyday-foods.tsv").read_text().splitlines(), delimiter="\t"
        )
    )
    foods, ids, problems = [], set(), []
    for r in rows:
        fdc = int(r["fdc_id"])
        u = by_id[fdc]
        if r["id"] in ids:
            raise ValueError("duplicate id " + r["id"])
        ids.add(r["id"])
        if "egg" in r["allergens"].split(",") and r["diet"] == "vegetarian":
            problems.append(f"{r['id']}: lists egg but is marked vegetarian")
        if r["diet"] not in ("vegetarian", "eggetarian", "non-vegetarian"):
            problems.append(f"{r['id']}: unknown diet {r['diet']!r}")
        try:
            grams, basis = resolve(r["portion"], measures.get(fdc, []))
        except ValueError as e:
            problems.append(f"{r['id']}: {e}")
            continue
        foods.append(
            {
                "id": r["id"],
                "group": r["group"],
                "name": r["name"],
                "hindi": r["hindi"],
                "aliases": [a for a in r["aliases"].split("|") if a],
                "unit": r["unit"],
                "portion": grams,
                "portion_basis": basis,
                "fdc_id": fdc,
                "usda_name": u["name"],
                "per100": u["per100"],
                "diet": r["diet"],
                "jain": r["jain"] == "yes",
                "allergens": sorted(a for a in r["allergens"].split(",") if a),
                "ingredient": r["ingredient"] or None,
                "notes": r["note"],
            }
        )
    if problems:
        raise SystemExit("\n".join(problems))
    (ROOT / "data/everyday-foods.json").write_text(
        json.dumps(
            {
                "source": "USDA FoodData Central SR Legacy",
                "version": VERSION,
                "archive_sha256": sha,
                "foods": foods,
            },
            ensure_ascii=False,
            indent=1,
        )
        + "\n"
    )
    path = ROOT / "data/ingredients.json"
    doc = json.loads(path.read_text())
    wanted = {f["ingredient"]: (f["fdc_id"], "") for f in foods if f["ingredient"]} | EXTRA
    added = []
    for key, (fdc, note) in wanted.items():
        if key in doc["ingredients"]:
            continue
        u = by_id[fdc]
        doc["ingredients"][key] = {
            "name": u["name"],
            "source": "USDA FoodData Central",
            "source_id": str(fdc),
            "version": VERSION,
            "updated_at": UPDATED,
            "per100": u["per100"],
            **({"note": note} if note else {}),
        }
        added.append(key)
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
    print(f"{len(foods)} foods written; ingredients added: {', '.join(added) or 'none'}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    main(sys.argv[1])
