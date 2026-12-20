"""Which classes a public photo may teach or test, and which labels are set aside.

Open Images labels reach the taxonomy by name, so the general labels Chicken (/m/09b5t) and
Fish (/m/0ch_cf) land in the food classes ``chicken-pieces`` and ``fish``. They name the animal,
not a dish: 1,724 of the 1,753 Chicken photos and 7,391 of the 7,454 Fish photos in the index
carry no other food label, and Open Images has separate Fried chicken and Fried fish labels. So:

- A photo whose only food labels are Chicken or Fish is a live-animal photo (``live-chicken`` or
  ``live-fish``, both not food). It teaches and tests no food class. It becomes a not-food
  example only after a person confirms it, because some may still be dishes.
- A photo with Chicken or Fish beside another food label is a meal, and the label names the food
  on the plate. In the plate-model baseline the first name was fish in 11 of the 16 such Fish
  photos. Eggs beside a chicken do not make a meal (hens with their eggs).

Nutrition5k classes come from recipe ingredient lists, which name things no camera can see:
0.3 g of salt, a teaspoon of oil, a pinch of cumin. An ingredient becomes a photo class only if
at least MIN_VISIBLE_GRAMS of it are on the plate and it is not a recipe-only class (cooking oil
and everything in "Spices and staples"). Oil and salt stay recipe facts, estimated elsewhere.
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

ANIMAL_LABELS = {
    "/m/09b5t": {"label": "Chicken", "food": "chicken-pieces", "animal": "live-chicken"},
    "/m/0ch_cf": {"label": "Fish", "food": "fish", "animal": "live-fish"},
}
# Food labels that also sit beside live animals and do not make the photo a meal.
FARM_LABELS = {"live-chicken": frozenset({"egg"})}
# Labels whose single-label photos deserve a look; they are not removed by rule.
REVIEW_LABELS = {
    "/m/0ll1f78": "Shrimp",
    "/m/0m0kxjl": "Prawn",
    "/m/033cnk": "Egg",
    "/m/05zsy": "Pumpkin",
    "/m/0118n_9r": "Water bottle",
}
MIN_VISIBLE_GRAMS = 5.0
RECIPE_ONLY_EXTRA = frozenset({"cooking-oil"})


def taxonomy():
    classes = json.loads((ROOT / "data/fitness_taxonomy.json").read_text())["classes"]
    return {c["id"]: c for c in classes}


def recipe_only(tax):
    """Classes never taken from an ingredient list: they are seasoning, not a visible item."""
    return {c for c, v in tax.items() if v["category"] == "Spices and staples"} | set(
        RECIPE_ONLY_EXTRA
    )


def openimages_photo(pairs):
    """Food classes an Open Images photo may teach, and the live animals it shows instead.

    ``pairs`` is the set of (class_id, oi_label) rows for one photo. Returns
    (food classes, live-animal classes); at most one of the two is non-empty.
    """
    animal = {(c, m) for c, m in pairs if m in ANIMAL_LABELS}
    other = {c for c, m in pairs if m not in ANIMAL_LABELS}
    if not animal:
        return other, frozenset()
    animals = frozenset(ANIMAL_LABELS[m]["animal"] for _, m in animal)
    meal = set(other)
    for a in animals:
        meal -= FARM_LABELS.get(a, frozenset())
    if meal:
        return other | {c for c, _ in animal}, frozenset()
    return set(), animals


def nutrition5k_dish(ingredients, skip):
    """Visible classes of one Nutrition5k dish: at least MIN_VISIBLE_GRAMS, not recipe-only."""
    grams = {}
    for i in ingredients:
        c = i.get("class_id")
        if c and c not in skip:
            grams[c] = grams.get(c, 0.0) + float(i["grams"])
    return {c for c, g in grams.items() if g >= MIN_VISIBLE_GRAMS}


def heaviest(ingredients, classes):
    """The visible class with the most grams, as the dish's primary class."""
    grams = {}
    for i in ingredients:
        if i.get("class_id") in classes:
            grams[i["class_id"]] = grams.get(i["class_id"], 0.0) + float(i["grams"])
    return max(sorted(grams), key=grams.get) if grams else None


def oil_grams(ingredients):
    return round(
        sum(float(i["grams"]) for i in ingredients if i.get("class_id") == "cooking-oil"), 2
    )


def photo_tags(classes, tax):
    """Slice tags for one photo: the union of its classes' tags, plus 'mixed' for 2+ foods."""
    tags = {t for c in classes if c in tax for t in tax[c]["tags"]}
    foods = {c for c in classes if c in tax and tax[c]["category"] != "Not food"}
    if len(foods) > 1:
        tags.add("mixed")
    return tags
