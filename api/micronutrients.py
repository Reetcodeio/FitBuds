"""Vitamins and minerals for logged food, worked out from the weight that was logged.

Dishes are added up from their raw ingredients, less what cooking destroys. Every amount and
every loss comes from USDA tables (see scripts/import_micronutrients.py). A food whose source
does not list a nutrient is never counted as zero: the total says it is a minimum instead.
"""

import csv
import json

from fastapi import HTTPException, Query

from . import main
from .food import ALLERGENS, CAT, EGG, MEAT, ROOT
from .main import FIRST_DAY, LAST_DAY, Ctx, Day, PortionPreview, app, editing_saved_food, entries

DATA = json.loads((ROOT / "data/micronutrients.json").read_text())
NUTRIENTS = DATA["nutrients"]
# Which USDA food stands for each ingredient here, and how cooking changes it. USDA's usual
# rice, white flour and milk have iron, folic acid or vitamin D added, which most Indian kitchen
# staples do not, so those use USDA's unfortified versions.
SOURCE = {
    r["ingredient"]: r
    for r in csv.DictReader(
        (ROOT / "data/cooking-retention.tsv").read_text().splitlines(), delimiter="\t"
    )
}
ANIMAL = MEAT | EGG | {k for k, v in ALLERGENS.items() if "milk" in v and k != "pav"}
# Plants hold no cholesterol, vitamin B12 or vitamin D worth measuring, so USDA often leaves
# these blank for them.
NOT_IN_PLANTS = {"cholesterol", "b12", "vit_d"}
# The US cheese that stands in for paneer is made with milk that has vitamin D added.
UNRELIABLE = {("paneer_proxy", "vit_d")}

# Dishes eaten without cooking, and ingredients added raw to cooked dishes.
RAW_DISHES = {
    "raita", "salad", "kheera-raita", "gajar-raita", "chaas", "sprouts-chaat", "fruit-chaat",
    "nimbu-pani", "sweet-lassi", "cold-coffee", "sattu-sharbat", "strawberry-yogurt-parfait",
    "mediterranean-chickpea-salad", "avocado-toast", "plain-rice",
}  # fmt: skip
RAW_IN = {
    "lauki-raita": {"curd"},
    "dahi-chawal": {"curd", "milk"},
    "chana-chaat": {"cucumber", "tomato", "onion"},
    "rajma-chaat": {"cucumber", "tomato", "onion"},
    "corn-chaat": {"tomato", "onion"},
    "dahi-aloo": {"curd"},
    "oats-porridge": {"banana"},
    "quinoa-tabbouleh": {"tomato", "cucumber", "onion"},
    "black-bean-corn-bowl": {"tomato", "onion"},
    "salmon-rice-bowl": {"cucumber", "carrot"},
    "vegetable-sushi-bowl": {"cucumber", "carrot"},
    "chicken-shawarma-plate": {"tomato", "cucumber", "curd"},
    "bhel-puri": {"onion", "tomato", "green_chili"},
    "pani-puri": {"onion", "green_chili"},
}
# Stirred in at the end, except where a dish cooks them.
GARNISH = {"lemon", "coriander_leaves", "parsley"}
COOKED_GARNISH = {
    "paneer-tikka": {"lemon"},
    "chicken-tikka": {"lemon"},
    "tawa-fish": {"lemon"},
    "dhokla": {"lemon"},
    "shrimp-pad-thai": {"lemon"},
    "moong-chilla": {"coriander_leaves"},
    "vada-pav": {"coriander_leaves"},
    "aloo-tikki": {"coriander_leaves"},
}
# Eaten without added salt. Any other recipe that lists none has left it out.
UNSALTED = {
    "roti", "palak-roti", "besan-roti", "plain-rice", "chai", "sweet-lassi", "cold-coffee",
    "haldi-doodh", "kheer", "halwa", "gulab-jamun", "gajar-halwa", "atta-halwa", "suji-kheer",
    "jalebi", "besan-ladoo", "oats-porridge", "apple-cinnamon-oatmeal",
    "strawberry-yogurt-parfait",
}  # fmt: skip

LABELS = {
    "fiber": ("Fibre", "g"),
    "iron": ("Iron", "mg"),
    "calcium": ("Calcium", "mg"),
    "magnesium": ("Magnesium", "mg"),
    "zinc": ("Zinc", "mg"),
    "potassium": ("Potassium", "mg"),
    "phosphorus": ("Phosphorus", "mg"),
    "vit_a": ("Vitamin A", "µg"),
    "b1": ("B1, thiamine", "mg"),
    "b2": ("B2, riboflavin", "mg"),
    "b3": ("B3, niacin", "mg"),
    "b6": ("Vitamin B6", "mg"),
    "folate": ("Folate", "µg"),
    "b12": ("Vitamin B12", "µg"),
    "vit_c": ("Vitamin C", "mg"),
    "vit_d": ("Vitamin D", "µg"),
    "vit_e": ("Vitamin E", "mg"),
    "vit_k": ("Vitamin K", "µg"),
    "sodium": ("Sodium", "mg"),
    "satfat": ("Saturated fat", "g"),
    "cholesterol": ("Cholesterol", "mg"),
}
GROUPS = (
    ("Fibre and minerals", tuple(LABELS)[:7]),
    ("Vitamins", tuple(LABELS)[7:18]),
    ("Daily limits", tuple(LABELS)[18:]),
)
# (men, women) a day. ICMR-NIN Recommended Dietary Allowances 2020: nin.res.in/rdabook/brief_note.pdf,
# tables 3 and 4. Vitamin D is 600 IU. Fibre, potassium, phosphorus, vitamins E and K and sodium are
# from the same report's summary. Saturated fat and cholesterol are the US FDA Daily Values.
DAILY = {
    "fiber": (30, 30),
    "iron": (19, 29),
    "calcium": (1000, 1000),
    "magnesium": (440, 370),
    "zinc": (17, 13),
    "potassium": (3500, 3500),
    "phosphorus": (1000, 1000),
    "vit_a": (1000, 840),
    "b1": (1.8, 1.7),
    "b2": (2.5, 2.4),
    "b3": (18, 14),
    "b6": (2.4, 1.9),
    "folate": (300, 220),
    "b12": (2.2, 2.2),
    "vit_c": (80, 65),
    "vit_d": (15, 15),
    "vit_e": (10, 10),
    "vit_k": (55, 55),
    "sodium": (2000, 2000),
    "satfat": (20, 20),
    "cholesterol": (300, 300),
}


def usda(fdc_id):
    row = DATA["foods"].get(str(fdc_id))
    return dict(zip(NUTRIENTS, row, strict=True)) if row else None


def ingredient(key, cooked):
    """Amounts per 100 g of the raw ingredient, after cooking if it is cooked."""
    if key.startswith("usda-"):
        return usda(key[5:])
    source = SOURCE.get(key)
    if not source:
        return None
    values = usda(source["fdc_id"])
    keep = DATA["retention"].get(source["code"]) if cooked else None
    out = {}
    for i, n in enumerate(NUTRIENTS):
        v = values[n]
        if (key, n) in UNRELIABLE:
            v = None
        elif v is None and n in NOT_IN_PLANTS and key not in ANIMAL:
            v = 0
        out[n] = v if v is None or not keep else v * keep["percent"][i] / 100
    return out


def is_cooked(dish, key):
    if dish in RAW_DISHES or key in RAW_IN.get(dish, ()):
        return False
    return key not in GARNISH or key in COOKED_GARNISH.get(dish, ())


def mix(parts, weight, grams):
    """{nutrient: (amount, complete)} in `grams` of a mixture that weighs `weight` when cooked."""
    out = {}
    for n in NUTRIENTS:
        known = [(w, v[n] if v else None) for w, v in parts]
        out[n] = (
            sum(w * v for w, v in known if v is not None) / weight * grams / 100,
            all(v is not None for _, v in known),
        )
    return out


def weights(food, oil, milk, sugar):
    """A dish's ingredients and cooked weight, changed the same way its calories are."""
    w, total = dict(food["ingredients"]), food["yield_g"]
    for key in ("oil", "butter"):
        if key in w:
            delta = w[key] * ({"less": 0.5, "normal": 1, "more": 1.5}[oil] - 1)
            w[key] += delta
            total += delta
    if food["id"] == "chai":
        for on, key in ((milk, "milk"), (sugar, "sugar")):
            if not on:
                w["tea"] += w.pop(key)
    return w, total


def amounts(food, grams, oil="normal", milk=True, sugar=True):
    """Vitamins and minerals in a weighed amount, or None if the source lists none."""
    if food["kind"] == "food":
        values = usda(food["source_id"])
        return values and mix([(100, values)], 100, grams)
    if food["kind"] == "dish":
        w, total = weights(food, oil, milk, sugar)
        return mix([(g, ingredient(k, is_cooked(food["id"], k))) for k, g in w.items()], total, grams)
    if food["kind"] == "cook":
        lines = [x for x in food["lines"] if x["ingredient"] != "water"]
        return mix(
            [(x["grams"], ingredient(x["ingredient"], x["ingredient"] not in GARNISH)) for x in lines],
            food["yield_g"],
            grams,
        )
    return None


def portion(ctx, e):
    """Everything on this page for one diary entry: {nutrient: (amount, complete)}."""
    key = e["food_id"]
    food = CAT.get(key)
    if not food and key.startswith(("sr-", "cook-")):
        try:
            food = main.getfood(ctx, key, editing_saved_food=True)
        except HTTPException:
            food = None  # A deleted recipe: its calories stay in the diary, its ingredients do not.
    out = (food and amounts(food, e["grams"], e["oil"], e["milk"], e["sugar"])) or {}
    listed = bool(out)
    for n in ("fiber", "sodium"):
        v = None if e.get("source") == "quick" or key.startswith("label-quick-") else e["nutrients"][n]
        whole = v is not None
        if n == "sodium" and food and food["kind"] == "dish":
            whole = whole and ("salt" in food["ingredients"] or food["id"] in UNSALTED)
        out[n] = (v or 0, whole)
    return out, listed


def daily(profile):
    """Which column of the daily amounts applies, or None for anyone under 18."""
    body = profile.get("body") or {}
    if body.get("age", 18) < 18:
        return None
    return {"male": 0, "female": 1}.get(body.get("sex"), "either")


def page(rows, column):
    """rows: [(food name, {nutrient: (amount, complete)}, listed)]"""
    groups = []
    for title, keys in GROUPS:
        items = []
        for n in keys:
            by, amount, complete = {}, 0, bool(rows)
            for name, values, _ in rows:
                v, whole = values.get(n, (0, False))
                amount += v
                complete = complete and whole
                by[name] = by.get(name, 0) + v
            goal = None if column is None else max(DAILY[n]) if column == "either" else DAILY[n][column]
            items.append(
                {
                    "id": n,
                    "name": LABELS[n][0],
                    "unit": LABELS[n][1],
                    "amount": round(amount, 3),
                    "complete": complete,
                    "daily": goal,
                    "percent": None if goal is None else round(amount * 100 / goal),
                    "from": [
                        {"name": k, "amount": round(v, 3)}
                        for k, v in sorted(by.items(), key=lambda x: -x[1])[:3]
                        if v > 0
                    ],
                }
            )
        groups.append({"title": title, "limit": title == "Daily limits", "items": items})
    return {
        "foods": len(rows),
        "counted": sum(listed for *_, listed in rows),
        "for": {0: "men", 1: "women", "either": "adults"}.get(column),
        "groups": groups,
    }


@app.get("/v1/micronutrients")
def day_page(ctx: Ctx, date: Day = Query(ge=FIRST_DAY, le=LAST_DAY)):
    rows = [(e["name"], *portion(ctx, e)) for e in entries(ctx, date)]
    return page(rows, daily(ctx[2]))


@app.post("/v1/micronutrients/preview")
def portion_page(b: PortionPreview, ctx: Ctx):
    """The same page for one food at the weight typed on the Add food screen."""
    saved = editing_saved_food(ctx, b.food_id, b.diary_entry_id)
    v = main.preview(ctx, b, editing_saved_food=saved)
    e = {**b.model_dump(mode="json"), "nutrients": v["nutrients"], "name": v["name"]}
    return page([(e["name"], *portion(ctx, e))], daily(ctx[2]))
