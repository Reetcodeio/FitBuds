"""Optional diary features use the same food snapshots and user-scoped transactions."""

import csv
import io
import os
import json
import time
from collections import defaultdict
from datetime import date, timedelta
from typing import Literal
from uuid import UUID, uuid5

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import Field
from . import main, logbook
from .addon_access import tier
from .db import dump
from .food import ING
from .health_links import daily
from .targets import Input, Body, targets

router = APIRouter(prefix="/v1/addons")
MEALS = ("breakfast", "lunch", "dinner", "snacks")


def write(ctx, kind, key, day, data):
    ctx[0].sql(
        "insert into addon_records values (?,?,?,?,?) on conflict(user_id,kind,id) do update set day=excluded.day,data=excluded.data",
        (ctx[1], kind, str(key), str(day), dump(data)),
    )
    return data


def read(ctx, kind, key, default=None):
    row = ctx[0].one(
        "select data from addon_records where user_id=? and kind=? and id=?",
        (ctx[1], kind, str(key)),
    )
    return json.loads(row["data"]) if row else default


def records(ctx, kind, begin="", end="9999-12-31"):
    return [
        json.loads(r["data"])
        for r in ctx[0].rows(
            "select data from addon_records where user_id=? and kind=? and day between ? and ? order by day,id",
            (ctx[1], kind, str(begin), str(end)),
        )
    ]


@router.get("/status")
def status(ctx: main.Ctx):
    from .meal_capture import cloud
    from .plate_vision import available

    return {
        "local_model": available(),
        "tier": tier(ctx[0], ctx[1]),
        "cloud_photo": cloud(),
        "grocery_partner": bool(os.getenv("INSTACART_API_KEY")),
        "hide_numbers": ctx[2]["hide_numbers"],
    }


class Goals(Input):
    kcal: int | None = Field(None, ge=1, le=8000)
    protein: float | None = Field(None, ge=0, le=600)
    carbs: float | None = Field(None, ge=0, le=1200)
    fat: float | None = Field(None, ge=0, le=500)
    meals: dict[main.Meal, int] = Field(default_factory=dict)
    percentages: dict[Literal["protein", "carbs", "fat"], int] | None = None
    adjustment: Literal["manual", "wearable", "none"] = "manual"


@router.put("/goals/{day}")
def goals(day: main.Date, b: Goals, ctx: main.Ctx):
    if any(v < 0 or v > 8000 for v in b.meals.values()):
        raise HTTPException(422, "Check each meal goal.")
    v = b.model_dump(exclude_none=True)
    if (
        b.kcal is not None
        or b.meals
        or b.percentages is not None
        or any(k in v for k in ("fat", "carbs", "protein"))
    ):
        body = ctx[2].get("body")
        if not body or body.get("age", 0) < 18:
            raise HTTPException(
                422, "Set an adult profile in the diary before adding nutrition goals."
            )
        if b.kcal is not None:
            v["kcal"] = targets(Body(**{**body, "override": b.kcal}))["kcal"]
        energy = int(v.get("kcal") or (ctx[2].get("targets") or {}).get("kcal") or 0)
        if b.percentages is not None:
            percentages = b.percentages
            if (
                any(x is not None for x in (b.protein, b.carbs, b.fat))
                or not energy
                or set(percentages) != {"protein", "carbs", "fat"}
                or min(percentages.values()) < 0
                or sum(percentages.values()) != 100
            ):
                raise HTTPException(
                    422, "Use either grams or three percentages that add to 100."
                )
            for key, percent in percentages.items():
                v[key] = round(energy * percent / (100 * (9 if key == "fat" else 4)), 1)
        if sum(b.meals.values()) > energy:
            raise HTTPException(422, "The meal goals exceed your daily goal.")
    return write(ctx, "goals", day, day, v)


def day_settings(ctx, day, manual):
    g = read(ctx, "goals", day, {})
    h = daily(ctx[0], ctx[1], day)
    method = g.get("adjustment", "manual")
    movement = (
        (h["active_kcal"] or 0) if method == "wearable" else (0 if method == "none" else manual)
    )
    return {
        "day_goals": {**(ctx[2].get("targets") or {}), **g},
        "activity": h,
        "exercise_kcal": movement,
        "manual_exercise_kcal": manual,
    }


@router.get("/digest/{day}")
def digest(day: main.Date, ctx: main.Ctx):
    rows = main.entries(ctx, day)
    totals = main.totals(rows)
    by_meal = {m: main.totals([r for r in rows if r["meal"] == m]) for m in MEALS}
    carbs = totals["carbs"]
    fiber = totals["fiber"]
    return {
        "day": day,
        "count": len(rows),
        "meals": by_meal,
        "totals": totals,
        "net_carbs": None
        if carbs is None or fiber is None
        else round(max(0, carbs - fiber), 2),
        "top_energy": [
            {"name": r["name"], "kcal": r["nutrients"]["kcal"]}
            for r in sorted(rows, key=lambda x: -(x["nutrients"]["kcal"] or 0))[:3]
        ],
        **main.extras(ctx, day),
    }


class Multiday(Input):
    id: UUID
    origin: main.Date
    destinations: list[main.Date] = Field(min_length=1, max_length=31)
    meal: main.Meal


@router.post("/copy")
def copy(b: Multiday, ctx: main.Ctx):
    if b.origin in b.destinations:
        raise HTTPException(422, "Choose different destination dates.")
    existing = read(ctx, "copy", b.id)
    body = b.model_dump(mode="json")
    if existing:
        if existing["input"] != body:
            raise HTTPException(409, "Copy request changed.")
        return existing["result"]
    total = 0
    for d in sorted(set(b.destinations)):
        total += len(
            logbook.copy_meal(
                logbook.CopyMeal(
                    id=uuid5(b.id, str(d)), from_date=b.origin, to_date=d, meal=b.meal
                ),
                ctx,
            )
        )
    result = {"logged": total}
    write(ctx, "copy", b.id, b.origin, {"input": body, "result": result})
    return result


class Plan(Input):
    id: UUID
    day: main.Date
    meal: main.Meal
    food_id: str = Field(min_length=1, max_length=80)
    grams: float = Field(gt=0, le=5000)


@router.put("/plan")
def plan(b: Plan, ctx: main.Ctx):
    f = main.getfood(ctx, b.food_id)
    old = read(ctx, "plan", b.id)
    if old and old.get("logged"):
        raise HTTPException(409, "This planned meal has already been logged.")
    groceries = {}
    if f.get("ingredients") and f.get("yield_g"):
        groceries = {
            ING[k]["name"] if k in ING else k: round(float(g) * b.grams / f["yield_g"], 1)
            for k, g in f["ingredients"].items()
        }
    if not groceries:
        groceries[f["name"]] = b.grams
    return write(
        ctx,
        "plan",
        b.id,
        b.day,
        {
            **b.model_dump(mode="json"),
            "name": f["name"],
            "groceries": groceries,
            "method": f.get("method", ""),
            "prepared": False,
            "logged": False,
        },
    )


class Preparation(Input):
    prepared: bool


@router.put("/plan/{key}/prep")
def prep(key: UUID, b: Preparation, ctx: main.Ctx):
    record = read(ctx, "plan", key)
    if not record:
        raise HTTPException(404, "Planned food not found.")
    record["prepared"] = b.prepared
    return write(ctx, "plan", key, record["day"], record)


@router.get("/plan")
def week(start: main.Date, ctx: main.Ctx):
    items = records(ctx, "plan", start, start + timedelta(days=6))
    sums = defaultdict(float)
    for row in items:
        for name, g in row["groceries"].items():
            sums[name] += g
    checked = read(ctx, "cart", start, {})
    return {
        "items": items,
        "groceries": [
            {"name": name, "grams": round(g, 1), "checked": bool(checked.get(name))}
            for name, g in sorted(sums.items())
        ],
    }


class Groceries(Input):
    start: main.Date
    name: str = Field(min_length=1, max_length=220)
    checked: bool


@router.put("/groceries")
def grocery(b: Groceries, ctx: main.Ctx):
    v = read(ctx, "cart", b.start, {})
    v[b.name] = b.checked
    return write(ctx, "cart", b.start, b.start, v)


@router.post("/plan/{key}/log")
def log_plan(key: UUID, ctx: main.Ctx):
    p = read(ctx, "plan", key)
    if not p:
        raise HTTPException(404, "Planned food not found.")
    entry = main.save(
        ctx,
        main.Entry(
            id=uuid5(key, "planned-food"),
            date=p["day"],
            meal=p["meal"],
            food_id=p["food_id"],
            grams=p["grams"],
        ),
        edit=False,
    )
    write(ctx, "plan", key, p["day"], {**p, "logged": True})
    return entry


@router.delete("/plan/{key}")
def remove_plan(key: UUID, ctx: main.Ctx):
    ctx[0].sql(
        "delete from addon_records where user_id=? and kind='plan' and id=?", (ctx[1], str(key))
    )
    return {"ok": True}


class Fast(Input):
    action: Literal["start", "stop"]
    adult: bool = False


@router.post("/fast")
def fast(b: Fast, ctx: main.Ctx):
    v = read(ctx, "fast", "current")
    if b.action == "start":
        if not b.adult or (ctx[2].get("body") or {}).get("age", 18) < 18:
            raise HTTPException(422, "The fasting timer is available for adults.")
        if v and v["end"] is None:
            return v
        v = {"start": int(time.time()), "end": None}
    elif v and v["end"] is None:
        v["end"] = int(time.time())
        write(ctx, "fast-history", v["start"], date.today(), v)
    return write(ctx, "fast", "current", date.today(), v) if v else {}


@router.get("/fast")
def fast_state(ctx: main.Ctx):
    return read(ctx, "fast", "current", {})


class Routine(Input):
    id: UUID
    name: str = Field(min_length=1, max_length=60)
    minutes: float = Field(gt=0, le=1440)
    kcal: float = Field(ge=0, le=5000)


@router.put("/routines")
def routine(b: Routine, ctx: main.Ctx):
    return write(ctx, "routine", b.id, "", b.model_dump(mode="json"))


@router.get("/routines")
def routines(ctx: main.Ctx):
    return records(ctx, "routine")


class Session(Input):
    id: UUID
    day: main.Date


@router.post("/routines/{key}/log")
def log_routine(key: UUID, b: Session, ctx: main.Ctx):
    r = read(ctx, "routine", key)
    if not r:
        raise HTTPException(404, "Routine not found.")
    return logbook.add_exercise(logbook.Exercise(**{**r, "id": b.id, "date": b.day}), ctx)


@router.get("/diary.csv")
def csv_export(start: main.Date, end: main.Date, ctx: main.Ctx):
    if end < start or (end - start).days > 366:
        raise HTTPException(422, "Choose up to one year.")
    stream = io.StringIO()
    w = csv.writer(stream)
    w.writerow(
        [
            "date",
            "meal",
            "food",
            "grams",
            "kcal",
            "protein_g",
            "carbs_g",
            "fat_g",
            "fiber_g",
            "sugars_g",
            "sodium_mg",
            "source",
            "logged_at_ns",
            "eaten_time",
        ]
    )
    for raw in ctx[0].rows(
        "select data from diary_entries where user_id=? and date between ? and ? order by date,id",
        (ctx[1], str(start), str(end)),
    ):
        r = json.loads(raw["data"])

        def cell(v):
            return (
                "'" + v
                if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@"))
                else v
            )

        w.writerow(
            [
                cell(x)
                for x in [
                    r["date"],
                    r["meal"],
                    r["name"],
                    r["grams"],
                    *[r["nutrients"].get(k) for k in main.KEYS],
                    r.get("data_source"),
                    r.get("logged_at"),
                    r.get("eaten_time"),
                ]
            ]
        )
    return PlainTextResponse(
        stream.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="fitbuds-diary.csv"'},
    )
