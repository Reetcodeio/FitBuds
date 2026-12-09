import json
import os
import re
import time
from datetime import UTC, datetime
from typing import Literal

import httpx
from fastapi import HTTPException
from pydantic import Field

from .db import dump
from .food import KEYS, flags
from .main import Ctx, app, item, kitchen, throttle
from .targets import Input
from .retail import retail_codes
from .photo_scan import has_water_name, OTHER_DRINKS, words


class Label(Input):
    name: str = Field(min_length=1, max_length=100)
    serving: float = Field(gt=0, le=5000)
    unit: Literal["g", "oz", "ml"] = "g"
    density_g_ml: float | None = Field(None, gt=0, le=3)
    nutrients: dict[str, float | None]


# Highest physically possible value per 100 g. Pure fat is 900 kcal; table salt is
# about 38,800 mg sodium. Anything above is a typo, a kJ figure or a per-pack value.
CEILING = {
    "kcal": 900,
    "protein": 100,
    "carbs": 100,
    "fat": 100,
    "fiber": 100,
    "sugar": 100,
    "sodium": 40000,
}
NAMES = {"kcal": "energy", "carbs": "carbohydrate", "sodium": "sodium"}


def check_label(values):
    for k, top in CEILING.items():
        v = values.get(k)
        if v is not None and v > top:
            if k == "kcal":
                raise HTTPException(
                    422,
                    "Energy is more than 900 kcal per 100 g. If the label shows kJ, "
                    "divide by 4.184, and check the serving weight.",
                )
            raise HTTPException(
                422,
                f"Check the label: {NAMES.get(k, k)} is more than the serving weighs.",
            )
    grams = sum(values.get(k) or 0 for k in ("protein", "carbs", "fat"))
    if grams > 105:
        raise HTTPException(
            422,
            "Check the label: protein, carbohydrate and fat add up to more than the serving.",
        )


def barcode(code):
    if not re.fullmatch(r"\d{8}|\d{12,14}", code, flags=re.ASCII):
        raise HTTPException(422, "Enter an 8, 12, 13 or 14 digit barcode.")


def product(code, name, values, serving, private, version):
    source = "Personal package label" if private else "Open Food Facts · ODbL"
    if any(v is not None and v < 0 for v in values.values()):
        raise HTTPException(422, "Nutrients must be nonnegative.")
    if not values.get("kcal") and values.get("kcal") != 0:
        raise HTTPException(422, "Enter energy from the label.")
    return dict(
        id=("label-" if private else "off-") + code,
        kind="product",
        group="Packaged",
        name=name,
        hindi="",
        aliases=[],
        source=source,
        source_id=code,
        barcode=code,
        version=version,
        updated_at=datetime.now(UTC).isoformat(),
        review="personal label" if private else "community label",
        per100=values,
        portion=serving,
        unit="serving",
        oil=False,
        allergens=None,
        flags=flags(values),
        notes=source,
    )


@app.put("/v1/foods/barcode/{code}")
def personal_label(code: str, b: Label, ctx: Ctx):
    barcode(code)
    throttle((ctx[1], "barcode"), 90)
    if set(b.nutrients) - set(KEYS):
        raise HTTPException(422, "Unknown nutrient field.")
    if b.unit == "ml" and not b.density_g_ml:
        raise HTTPException(422, "A volume requires a measured density or grams per serving.")
    name = b.name.strip()
    if not name:
        raise HTTPException(422, "Enter the product name.")
    g = b.serving * ({"g": 1, "oz": 28.349523125, "ml": b.density_g_ml}[b.unit])
    values = {k: None if b.nutrients.get(k) is None else b.nutrients[k] * 100 / g for k in KEYS}
    check_label(values)
    f = product(code, name, values, g, True, str(time.time_ns()))
    ctx[0].sql(
        "insert into labels values (?,?,?) on conflict(user_id,barcode) do update set data=excluded.data",
        (ctx[1], code, dump(f)),
    )
    return item(f, kitchen(ctx))


def barcode_item(record, hydration, ctx):
    food = json.loads(record["data"])
    if hydration and has_water_name([food["name"]]) and food["per100"].get("kcal") == 0:
        return {"kind": "water", "name": food["name"], "barcode": food["barcode"]}
    return item(food, kitchen(ctx))


@app.get("/v1/foods/barcode/{code}")
def lookup(code: str, ctx: Ctx, symbology: str = "", hydration: bool = False):
    barcode(code)
    db, uid, _ = ctx
    throttle((uid, "barcode"), 90)
    keys = retail_codes(code, symbology)
    for candidate in keys:
        row = db.one("select data from labels where user_id=? and barcode=?", (uid, candidate))
        if row:
            return barcode_item(row, hydration, ctx)
    placeholders = ",".join("?" for _ in keys)
    cache = db.one(f"select * from off_cache where barcode in ({placeholders}) order by fetched_at desc limit 1", keys)
    if cache and time.time() - cache["fetched_at"] < 30 * 86400:
        return barcode_item(cache, hydration, ctx)
    from .catalog_store import get, gtin
    for candidate in keys:
        canonical = gtin(candidate)
        expanded = get("ext-g-" + canonical) if canonical else None
        if expanded:
            return barcode_item({"data": dump(expanded)}, hydration, ctx)
    if os.getenv("OFF_LOOKUP", "0") != "1":
        if cache:
            return dict(barcode_item(cache, hydration, ctx), stale=True)
        raise HTTPException(404, "No cached label. Enter the package label.")
    throttle((uid, "off"), 12)
    try:
        # Use the UPC-A/EAN-13 form for the external catalog. Keep private labels under their original keys.
        remote = keys[0]
        if len(remote) == 12:
            remote = "0" + remote
        elif len(remote) == 14 and remote.startswith("0"):
            remote = remote[1:]
        r = httpx.get(
            f"https://world.openfoodfacts.org/api/v2/product/{remote}.json",
            params={"fields": "product_name,categories_tags,nutriments,serving_quantity,serving_quantity_unit,last_modified_t,nutrition_data_per,product_quantity_unit"},
            headers={"User-Agent": os.environ["OFF_USER_AGENT"]},
            timeout=5,
        )
        if r.status_code == 404:
            raise HTTPException(404, "Product missing from the catalog. Enter the printed label.")
        r.raise_for_status()
        data = r.json()
        if data.get("status") != 1:
            raise HTTPException(404, "Product missing from the catalog. Enter the printed label.")
        p = data["product"]
        title = p.get("product_name") or ""
        categories = set(p.get("categories_tags") or [])
        water = has_water_name([title]) or bool(categories & {
            "en:waters", "en:mineral-waters", "en:spring-waters", "en:natural-mineral-waters",
            "en:still-waters", "en:carbonated-waters", "en:unflavoured-waters"})
        other = set(words(title + " " + " ".join(categories)).split()) & OTHER_DRINKS
        nutrients = p.get("nutriments") or {}
        nonzero = any(float(nutrients.get(k) or 0) > 0 for k in ("energy-kcal_100g", "energy_100g", "sugars_100g", "carbohydrates_100g"))
        if hydration and water and not other and not nonzero:
            return {"kind": "water", "name": title or "Bottled water", "barcode": code}
        if p.get("product_quantity_unit") in ("ml", "l", "cl") or "ml" in str(
            p.get("nutrition_data_per", "")
        ):
            raise HTTPException(
                422, "Use the package label with a measured gram weight for liquids."
            )
        ns = p.get("nutriments", {})
        names = (
            "energy-kcal",
            "proteins",
            "carbohydrates",
            "fat",
            "fiber",
            "sugars",
            "sodium",
        )
        values = {
            k: (
                None
                if ns.get(n + "_100g") is None
                else float(ns[n + "_100g"]) * (1000 if n == "sodium" else 1)
            )
            for k, n in zip(KEYS, names, strict=True)
        }
        g = (
            float(p.get("serving_quantity") or 100)
            if p.get("serving_quantity_unit") == "g"
            else 100
        )
        f = product(
            code,
            p.get("product_name") or code,
            values,
            g,
            False,
            str(p["last_modified_t"]),
        )
        db.sql(
            "insert into off_cache values (?,?,?) on conflict(barcode) do update set fetched_at=excluded.fetched_at,data=excluded.data",
            (code, time.time(), dump(f)),
        )
        return item(f, kitchen(ctx))
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        if cache:
            return dict(barcode_item(cache, hydration, ctx), stale=True)
        raise HTTPException(
            503, "Could not reach the product catalog. Retry or enter the label."
        ) from None
