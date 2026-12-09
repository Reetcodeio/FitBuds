import csv
import json
import re
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ING = json.loads((ROOT / "data/ingredients.json").read_text())["ingredients"]
KEYS = tuple(ING["atta"]["per100"])
ROWS = list(
    csv.DictReader((ROOT / "data/recipes.tsv").read_text().splitlines(), delimiter="\t")
)
for name in ("recipe_drafts.tsv", "recipes-everyday.tsv"):
    ROWS += list(
        csv.DictReader((ROOT / "data" / name).read_text().splitlines(), delimiter="\t")
    )
EVERYDAY = json.loads((ROOT / "data/everyday-foods.json").read_text())
CLASS_MAP = json.loads((ROOT / "ml/labels.json").read_text())
LABELS = [r["label"] for r in CLASS_MAP]
if (
    len(set(LABELS)) != 45
    or LABELS[-1] != "not-food"
    or any(
        row["index"] != i or row["food_id"] != (None if i == 44 else row["label"])
        for i, row in enumerate(CLASS_MAP)
    )
    or not set(LABELS[:-1]).issubset({row["id"] for row in ROWS})
):
    raise ValueError("Classifier map and catalog disagree")
# Ingredient key -> allergens it carries. Refined oils are counted too: the app cannot
# tell how refined a cook's oil is, so it errs toward warning.
ALLERGENS = {
    **dict.fromkeys(("atta", "suji", "maida", "dalia_raw"), ("wheat",)),
    "pav": ("wheat", "milk"),
    **dict.fromkeys(
        ("paneer_proxy", "milk", "curd", "milkpowder", "butter", "ghee", "cream"), ("milk",)
    ),
    **dict.fromkeys(("egg", "egg_white"), ("egg",)),
    **dict.fromkeys(("fish", "salmon"), ("fish",)),
    "shrimp": ("shellfish",),
    **dict.fromkeys(("peanut", "peanut_oil"), ("peanut",)),
    **dict.fromkeys(("almond", "cashew"), ("tree nut",)),
    "sesame": ("sesame",),
    **dict.fromkeys(("mustard_seed", "mustard_oil"), ("mustard",)),
    **dict.fromkeys(("tofu", "soy_flour", "soybean_oil"), ("soy",)),
}
MEAT = {"fish", "salmon", "shrimp", "chicken", "chicken_thigh", "chicken_mince", "lamb"}
EGG = {"egg", "egg_white"}
# Root vegetables, mushroom, honey and sprouts are left out of Jain meals.
NOT_JAIN = {
    "potato",
    "carrot",
    "onion",
    "garlic",
    "ginger",
    "turmeric",
    "mushroom",
    "honey",
    "moong_sprouts",
}
PROXIES = {
    "paneer_proxy": "Fresh queso fresco is a proxy for paneer.",
    "bajra_flour": "Generic millet flour is a proxy for bajra flour.",
    "dalia_raw": "Bulgur is a proxy for dalia.",
    "pav": "Plain dinner rolls are a proxy for pav.",
}
NOTES = {
    "matar-poha": "Cooked rice is a proxy for rehydrated rice flakes.",
    "poha": "Cooked rice is a nutritional proxy for rehydrated flakes.",
    "tinda": "Bottle gourd is a proxy for apple gourd.",
    "sattu-sharbat": "Chickpea flour (besan) is a proxy for roasted gram flour (sattu).",
    "cold-coffee": "Brewed coffee stands in for instant coffee.",
    "bhel-puri": "Fried besan stands in for sev.",
    "pani-puri": "Assumes about 15 ml of pani per puri.",
    "dhokla": "Fruit salt is not counted, and it adds sodium.",
}


METHODS = dict(
    line.split("\t", 1) for line in (ROOT / "data/methods.tsv").read_text().splitlines()
)


def recipe(row):
    ing = {k: float(v) for k, v in (s.split(":") for s in row["ingredients"].split())}
    diet = (
        "non-vegetarian"
        if ing.keys() & MEAT
        else "eggetarian"
        if ing.keys() & EGG
        else "vegetarian"
    )
    return {
        **row,
        "aliases": row.get("aliases", row["name"]).split("|"),
        "ingredients": ing,
        "method": row.get("method") or METHODS[row["id"]],
        "minutes": int(row["minutes"]),
        "yield_g": float(row["yield_g"]),
        "portion": float(row["portion"]),
        "diet": diet,
        "jain": diet == "vegetarian" and not ing.keys() & NOT_JAIN,
        "allergens": sorted({a for k in ing for a in ALLERGENS.get(k, ())}),
        "oil": bool(ing.keys() & {"oil", "butter"}),
        "review": "development fixture",
        "source": "Original test kitchen formula",
        "version": "dev-1",
        "source_id": row["id"],
        "updated_at": "2026-11-29",
        "kind": "dish",
        "classifier": row["id"] in LABELS,
        "notes": " ".join(
            filter(None, [NOTES.get(row["id"]), *(PROXIES[k] for k in ing if k in PROXIES)])
        ),
    }


def reference(f):
    """An everyday food with USDA values as eaten (fruit, drinks, packaged snacks)."""
    return {
        **{k: v for k, v in f.items() if k not in ("ingredient",)},
        "ingredients": {},
        "method": "",
        "minutes": 0,
        "yield_g": None,
        "oil": False,
        "review": "USDA reference food",
        "source": EVERYDAY["source"],
        "version": EVERYDAY["version"],
        "source_id": str(f["fdc_id"]),
        "updated_at": "2019-04-01",
        "kind": "food",
        "classifier": False,
    }


CAT = {r["id"]: recipe(r) for r in ROWS}
if len(CAT) != len(ROWS) or CAT.keys() & {f["id"] for f in EVERYDAY["foods"]}:
    raise ValueError("Duplicate food id in the catalog")
CAT |= {f["id"]: reference(f) for f in EVERYDAY["foods"]}


def per100(food, oil="normal", milk=True, sugar=True):
    if food["kind"] in ("product", "cook", "food", "quick"):
        return food["per100"]
    weights = food["ingredients"].copy()
    total = food["yield_g"]
    for key in ("oil", "butter"):
        if key in weights:
            delta = weights[key] * ({"less": 0.5, "normal": 1, "more": 1.5}[oil] - 1)
            weights[key] += delta
            total += delta
    if food["id"] == "chai":
        if not milk:
            weights["tea"] += weights.pop("milk")
        if not sugar:
            weights["tea"] += weights.pop("sugar")

    def calc(n):
        if any(ING[k]["per100"][n] is None for k in weights):
            return None
        return sum(w * ING[k]["per100"][n] for k, w in weights.items()) / total

    return {n: calc(n) for n in KEYS}


def nutrients(food, grams, oil="normal", milk=True, sugar=True):
    vals = per100(food, oil, milk, sugar)
    return {n: None if v is None else round(v * grams / 100, 4) for n, v in vals.items()}


def flags(vals):
    if any(vals.get(k) is None for k in ("kcal", "protein", "carbs", "fat")):
        return ["incomplete label"]
    e = 4 * (vals["protein"] + vals["carbs"]) + 9 * vals["fat"]
    return (
        ["energy/macro mismatch"] if abs(e - vals["kcal"]) > max(20, vals["kcal"] * 0.2) else []
    )


def norm(s):
    return " ".join(re.sub(r"[-_/]", " ", unicodedata.normalize("NFKC", s).casefold()).split())


def matches(food, q):
    q = norm(q)
    if not q:
        return 1
    variants = [norm(x) for x in [food["name"], food["hindi"], *food["aliases"]]]
    scores = [
        1
        if q == n
        else 0.94
        if q in n
        else max([SequenceMatcher(None, q, w).ratio() for w in [n, *n.split()]]) * 0.88
        for n in variants
    ]
    return max(scores)
