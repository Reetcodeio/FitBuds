"""Cook mode: turn a cooking video into an ingredient timeline and dish nutrition.

The AI only says WHAT went into the pot and HOW MUCH. Every calorie and macro is
calculated here from USDA ingredient data, so each number can be traced.
"""

import json
import os
from contextlib import contextmanager
from datetime import UTC, datetime
from difflib import SequenceMatcher
from typing import Literal
from uuid import UUID, uuid4

import httpx
from fastapi import Depends, File, Form, HTTPException, Query, Request, UploadFile
from pydantic import Field

from . import cook_guard
from . import db as store
from . import video_ai
from .db import dump, identity
from .food import ING, KEYS, ROOT, norm
from .main import Ctx, app, context, kitchen, throttle
from .targets import Input
from .video_length import seconds as length_of

PORTIONS = json.loads((ROOT / "data/ingredient_portions.json").read_text())["portions"]
# The kinds whose length can be read from the file. See video_length.py.
VIDEO_TYPES = {"video/mp4", "video/quicktime", "video/3gpp", "video/x-m4v"}
VIDEO_LIMIT = int(os.getenv("COOK_VIDEO_LIMIT_MB", "200")) * 1024 * 1024
# A cook is filmed in short clips, so nobody has to record the pot simmering.
MAX_CLIPS = 6
EVIDENCE = ("scale", "label", "spoken", "visual")
UNITS = ("g", "kg", "ml", "l", "tsp", "tbsp", "cup", "katori", "piece", "pinch")
# Standard US volume measures, used only to scale a user's own calibrated spoons.
STANDARD_ML = {"tsp": 4.93, "tbsp": 14.79}
CUP_ML = 236.59

# Names the cook or the model may use. English, Hindi and common spellings.
ALIASES = {
    "oil": ["oil", "refined oil", "vegetable oil", "canola oil", "tel", "तेल", "cooking oil"],
    "ghee": ["ghee", "desi ghee", "clarified butter", "घी"],
    "mustard_oil": ["mustard oil", "sarson ka tel", "sarson oil", "सरसों का तेल"],
    "sunflower_oil": ["sunflower oil"],
    "olive_oil": ["olive oil"],
    "coconut_oil": ["coconut oil", "nariyal tel"],
    "soybean_oil": ["soybean oil", "soya oil"],
    "peanut_oil": ["groundnut oil", "peanut oil", "moongphali tel"],
    "butter": ["butter", "makhan", "मक्खन"],
    "rice_raw": ["rice", "raw rice", "uncooked rice", "basmati rice", "chawal", "चावल"],
    "rice": ["cooked rice", "boiled rice", "leftover rice"],
    "toor_raw": ["toor dal", "arhar dal", "tuvar dal", "pigeon pea", "तूर दाल", "अरहर दाल"],
    "toor": ["cooked toor dal", "boiled dal"],
    "lentil_raw": ["masoor dal", "red lentils", "lentils", "मसूर दाल"],
    "lentil": ["cooked lentils"],
    "moong_raw": ["moong dal", "mung dal", "green gram", "मूंग दाल"],
    "urad_raw": ["urad dal", "black gram", "उड़द दाल"],
    "urad": ["cooked urad dal"],
    "chana_raw": ["chana", "kabuli chana", "chickpeas", "chole", "छोले", "चना"],
    "chana": ["boiled chickpeas", "canned chickpeas"],
    "rajma_raw": ["rajma", "kidney beans", "राजमा"],
    "rajma": ["boiled rajma", "canned kidney beans"],
    "besan": ["besan", "gram flour", "chickpea flour", "बेसन"],
    "atta": ["atta", "wheat flour", "whole wheat flour", "आटा"],
    "suji": ["suji", "sooji", "rava", "semolina", "सूजी"],
    "riceflour": ["rice flour", "chawal ka atta"],
    "oats": ["oats"],
    "onion": ["onion", "pyaz", "pyaaz", "kanda", "प्याज"],
    "tomato": ["tomato", "tamatar", "टमाटर"],
    "potato": ["potato", "aloo", "आलू"],
    "garlic": ["garlic", "lahsun", "lehsun", "लहसुन"],
    "ginger": ["ginger", "adrak", "अदरक"],
    "green_chili": ["green chili", "green chilli", "hari mirch", "हरी मिर्च"],
    "coriander_leaves": ["coriander leaves", "cilantro", "dhania", "hara dhania", "धनिया"],
    "spinach": ["spinach", "palak", "पालक"],
    "gobi": ["cauliflower", "gobi", "phool gobi", "गोभी"],
    "cabbage": ["cabbage", "patta gobi", "band gobi"],
    "okra": ["okra", "bhindi", "lady finger", "भिंडी"],
    "eggplant": ["eggplant", "brinjal", "baingan", "बैंगन"],
    "peas": ["peas", "green peas", "matar", "मटर"],
    "carrot": ["carrot", "gajar", "गाजर"],
    "cucumber": ["cucumber", "kheera", "खीरा"],
    "pepper": ["green capsicum", "capsicum", "shimla mirch", "bell pepper"],
    "red_pepper": ["red capsicum", "red bell pepper"],
    "mushroom": ["mushroom", "khumbi"],
    "beans_green": ["green beans", "french beans"],
    "lauki": ["lauki", "bottle gourd", "ghiya", "लौकी"],
    "karela": ["karela", "bitter gourd", "करेला"],
    "pumpkin": ["pumpkin", "kaddu", "कद्दू"],
    "corn": ["corn", "sweet corn", "makka"],
    "lemon": ["lemon juice", "nimbu", "नींबू"],
    "tamarind": ["tamarind", "imli", "इमली"],
    "paneer_proxy": ["paneer", "cottage cheese", "पनीर"],
    "curd": ["curd", "dahi", "yogurt", "दही"],
    "milk": ["milk", "doodh", "दूध"],
    "cream": ["cream", "malai", "fresh cream"],
    "milkpowder": ["milk powder"],
    "egg": ["egg", "anda", "अंडा"],
    "egg_white": ["egg white"],
    "chicken": ["chicken breast", "chicken", "murgh", "चिकन"],
    "chicken_thigh": ["chicken thigh", "boneless thigh"],
    "chicken_mince": ["chicken mince", "chicken keema"],
    "lamb": ["mutton", "lamb", "keema", "gosht", "मटन"],
    "fish": ["fish", "machli", "tilapia"],
    "salmon": ["salmon"],
    "shrimp": ["prawns", "shrimp", "jhinga"],
    "tofu": ["tofu"],
    "soy_flour": ["soy flour"],
    "sugar": ["sugar", "chini", "शक्कर", "चीनी"],
    "honey": ["honey", "shahad"],
    "salt": ["salt", "namak", "नमक"],
    "turmeric": ["turmeric", "haldi", "हल्दी"],
    "cumin": ["cumin", "jeera", "zeera", "जीरा"],
    "mustard_seed": ["mustard seeds", "rai", "sarson", "राई"],
    "chili_powder": ["red chili powder", "lal mirch", "chilli powder", "लाल मिर्च"],
    "paprika": ["kashmiri chili powder", "paprika", "kashmiri mirch"],
    "coriander_seed": ["coriander powder", "dhania powder", "coriander seeds"],
    "black_pepper": ["black pepper", "kali mirch"],
    "cardamom": ["cardamom", "elaichi", "इलायची"],
    "cinnamon": ["cinnamon", "dalchini"],
    "cloves": ["cloves", "laung", "लौंग"],
    "fenugreek": ["fenugreek seeds", "methi dana"],
    "bay_leaf": ["bay leaf", "tej patta", "तेज पत्ता"],
    "cashew": ["cashew", "kaju", "काजू"],
    "almond": ["almonds", "badam", "बादाम"],
    "peanut": ["peanuts", "moongphali", "mungfali", "मूंगफली"],
    "coconut_dry": ["desiccated coconut", "dry coconut", "copra"],
    "sesame": ["sesame seeds", "til"],
    "banana": ["banana", "kela"],
    "tea": ["tea", "chai patti"],
    "coffee": ["coffee", "brewed coffee", "filter coffee decoction"],
    "apple": ["apple", "seb", "सेब"],
    "papaya": ["papaya", "papita", "पपीता"],
    "pomegranate": ["pomegranate", "anar", "अनार"],
    "makhana": ["makhana", "fox nuts", "lotus seeds", "मखाना"],
    "moong_sprouts": ["moong sprouts", "sprouted moong", "ankurit moong"],
    "maida": ["maida", "all-purpose flour", "refined flour", "मैदा"],
    "jowar_flour": ["jowar flour", "jowar atta", "sorghum flour", "ज्वार का आटा"],
    "bajra_flour": ["bajra flour", "bajra atta", "pearl millet flour", "बाजरे का आटा"],
    "quinoa_raw": ["quinoa"],
    "dalia_raw": ["dalia", "daliya", "broken wheat", "दलिया"],
    "murmura": ["murmura", "puffed rice", "kurmura", "मुरमुरे"],
    "pav": ["pav", "pav bun", "dinner roll", "पाव"],
}
NOTES = {
    "oil": "Generic oil uses USDA canola oil. All pure oils are 100% fat.",
    "paneer_proxy": "USDA has no paneer. Queso fresco is used as a proxy.",
    "chicken": "USDA raw skinless boneless breast.",
    "fish": "USDA raw tilapia is used for generic fish.",
    "lamb": "USDA raw ground lamb is used for mutton and keema.",
    "bajra_flour": "USDA generic millet flour is used for bajra flour.",
    "dalia_raw": "USDA dry bulgur is used for dalia.",
    "pav": "USDA plain dinner rolls are used for pav.",
}
ZERO = {"water", "paani", "पानी", "ice"}


def state(key):
    name = ING[key]["name"].lower()
    return "cooked" if "cooked" in name or "boiled" in name else "as bought"


CATALOG = {
    key: {"name": ING[key]["name"], "state": state(key), "aliases": ALIASES.get(key, [])}
    for key in ING
}


_USDA = None
# Product forms that change nutrition a lot. Only match them when the cook said them.
FORMS = (
    "oil",
    "leaf",
    "leave",
    "juice",
    "flour",
    "powder",
    "sauce",
    "soup",
    "babyfood",
    "dehydrated",
    "fried",
    "breaded",
    "candied",
    "frozen",
    "flavored",
    "sweetened",
)
GENERIC_PENALTY = (
    "Baby Foods",
    "Fast Foods",
    "Restaurant Foods",
    "Meals, Entrees, and Side Dishes",
)


def usda():
    """All ~7,800 USDA SR Legacy foods, keyed "usda-<fdc_id>". Loaded on first use."""
    global _USDA
    if _USDA is None:
        doc = json.loads((ROOT / "data/usda-sr-legacy.json").read_text())
        _USDA = {f"usda-{f['fdc_id']}": f for f in doc["foods"]}
    return _USDA


def known(key):
    return key in ING or key in usda()


def food_of(key):
    return ING[key] if key in ING else usda()[key]


def words(text):
    out = []
    for w in norm(text).replace(",", " ").replace("(", " ").replace(")", " ").split():
        out.append(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w)
    return out


# Indian and everyday names that USDA spells differently.
USDA_SYNONYMS = {
    "beetroot": "beets",
    "ketchup": "catsup",
    "maida": "wheat flour white",
    "brinjal": "eggplant",
    "capsicum": "peppers sweet",
    "curd": "yogurt plain",
    "dahi": "yogurt plain",
    "coriander": "coriander leaves",
    "spring onion": "scallions",
    "groundnut": "peanuts",
    "prawn": "shrimp",
    "mutton": "lamb",
    "sooji": "semolina",
    "rava": "semolina",
    "besan": "chickpea flour",
    "corn flakes": "cereals corn flakes",
    "oats": "oats regular dry",
    "bread": "bread whole-wheat commercially prepared",
    "pasta": "pasta dry enriched",
}


def usda_match(name, limit=1):
    """Best USDA foods for a free-text English name. Every query word must appear."""
    q = words(USDA_SYNONYMS.get(norm(name), name))
    if not q:
        return []
    scored = []
    for key, f in usda().items():
        d = words(f["name"])
        if not all(w in d for w in q):
            continue
        head = words(f["name"].split(",")[0])
        s = 1.0 - 0.02 * (len(d) - len(q))
        s += 0.5 if all(w in head for w in q) else 0.3 if q[-1] in head else 0
        s -= 0.05 * len([w for w in head if w not in q])
        s += sum(0.1 for w in ("raw", "plain", "unsalted", "unsweetened") if w in d)
        s -= sum(0.4 for w in FORMS if w in d and w not in q)
        s -= 0.3 if f["category"] in GENERIC_PENALTY else 0
        s -= sum(
            0.2 for w in ("canned", "prepackaged", "glazed", "sliced") if w in d and w not in q
        )
        s -= 0.3 if "with" in d and "with" not in q else 0
        s -= (
            0.3
            if any(t.isupper() and len(t) > 2 for t in f["name"].replace(",", " ").split())
            else 0
        )
        scored.append((s, key))
    return [k for _, k in sorted(scored, reverse=True)[:limit]]


def match(name):
    """Map a free-text ingredient name to a catalog key, or None."""
    q = norm(name)
    if not q:
        return None, 0.0
    best, score = None, 0.0
    for key, entry in CATALOG.items():
        for alias in [key.replace("_", " "), *entry["aliases"]]:
            a = norm(alias)
            s = (
                1.0
                if q == a
                else 0.9
                if f" {a} " in f" {q} "
                else SequenceMatcher(None, q, a).ratio() * 0.85
            )
            if s > score:
                best, score = key, s
    return (best, score) if score >= 0.8 else (None, score)


def grams_per(key, unit, spoons):
    """Grams in one household unit, from USDA food_portion data."""
    units = PORTIONS.get(key, {}).get("units", {})
    if unit in ("tsp", "tbsp") and unit in units:
        factor = spoons.get(unit, STANDARD_ML[unit]) / STANDARD_ML[unit]
        return units[unit] * factor, "USDA measure" + (" · your spoon" if factor != 1 else "")
    if unit == "cup" and "cup" in units:
        factor = spoons.get("cup", CUP_ML) / CUP_ML
        return units["cup"] * factor, "USDA measure" + (" · your cup" if factor != 1 else "")
    if unit == "katori" and "cup" in units and spoons.get("katori"):
        ml = spoons["katori"]
        return units["cup"] / CUP_ML * ml, f"USDA density · your {ml:g} ml katori"
    if unit in ("ml", "l") and "cup" in units:
        return units["cup"] / CUP_ML * (1000 if unit == "l" else 1), "USDA density"
    return None, None


class Event(Input):
    t: float | None = Field(None, ge=0, le=86400)
    clip: int | None = Field(None, ge=1, le=MAX_CLIPS)
    ingredient: str = Field(min_length=1, max_length=60)
    name: str | None = Field(None, max_length=100)
    amount: float | None = Field(None, ge=0, le=100000)
    unit: Literal[UNITS] | None = None
    grams: float | None = Field(None, ge=0, le=20000)
    evidence: Literal["scale", "label", "spoken", "visual", "user"] = "visual"
    confidence: float = Field(0.5, ge=0, le=1)
    note: str | None = Field(None, max_length=300)


def resolve(e, spoons=None):
    """One timeline line: ingredient key, grams, basis and nutrition."""
    spoons = spoons or {}
    key, warnings = e.ingredient, []
    label = e.name or e.ingredient
    if norm(label) in ZERO or key == "water":
        ml = {"g": 1, "ml": 1, "kg": 1000, "l": 1000, "cup": spoons.get("cup", CUP_ML), **STANDARD_ML}
        grams = (
            e.amount * ml[e.unit]
            if e.amount is not None and e.unit in ml and e.evidence != "user"
            else e.grams
        )
        return {
            **line_base(e, "water", "Water", grams),
            "nutrients": dict.fromkeys(KEYS, 0.0),
            "basis": "No calories",
            "needs_review": False,
            "warnings": [],
        }
    if not known(key):
        key, _ = match(e.name or e.ingredient)
        if not key:
            hits = usda_match(e.name or e.ingredient)
            if hits:
                key = hits[0]
                warnings.append(
                    "Matched to USDA: " + usda()[key]["name"] + ". Check that this is right."
                )
        if not key:
            return {
                **line_base(e, None, label, None),
                "nutrients": None,
                "basis": None,
                "needs_review": True,
                "warnings": ["Not in the ingredient list yet. Pick the closest match."],
            }
    grams, basis = None, None
    if e.evidence == "user" and e.grams is not None:
        grams, basis = e.grams, "Your entry"
    elif e.unit in ("g", "kg") and e.amount is not None:
        grams = e.amount * (1000 if e.unit == "kg" else 1)
        basis = {"scale": "Scale reading", "label": "Pack label"}.get(e.evidence, "Stated grams")
    elif e.unit and e.amount is not None:
        per, how = grams_per(key, e.unit, spoons)
        if per:
            grams, basis = e.amount * per, how
    if grams is None and e.grams is not None:
        grams, basis = e.grams, "AI estimate"
    if grams is None:
        warnings.append("Amount missing. Enter grams.")
    cooked = (
        "cooked" in food_of(key)["name"].lower() or "boiled" in food_of(key)["name"].lower()
    )
    if cooked:
        warnings.append("This entry is for cooked food. Use the raw version if it went in dry.")
    if key in NOTES:
        warnings.append(NOTES[key])
    kcal100 = food_of(key)["per100"]["kcal"]
    fatty = kcal100 is not None and kcal100 > 600
    # A shaky guess at ginger or one onion can't move the total, so it isn't worth a person's time.
    minor = (
        grams is not None and kcal100 is not None and kcal100 * grams / 100 / 2 < ASK_KCAL
    )
    review = (
        grams is None
        or (e.confidence < 0.6 and not minor)
        or (basis == "AI estimate" and fatty)
        or cooked
        or key.startswith("usda-")
    )
    return {
        **line_base(e, key, food_of(key)["name"], grams),
        "label": label,
        "basis": basis,
        "nutrients": None if grams is None else nutrition(key, grams),
        "needs_review": bool(review),
        "warnings": warnings,
    }


def line_base(e, key, name, grams):
    return {
        "t": e.t,
        "clip": e.clip,
        "ingredient": key,
        "name": name,
        "label": e.name or e.ingredient,
        "amount": e.amount,
        "unit": e.unit,
        "grams": None if grams is None else round(grams, 1),
        "evidence": e.evidence,
        "confidence": e.confidence,
        "note": e.note,
    }


def nutrition(key, grams):
    vals = food_of(key)["per100"]
    return {n: None if vals[n] is None else round(vals[n] * grams / 100, 3) for n in KEYS}


# ---------- which amounts are worth asking about ----------

ASK_KCAL = 40  # Ask only when the doubt about an amount is worth at least this much energy.
ASK_MOST = 2
# Dry goods and pourables that people measure with a cup.
SCOOPED = {
    "atta", "besan", "maida", "suji", "riceflour", "jowar_flour", "bajra_flour", "dalia_raw",
    "quinoa_raw", "oats", "murmura", "rice", "sugar", "peanut", "milk", "curd", "cream",
}  # fmt: skip


def doubt(line):
    """How far off the amount may be, as a share of it. Never ask what the cook already said."""
    if line["evidence"] in ("scale", "label", "user"):
        return 0
    if line["evidence"] == "spoken":
        return 0 if line["amount"] else 0.4
    if line["unit"] == "piece" and line["amount"]:
        return 0.15  # Counted, then a typical weight each.
    return 0.5 if line["basis"] == "AI estimate" else 0.25


def answers(key, grams, spoons):
    """Amounts to choose from: the cook's own spoon or cup where one is used, otherwise grams."""
    per100 = food_of(key)["per100"]
    if (per100["fat"] or 0) > 80:
        spoon, _ = grams_per(key, "tbsp", spoons)
        if spoon:
            return [{"label": f"{n} tbsp", "grams": round(n * spoon, 1)} for n in (1, 2, 3, 4)]
    if key in SCOOPED or key.endswith("_raw"):
        cup, _ = grams_per(key, "cup", spoons)
        if cup:
            return [
                {"label": label, "grams": round(n * cup, 1)}
                for n, label in ((0.5, "½ cup"), (1, "1 cup"), (1.5, "1½ cups"), (2, "2 cups"))
            ]
    base = max(25 * round((grams or 250) / 25), 50)
    steps = [5 * round(base * n / 5) for n in (0.5, 1, 1.5, 2)]
    return [{"label": f"{g} g", "grams": float(g)} for g in steps]


def questions(lines, spoons=None):
    """At most two amounts to confirm: the ones that could change the calories most."""
    found = []
    for i, x in enumerate(lines):
        if not x["ingredient"] or x["ingredient"] == "water":
            continue
        kcal100 = food_of(x["ingredient"])["per100"]["kcal"] or 0
        if x["grams"] is None:
            worth = float("inf") if kcal100 >= 100 else 0
        else:
            worth = kcal100 * x["grams"] / 100 * doubt(x)
        if worth >= ASK_KCAL:
            found.append((worth, i, x))
    found.sort(key=lambda f: (-f[0], f[1]))
    return [
        {
            "line": i,
            "ask": f"How much {x['label']} went in?",
            "options": answers(x["ingredient"], x["grams"], spoons or {}),
        }
        for _, i, x in found[:ASK_MOST]
    ]


def total(lines):
    counted = [x for x in lines if x["ingredient"] != "water"]
    out = {}
    for n in KEYS:
        vals = [x["nutrients"][n] if x["nutrients"] else None for x in counted]
        out[n] = None if any(v is None for v in vals) else round(sum(vals), 1)
    return out


def summary(lines, cooked_weight=None, servings=None):
    t = total(lines)
    raw = round(sum(x["grams"] or 0 for x in lines), 1)
    weight = cooked_weight or raw
    return {
        "lines": lines,
        "totals": t,
        "raw_weight_g": raw,
        "cooked_weight_g": cooked_weight,
        "servings": servings,
        "serving_g": round(weight / servings, 1) if servings and weight else None,
        "per_serving": None
        if not servings
        else {n: None if v is None else round(v / servings, 1) for n, v in t.items()},
        "per100": None
        if not weight
        else {n: None if v is None else round(v * 100 / weight, 2) for n, v in t.items()},
        "needs_review": sum(1 for x in lines if x["needs_review"]),
        "basis_note": "Per 100 g uses the cooked pot weight."
        if cooked_weight
        else "Weigh the cooked pot for accurate servings. Raw weight ignores water lost or added.",
    }


def spoons_of(ctx):
    db, uid, _ = ctx
    rows = db.rows(
        "select label,grams from user_portions where user_id=?"
        " and label in ('tsp_ml','tbsp_ml','cup_ml')",
        (uid,),
    )
    return {r["label"][:-3]: r["grams"] for r in rows}


def measures_of(ctx):
    """The cook's own spoons, cup and katori. A katori of dal weighs about 1 g per ml."""
    return {**spoons_of(ctx), "katori": kitchen(ctx)["katori"]}


# ---------- what the video AI is asked ----------

PROMPT = """You are watching a home cooking video, usually Indian home cooking.
List every ingredient that goes INTO the pot, pan, cooker or bowl, in the order it is added.

For each addition give:
- t: seconds from the start of the video when it is added
- ingredient: the best key from the catalog below. Use the *_raw key for dry dal, rice, chana or rajma that is cooked in this video. Use "other" only if nothing fits, and put what you see in "name".
- name: what the cook calls it, or what it looks like
- amount and unit: one of g, kg, ml, l, tsp, tbsp, cup, katori, piece, pinch
- grams: your best estimate of the weight in grams, always
- evidence: "scale" if a kitchen-scale display is readable (use that exact number), "label" if the amount comes from a weight printed on the pack, "spoken" if the cook says the amount out loud, otherwise "visual"
- confidence: 0 to 1, how sure you are of the amount (not the identity)

Rules:
- Count oil, ghee and butter every time they are added. They matter most for calories.
- If the same ingredient is added twice, list it twice.
- Do not list things that are removed, discarded or only used for greasing a tawa unless it stays in the food.
- Include water as ingredient "water".
- If a pack weight is readable, use it with the share of the pack that goes in: half of a 500 g pack is 250 g. If only part goes in and nobody says how much, estimate the share and use "visual".
- Count things that come in pieces (eggs, onions, tomatoes) and use unit "piece". Count every spoon, cup and katori you see go in.
- Prefer spoken, label and scale amounts over visual guesses. Spoon sizes: level unless clearly heaped.
- If the cook weighs the finished dish, give cooked_weight_g. If they say how many servings, give servings.
Return only JSON that matches the schema.

Catalog (key: USDA description):
"""

SCHEMA = {
    "type": "object",
    "properties": {
        "dish_name": {"type": "string"},
        "cooked_weight_g": {"type": ["number", "null"]},
        "servings": {"type": ["integer", "null"]},
        "events": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "t": {"type": "number"},
                    "ingredient": {"type": "string"},
                    "name": {"type": "string"},
                    "amount": {"type": ["number", "null"]},
                    "unit": {"type": ["string", "null"], "enum": [*UNITS, None]},
                    "grams": {"type": ["number", "null"]},
                    "evidence": {"type": "string", "enum": list(EVIDENCE)},
                    "clip": {"type": ["integer", "null"]},
                    "confidence": {"type": "number"},
                    "note": {"type": ["string", "null"]},
                },
                "required": ["t", "ingredient", "name", "grams", "evidence", "confidence"],
            },
        },
    },
    "required": ["dish_name", "events"],
}


def catalog_text():
    return (
        "\n".join(
            f"{k}: {v['name']}"
            + (f" (also: {', '.join(v['aliases'][:4])})" if v["aliases"] else "")
            for k, v in CATALOG.items()
        )
        + "\nwater: water (0 kcal)\nother: not in this list"
    )


def instructions(count, hint=None):
    text = PROMPT + catalog_text()
    if count > 1:
        text += clips_text(count)
    return text + (f"\n\nThe cook says this dish is: {hint}" if hint else "")


def clips_text(count):
    return (
        f"\n\nThere are {count} clips of the same cook, in order. Time passes between them. "
        f'For each addition give "clip" (1 to {count}) and count t from the start of that clip. '
        "List an addition once, even if it shows in two clips."
    )


def interpret(raw, spoons, provider_name, model, demo=False):
    if not isinstance(raw, dict) or not isinstance(raw.get("events", []), list):
        raise HTTPException(502, "The video AI returned an unreadable answer. Try again.")
    lines, dropped = [], 0
    for ev in raw.get("events", [])[:200]:
        if not isinstance(ev, dict):
            dropped += 1
            continue
        try:
            ev = {k: v for k, v in ev.items() if v is not None}
            if ev.get("unit") not in UNITS:
                ev.pop("unit", None)
            if ev.get("clip") not in range(1, MAX_CLIPS + 1):
                ev.pop("clip", None)
            ev["evidence"] = ev.get("evidence") if ev.get("evidence") in EVIDENCE else "visual"
            lines.append(resolve(Event(**ev), spoons))
        except (ValueError, TypeError):
            dropped += 1
    weight = raw.get("cooked_weight_g")
    serv = raw.get("servings")
    out = summary(
        lines,
        weight if isinstance(weight, (int, float)) and 0 < weight <= 50000 else None,
        int(serv)
        if isinstance(serv, (int, float))
        and not isinstance(serv, bool)
        and float(serv).is_integer()
        and 0 < serv <= 100
        else None,
    )
    return {
        "provider": provider_name,
        "model": model,
        "demo": demo,
        "dish_name": str(raw.get("dish_name") or "My cook")[:100],
        "dropped_events": dropped,
        "questions": questions(lines, spoons),
        **out,
    }


# ---------- endpoints ----------


@app.get("/v1/cook/status")
def cook_status(ctx: Ctx):
    return cook_guard.status(ctx)


class Consent(Input):
    version: str = Field(min_length=1, max_length=60)


@app.put("/v1/cook/consent")
def allow_video(b: Consent, ctx: Ctx):
    return {"cook_consent": cook_guard.agree(ctx, b.version)}


@app.delete("/v1/cook/consent")
def stop_video(ctx: Ctx):
    cook_guard.withdraw(*ctx)
    return {"cook_consent": None}


@app.get("/v1/cook/analyses/{key}")
def analysis(key: UUID, ctx: Ctx):
    """How a request ended, for a phone that lost the connection before it heard."""
    db, uid, _ = ctx
    found = cook_guard.find(db, uid, key)
    if not found:
        raise HTTPException(404)
    return found


@app.post("/v1/cook/analyze")
def analyze(
    request: Request,
    id: UUID = Query(),
    video: list[UploadFile] = File(...),
    hint: str | None = Form(None, max_length=100),
    uid: str = Depends(identity),
):
    ai = video_ai.for_server()
    if len(video) > MAX_CLIPS:
        raise HTTPException(422, f"Send up to {MAX_CLIPS} clips for one cook.")
    if len(video) > ai.max_clips:
        raise HTTPException(422, "This video service takes one clip at a time.")
    clips, total = [], 0
    for v in video:
        mime = (v.content_type or "").split(";")[0].strip().lower()
        if mime not in VIDEO_TYPES:
            raise HTTPException(415, "Upload an MP4, MOV or 3GP video.")
        size = v.file.seek(0, os.SEEK_END)
        v.file.seek(0)
        if not size:
            raise HTTPException(422, "The video is empty.")
        lasts = length_of(v.file)
        if lasts is None:
            raise HTTPException(422, "The length of this video can’t be read. Record it with the phone’s camera.")
        clips.append(video_ai.Clip(v.file, mime, size))
        total += max(1, round(lasts))
    if sum(c.size for c in clips) > VIDEO_LIMIT:
        raise HTTPException(
            413, "This video is too large. Record at a lower quality or trim it."
        )
    # Take the day's allowance and read spoon sizes in a short transaction, then release it. The
    # provider call can take minutes and must not hold the diary's database lock meanwhile.
    with contextmanager(context)(request, uid) as ctx:
        # Local sessions are free to create, so a local server caps analyses as a whole.
        throttle(("cook", "local server") if store.LOCAL else ("cook", uid), 10)
        if done := cook_guard.earlier(ctx[0], uid, id):
            return done
        claim = cook_guard.reserve(ctx, id, total, len(clips), ai)
        spoons = measures_of(ctx)
    copies = cook_guard.Uploads(ai)
    end = {}
    try:
        answer = ai.analyze(clips, instructions(len(clips), hint), SCHEMA, copies)
        end["usd"] = answer.usd
        end["result"] = interpret(answer.raw, spoons, ai.name, ai.model, ai.demo)
        return end["result"]
    except httpx.HTTPStatusError as e:
        end["unused"] = cook_guard.never_started(e)
        code = e.response.status_code
        raise HTTPException(
            429 if code == 429 else 502,
            "The video AI is busy. Try again in a minute."
            if code == 429
            else "The video AI failed. Try again.",
        ) from None
    except (video_ai.NotStarted, httpx.HTTPError, KeyError, ValueError, IndexError) as e:
        end["unused"] = cook_guard.never_started(e)
        raise HTTPException(
            502, "The video AI returned an unreadable answer. Try again."
        ) from None
    finally:
        # The answer is recorded first: a phone that gave up waiting can still ask for it.
        try:
            cook_guard.finish(uid, id, claim, **end)
        finally:
            try:
                copies.clear()
            finally:
                if hasattr(ai, "close"):
                    ai.close()


@app.post("/v1/cook/sample")
def sample(ctx: Ctx):
    if not video_ai.demo():
        raise HTTPException(404)
    s = video_ai.SampleProvider()
    return interpret(s.analyze([], "", SCHEMA, None).raw, measures_of(ctx), s.name, s.model, s.demo)


class Line(Input):
    ingredient: str = Field(min_length=1, max_length=60)
    grams: float = Field(ge=0, le=20000)
    t: float | None = Field(None, ge=0, le=86400)
    label: str | None = Field(None, max_length=100)


class Batch(Input):
    name: str = Field("My cook", min_length=1, max_length=100)
    lines: list[Line] = Field(min_length=1, max_length=200)
    cooked_weight_g: float | None = Field(None, gt=0, le=50000)
    servings: int | None = Field(None, ge=1, le=100)
    source: Literal["video", "manual", "demo"] = "video"


def batch_summary(b):
    lines = []
    for x in b.lines:
        if x.ingredient != "water" and not known(x.ingredient):
            raise HTTPException(422, f"Unknown ingredient: {x.ingredient}")
        lines.append(
            resolve(
                Event(
                    ingredient=x.ingredient,
                    grams=x.grams,
                    evidence="user",
                    confidence=1,
                    t=x.t,
                    name=x.label,
                )
            )
        )
    return summary(lines, b.cooked_weight_g, b.servings)


@app.post("/v1/cook/preview")
def cook_preview(b: Batch, ctx: Ctx):
    return batch_summary(b)


@app.get("/v1/ingredients/search")
def ingredients(ctx: Ctx, q: str = Query("", max_length=100)):
    if not q.strip():
        keys = list(CATALOG)[:30]
    else:
        nq = norm(q)
        scored = []
        for k, v in CATALOG.items():
            names = [norm(n) for n in [k.replace("_", " "), v["name"], *v["aliases"]]]
            s = max(
                1.0
                if nq == n
                else 0.92
                if nq in n
                else SequenceMatcher(None, nq, n).ratio() * 0.85
                for n in names
            )
            scored.append((s, k))
        keys = [k for s, k in sorted(scored, reverse=True)[:20] if s >= 0.5]
        if len(keys) < 8 or (scored and max(scored)[0] < 0.9):
            keys += [k for k in usda_match(q, 8) if k not in keys]
    return [
        {
            "id": k,
            "name": food_of(k)["name"],
            "aliases": CATALOG[k]["aliases"][:3] if k in CATALOG else [],
            "state": CATALOG[k]["state"] if k in CATALOG else "as bought",
            "per100": food_of(k)["per100"],
            "units": PORTIONS.get(k, {}).get("units", {}),
            "source": "core list" if k in ING else "USDA SR Legacy",
        }
        for k in keys
    ]


def demo_name(name):
    """A made-up cook says so in its name, because the name is what lists and the diary show."""
    mark = "DEMO · "
    own = name[len(mark.strip()):].strip() if name.upper().startswith(mark.strip()) else name
    return (mark + (own or "My cook"))[:100]


@app.post("/v1/cooks")
def save_cook(b: Batch, ctx: Ctx):
    db, uid, _ = ctx
    s = batch_summary(b)
    if s["totals"]["kcal"] is None:
        raise HTTPException(422, "Every line needs grams before saving.")
    weight = s["cooked_weight_g"] or s["raw_weight_g"]
    if not weight:
        raise HTTPException(422, "The cook has no weight.")
    cid = uuid4().hex
    demo = b.source == "demo"
    food = {
        "id": "cook-" + cid,
        "kind": "cook",
        "group": "My cooks",
        "name": demo_name(b.name) if demo else b.name,
        "hindi": "",
        "aliases": [],
        "per100": s["per100"],
        "oil": False,
        "review": "your recipe",
        "source": {"video": "Your cooking video", "manual": "Your recipe", "demo": "fitbuds demo"}[b.source],
        # The diary shows this instead of "Your cook".
        **({"demo": True, "basis": "Demo, not your cooking"} if demo else {}),
        "source_id": cid,
        "version": "1",
        "updated_at": datetime.now(UTC).date().isoformat(),
        "unit": "serving" if s["serving_g"] else "g",
        "portion": s["serving_g"] or 100,
        "yield_g": weight,
        "cooked_weight_g": s["cooked_weight_g"],
        "servings": s["servings"],
        "totals": s["totals"],
        "lines": [
            {k: x[k] for k in ("t", "ingredient", "name", "label", "grams", "basis")}
            for x in s["lines"]
        ],
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    db.sql("insert into cooks values (?,?,?)", (uid, cid, dump(food)))
    # The list has been checked and saved, so the AI's own copy of it is no longer needed.
    db.sql("delete from cook_analyses where user_id=? and state='done'", (uid,))
    return food


@app.get("/v1/cooks")
def list_cooks(ctx: Ctx):
    db, uid, _ = ctx
    rows = [
        json.loads(r["data"]) for r in db.rows("select data from cooks where user_id=?", (uid,))
    ]
    return sorted(rows, key=lambda f: f["created_at"], reverse=True)


@app.delete("/v1/cooks/{key}")
def delete_cook(key: str, ctx: Ctx):
    db, uid, _ = ctx
    if not db.one("select id from cooks where user_id=? and id=?", (uid, key)):
        raise HTTPException(404)
    db.sql("delete from cooks where user_id=? and id=?", (uid, key))
    return {"deleted": True}


class Spoons(Input):
    tsp_ml: float = Field(ge=2, le=10)
    tbsp_ml: float = Field(ge=7, le=30)
    cup_ml: float | None = Field(None, ge=80, le=500)


@app.put("/v1/portions/spoons")
def calibrate_spoons(s: Spoons, ctx: Ctx):
    db, uid, _ = ctx
    for k, v in s.model_dump(exclude_none=True).items():
        db.sql(
            "insert into user_portions values (?,?,?) on conflict(user_id,label) do update set grams=excluded.grams",
            (uid, k, v),
        )
    return spoons_of(ctx)
