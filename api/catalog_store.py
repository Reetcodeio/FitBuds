"""Read-only full-text catalog shared by local and hosted API workers."""

import hashlib
import json
import math
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from .food import KEYS, ROOT

OFF_SOURCE = "Open Food Facts contributors · ODbL"
USDA_SOURCE = "USDA FoodData Central"
DEFAULT_PATH = ROOT / "var/catalog.sqlite3"


def path():
    supplied = os.getenv("FITBUDS_CATALOG")
    if supplied:
        return Path(supplied).resolve()
    return DEFAULT_PATH if DEFAULT_PATH.is_file() else ROOT / "data" / "catalog-starter.sqlite3"


def connection():
    return sqlite3.connect(path().as_uri() + "?mode=ro", uri=True, timeout=5)


def number(value):
    try:
        v = float(value)
        return v if math.isfinite(v) and v >= 0 else None
    except (ValueError, TypeError, OverflowError):
        return None


def gtin(code):
    s = str(code or "").strip()
    if len(s) not in (8, 12, 13, 14) or not s.isascii() or not s.isdigit():
        return ""
    if sum(int(v) * (1 if i % 2 == 0 else 3) for i, v in enumerate(reversed(s))) % 10:
        return ""
    return s.zfill(14)


def normalize(name, brand, code, source, source_id, nutrients, serving=None, version=None):
    name = " ".join(str(name or "").split())[:220]
    brand = " ".join(str(brand or "").split())[:120]
    values = {k: number(nutrients.get(k)) for k in KEYS}
    if not name or not source_id or values["kcal"] is None or values["kcal"] > 950:
        return None
    if any(
        values[k] is not None and values[k] > 105 for k in KEYS if k not in ("kcal", "sodium")
    ):
        return None
    canonical = gtin(code)
    key = (
        "ext-g-" + canonical
        if canonical
        else "ext-i-"
        + hashlib.sha256((source + "/" + str(source_id)).encode()).hexdigest()[:32]
    )
    portion = number(serving)
    return dict(
        id=key,
        kind="product",
        name=name,
        brand=brand,
        barcode=canonical,
        source=source,
        source_id=str(source_id),
        version=str(version or "source snapshot"),
        updated_at=str(version or ""),
        per100=values,
        portion=portion if portion and portion <= 5000 else 100,
        unit="serving",
        hindi="",
        aliases=[brand] if brand else [],
        group="Expanded catalog",
        oil=False,
        review="source record",
        allergens=None,
        diet=None,
        jain=None,
        flags=[],
        notes=source,
    )


def from_off(rec):
    unit = str(rec.get("product_quantity_unit") or "").lower()
    volume_label = re.search(
        r"\d[\d.,]*\s*(?:ml|cl|dl|l|litres?|liters?|fl\.?\s*oz)\b",
        str(rec.get("quantity") or "") + " " + str(rec.get("serving_size") or ""),
        re.I,
    )
    if (
        volume_label
        or unit in ("l", "cl", "ml", "dl")
        or "ml" in str(rec.get("nutrition_data_per") or "")
    ):
        return None
    n = rec.get("nutriments") or {}
    values = {
        k: number(n.get(f"{key}_100g"))
        for k, key in zip(
            KEYS,
            ("energy-kcal", "proteins", "carbohydrates", "fat", "fiber", "sugars", "sodium"),
            strict=True,
        )
    }
    if values["sodium"] is not None:
        values["sodium"] *= 1000
    if values["kcal"] is None and number(n.get("energy-kj_100g")) is not None:
        values["kcal"] = round(float(n["energy-kj_100g"]) / 4.184, 3)
    code = rec.get("code") or rec.get("_id")
    return normalize(
        rec.get("product_name_en") or rec.get("product_name"),
        rec.get("brands"),
        code,
        OFF_SOURCE,
        code,
        values,
        rec.get("serving_quantity") if rec.get("serving_quantity_unit") == "g" else None,
        rec.get("last_modified_t"),
    )


FDC_IDS = {
    1008: "kcal",
    1003: "protein",
    1005: "carbs",
    1004: "fat",
    1079: "fiber",
    2000: "sugar",
    1063: "sugar",
    1093: "sodium",
}


def from_fdc(rec):
    # USDA branded values below use foodNutrients per 100 g, never labelNutrients per serving.
    if str(rec.get("servingSizeUnit") or "").lower() in ("ml", "l", "fl oz"):
        return None
    values = {}
    for row in rec.get("foodNutrients") or []:
        nested = row.get("nutrient") or {}
        nutrient = FDC_IDS.get(row.get("nutrientId", nested.get("id")))
        if nutrient:
            values[nutrient] = row.get("value", row.get("amount"))
    return normalize(
        rec.get("description"),
        rec.get("brandName") or rec.get("brandOwner"),
        rec.get("gtinUpc"),
        USDA_SOURCE,
        rec.get("fdcId"),
        values,
        rec.get("servingSize") if str(rec.get("servingSizeUnit")).lower() == "g" else None,
        rec.get("publicationDate") or rec.get("publishedDate"),
    )


def pack(f):
    return json.dumps(
        [
            f["source_id"],
            f["version"],
            f.get("barcode", ""),
            f["portion"],
            [f["per100"][k] for k in KEYS],
            f.get("basis"),
        ],
        separators=(",", ":"),
        ensure_ascii=False,
    )


def expand(row):
    key, source, name, brand, payload = row
    compact = json.loads(payload)
    if isinstance(compact, dict):
        return compact
    source_id, version, code, grams, vals, basis = compact
    f = normalize(name, brand, code, source, source_id, dict(zip(KEYS, vals, strict=True)), grams, version)
    f["id"] = key
    if basis:
        f["basis"] = basis
        f["notes"] = (
            "Measured cafeteria plate. The name describes the heaviest recorded ingredients."
        )
    return f


def browse(after="", limit=30):
    if not path().is_file():
        return []
    with closing(connection()) as db:
        rows = db.execute(
            "select id,source,name,brand,data from products where id>? order by id limit ?",
            (after, limit),
        ).fetchall()
    return [expand(row) for row in rows]


def get(key):
    if not path().is_file():
        return None
    with closing(connection()) as db:
        row = db.execute(
            "select id,source,name,brand,data from products where id=?", (key,)
        ).fetchone()
    return expand(row) if row else None


def search(term, limit=25):
    words = re.findall(r"[^\W_]+", term or "", re.UNICODE)[:8]
    if not words or len(term.strip()) < 2 or not path().is_file():
        return []
    expression = " AND ".join('"' + w[:50] + '"*' for w in words)
    with closing(connection()) as db:
        rows = db.execute(
            "select p.id,p.source,p.name,p.brand,p.data from names join products p on p.rowid=names.rowid where names match ? order by rank limit ?",
            (expression, limit),
        ).fetchall()
    return [expand(r) for r in rows]


def stats():
    if not path().is_file():
        return {"indexed": 0, "sources": {}}
    with closing(connection()) as db:
        return json.loads(db.execute("select data from manifest").fetchone()[0])
