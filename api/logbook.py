"""Diary tools modelled on MyFitnessPal: quick add, My foods, copying a meal, exercise
and water. Every write is idempotent on a client-chosen ID, like diary entries."""

import json
import time
from datetime import UTC, datetime
from uuid import UUID, uuid5

from fastapi import HTTPException
from pydantic import Field

from .db import dump
from .food import KEYS
from .main import Ctx, Date, Entry, Meal, Portion, app, entries, extras, kitchen, listed, save
from .packages import check_label, product
from .targets import Input

# A quick add is stored as one notional 100 g serving, so "per 100 g" equals the
# values the person typed and the diary maths needs no special case.
QUICK_G = 100.0


class QuickAdd(Input):
    id: UUID
    date: Date
    meal: Meal
    name: str = Field("", max_length=60)
    kcal: float | None = Field(None, ge=0, le=10000)
    protein: float | None = Field(None, ge=0, le=1000)
    carbs: float | None = Field(None, ge=0, le=1000)
    fat: float | None = Field(None, ge=0, le=1000)


def quick(ctx, b: QuickAdd, edit: bool):
    p, c, f = (b.protein or 0, b.carbs or 0, b.fat or 0)
    kcal = b.kcal
    if not kcal:
        # Like MyFitnessPal: macros alone give the energy
        # (4 kcal/g for protein and carbohydrate, 9 kcal/g for fat).
        kcal = 4 * (p + c) + 9 * f
    if kcal <= 0:
        raise HTTPException(422, "Enter the calories, or the protein, carbs and fat.")
    code = "quick-" + str(b.id)
    values = {
        "kcal": kcal,
        "protein": p,
        "carbs": c,
        "fat": f,
        # Nobody is asked for these, so they are unknown rather than zero.
        "fiber": None,
        "sugar": None,
        "sodium": None,
    }
    food = dict(
        id="label-" + code,
        kind="quick",
        group="Quick add",
        name=b.name.strip() or "Quick add",
        hindi="",
        aliases=[],
        source="Quick add",
        source_id=code,
        version=str(time.time_ns()),
        updated_at=datetime.now(UTC).isoformat(),
        review="quick add",
        # Only what the person entered counts; anything left blank counts as zero.
        per100=values,
        portion=QUICK_G,
        unit="serving",
        oil=False,
        allergens=None,
        flags=[],
        notes="Quick add counts only the values you entered.",
    )
    db, uid, _ = ctx
    exists = db.one("select id from diary_entries where user_id=? and id=?", (uid, str(b.id)))
    if edit and not exists:
        raise HTTPException(404)
    old = db.one("select data from labels where user_id=? and barcode=?", (uid, code))
    if old and not edit and json.loads(old["data"])["per100"] != values:
        raise HTTPException(409, "This save key was used for another entry.")
    db.sql(
        "insert into labels values (?,?,?) on conflict(user_id,barcode) do update set data=excluded.data",
        (uid, code, dump(food)),
    )
    row = Entry(
        id=b.id, date=b.date, meal=b.meal, food_id=food["id"], grams=QUICK_G, source="quick"
    )
    return save(ctx, row, edit)


@app.post("/v1/diary/quick")
def quick_add(b: QuickAdd, ctx: Ctx):
    return quick(ctx, b, False)


@app.put("/v1/diary/quick/{key}")
def quick_edit(key: UUID, b: QuickAdd, ctx: Ctx):
    if key != b.id:
        raise HTTPException(422, "Entry ID must match.")
    return quick(ctx, b, True)


class CopyMeal(Input):
    id: UUID
    from_date: Date
    to_date: Date
    meal: Meal
    to_meal: Meal | None = None


@app.post("/v1/diary/copy")
def copy_meal(b: CopyMeal, ctx: Ctx):
    rows = [e for e in entries(ctx, b.from_date) if e["meal"] == b.meal]
    if not rows:
        raise HTTPException(404, f"Nothing was logged for {b.meal} that day.")
    keep = [k for k in Portion.model_fields if k not in ("source", "scan_id")]
    return [
        save(
            ctx,
            Entry(
                **{k: e[k] for k in keep},
                id=uuid5(b.id, str(i)),
                date=b.to_date,
                meal=b.to_meal or b.meal,
                source="copy",
            ),
        )
        for i, e in enumerate(rows)
    ]


class MyFood(Input):
    id: UUID
    name: str = Field(min_length=1, max_length=100)
    brand: str = Field("", max_length=60)
    serving_label: str = Field("1 serving", min_length=1, max_length=40)
    serving_g: float = Field(gt=0, le=5000)
    # Per serving, as printed on a label.
    nutrients: dict[str, float | None]


@app.post("/v1/foods/mine")
def create_food(b: MyFood, ctx: Ctx):
    if set(b.nutrients) - set(KEYS):
        raise HTTPException(422, "Unknown nutrient field.")
    name = b.name.strip()
    if not name:
        raise HTTPException(422, "Enter the food name.")
    values = {
        k: None if b.nutrients.get(k) is None else b.nutrients[k] * 100 / b.serving_g
        for k in KEYS
    }
    check_label(values)
    code = "my-" + str(b.id)
    f = product(code, name, values, b.serving_g, True, str(time.time_ns()))
    brand = b.brand.strip()
    f.update(
        group="My foods",
        source="My food",
        review="your food",
        brand=brand,
        serving_label=b.serving_label.strip() or "1 serving",
        notes=(brand + ". " if brand else "") + "Values you entered.",
    )
    ctx[0].sql(
        "insert into labels values (?,?,?) on conflict(user_id,barcode) do update set data=excluded.data",
        (ctx[1], code, dump(f)),
    )
    return listed(f, kitchen(ctx))


@app.get("/v1/foods/mine")
def my_foods(ctx: Ctx):
    """Foods this person created and package labels they entered, newest first."""
    rows = [
        json.loads(r["data"])
        for r in ctx[0].rows("select data from labels where user_id=?", (ctx[1],))
    ]
    ports = kitchen(ctx)
    return [
        listed(f, ports)
        for f in sorted(rows, key=lambda f: f.get("updated_at", ""), reverse=True)
        if f["kind"] != "quick" and not f.get("hidden")
    ]


@app.delete("/v1/foods/mine/{key}")
def remove_food(key: str, ctx: Ctx):
    # Old diary entries keep their snapshot and can still be reopened, so the food is
    # hidden rather than deleted.
    db, uid, _ = ctx
    code = key.removeprefix("label-")[:80]
    row = db.one("select data from labels where user_id=? and barcode=?", (uid, code))
    if not row or json.loads(row["data"])["kind"] == "quick":
        raise HTTPException(404)
    f = {**json.loads(row["data"]), "hidden": True}
    db.sql("update labels set data=? where user_id=? and barcode=?", (dump(f), uid, code))
    return {"deleted": True}


class Exercise(Input):
    id: UUID
    date: Date
    name: str = Field(min_length=1, max_length=60)
    minutes: float = Field(gt=0, le=1440)
    kcal: float = Field(ge=0, le=5000)


@app.post("/v1/exercise")
def add_exercise(b: Exercise, ctx: Ctx):
    db, uid, _ = ctx
    name = b.name.strip()
    if not name:
        raise HTTPException(422, "Enter the exercise name.")
    data = {**b.model_dump(mode="json"), "name": name}
    old = db.one("select data from exercise_entries where user_id=? and id=?", (uid, str(b.id)))
    if old:
        prev = json.loads(old["data"])
        if {k: prev[k] for k in data} != data:
            raise HTTPException(409, "This save key was used for another entry.")
        return prev
    data["logged_at"] = time.time_ns()
    db.sql(
        "insert into exercise_entries values (?,?,?,?)",
        (uid, str(b.id), str(b.date), dump(data)),
    )
    return data


@app.delete("/v1/exercise/{key}")
def remove_exercise(key: UUID, ctx: Ctx):
    db, uid, _ = ctx
    if not db.sql(
        "delete from exercise_entries where user_id=? and id=?", (uid, str(key))
    ).rowcount:
        raise HTTPException(404)
    return {"deleted": True}


class Water(Input):
    date: Date
    ml: int = Field(ge=0, le=10000)


@app.put("/v1/water")
def water(b: Water, ctx: Ctx):
    db, uid, _ = ctx
    db.sql(
        "insert into water_logs values (?,?,?) on conflict(user_id,date) do update set ml=excluded.ml",
        (uid, str(b.date), b.ml),
    )
    return extras(ctx, b.date)


class WaterAddition(Water):
    id: UUID
    ml: int = Field(gt=0, le=10000)


@app.post("/v1/water/add")
def add_water(b: WaterAddition, ctx: Ctx):
    db, uid, _ = ctx
    on = str(b.date)
    token = str(b.id)
    inserted = db.one(
        "insert into water_additions(user_id,id,date,ml) values (?,?,?,?) "
        "on conflict(user_id,id) do nothing returning id", (uid, token, on, b.ml))
    if inserted:
        total = db.one(
            "insert into water_logs(user_id,date,ml) values (?,?,?) "
            "on conflict(user_id,date) do update set ml=water_logs.ml+excluded.ml "
            "where water_logs.ml+excluded.ml <= 10000 returning ml", (uid, on, b.ml))
        if total is None:
            raise HTTPException(422, "This would exceed the diary's daily water limit.")
    else:
        previous = db.one("select date,ml from water_additions where user_id=? and id=?", (uid, token))
        if previous["date"] != on or previous["ml"] != b.ml:
            raise HTTPException(409, "This water entry was already saved with a different amount.")
    return extras(ctx, b.date)
