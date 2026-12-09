"""Sharing, entry times, personal check-ins and optional grocery handoff."""

import json
import os
import secrets
import time
from datetime import time as Clock
from uuid import UUID
from urllib.parse import urlsplit
import httpx
from fastapi import Depends, HTTPException
from pydantic import Field
from . import db, main
from .diary_addons import router, records, write, week, digest
from .targets import Input


class TimeEntry(Input):
    time: Clock


@router.put("/entries/{key}/time")
def eaten_time(key: UUID, b: TimeEntry, ctx: main.Ctx):
    row = ctx[0].one(
        "select data from diary_entries where user_id=? and id=?", (ctx[1], str(key))
    )
    if not row:
        raise HTTPException(404, "Entry not found.")
    v = json.loads(row["data"])
    v["eaten_time"] = b.time.strftime("%H:%M")
    ctx[0].sql(
        "update diary_entries set data=? where user_id=? and id=?",
        (db.dump(v), ctx[1], str(key)),
    )
    return {"eaten_time": v["eaten_time"]}


@router.post("/share/{day}")
def create_share(day: main.Date, ctx: main.Ctx):
    key = secrets.token_urlsafe(32)
    # The public view is a deliberate snapshot. Publish only meal, food and grams.
    rows = [{k: e[k] for k in ("meal", "name", "grams")} for e in main.entries(ctx, day)]
    if not rows:
        raise HTTPException(422, "There are no foods to share on this day.")
    uid = ctx[1]
    d = str(day)
    now = int(time.time())
    ctx[0].sql("delete from app_tokens where user_id=? and purpose=?", (uid, "share-" + d))
    ctx[0].sql(
        "insert into app_tokens values (?,?,?,?,?)",
        (
            db.token_hash(key),
            uid,
            "share-" + d,
            now + 86400,
            db.dump({"day": d, "entries": rows}),
        ),
    )
    return {"path": "/addons/shared.html#" + key, "expires": now + 86400}


@router.delete("/share/{day}")
def revoke_share(day: main.Date, ctx: main.Ctx):
    ctx[0].sql(
        "delete from app_tokens where user_id=? and purpose=?", (ctx[1], "share-" + str(day))
    )
    return {"ok": True}


class Shared(Input):
    token: str = Field(min_length=24, max_length=128)


@router.post("/shared")
def public_share(b: Shared):
    with db.transaction() as connection:
        v = connection.one(
            "select data from app_tokens where hash=? and purpose like 'share-%' and expires>?",
            (db.token_hash(b.token), int(time.time())),
        )
    if not v:
        raise HTTPException(404, "This shared day expired or was revoked.")
    return json.loads(v["data"])


class CheckIn(Input):
    id: UUID
    day: main.Date
    topic: str = Field(min_length=1, max_length=40)
    note: str = Field(min_length=1, max_length=400)


@router.put("/checkins")
def add_checkin(b: CheckIn, ctx: main.Ctx):
    return write(ctx, "checkin", b.id, b.day, b.model_dump(mode="json"))


@router.get("/checkins/{day}")
def checkins(day: main.Date, ctx: main.Ctx):
    return records(ctx, "checkin", day, day)


@router.delete("/checkins/{key}")
def remove_checkin(key: UUID, ctx: main.Ctx):
    ctx[0].sql(
        "delete from addon_records where user_id=? and kind='checkin' and id=?",
        (ctx[1], str(key)),
    )
    return {"ok": True}


@router.get("/coach/{day}")
def coach(day: main.Date, ctx: main.Ctx):
    d = digest(day, ctx)
    names = ", ".join(r["name"] for r in d["top_energy"][:3])
    if ctx[2]["hide_numbers"]:
        return {
            "lines": [
                "You have logged "
                + str(d["count"])
                + " foods today. Open Meal plan to choose a meal."
            ]
        }
    lines = [f"{d['count']} food entries on this date."]
    for n in ("protein", "carbs", "fat"):
        goal = d["day_goals"].get(n)
        have = d["totals"].get(n)
        if goal and have is not None:
            lines.append(f"{n.capitalize()}: {have:g} g logged against your {goal:g} g goal.")
    if names:
        lines.append("Largest logged energy contributions: " + names + ".")
    return {"lines": lines}


@router.post("/shop")
def shop(start: main.Date, uid=Depends(db.identity)):
    key = os.getenv("INSTACART_API_KEY")
    if not key:
        raise HTTPException(
            503, "Grocery ordering needs a configured Instacart partner account."
        )
    main.throttle((uid, "shopping-link"), 5)
    with db.transaction(uid) as conn:
        data = week(start, (conn, uid, {}))
    lines = [
        {"name": v["name"], "quantity": v["grams"], "unit": "grams"}
        for v in data["groceries"]
        if not v["checked"] and v["grams"] > 0
    ]
    if not lines:
        raise HTTPException(422, "There are no unchecked groceries.")
    try:
        resp = httpx.post(
            "https://connect.instacart.com/idp/v1/products/products_link",
            headers={"Authorization": "Bearer " + key},
            json={
                "title": "FitBuds grocery list",
                "link_type": "shopping_list",
                "line_items": lines,
            },
            timeout=10,
        )
        resp.raise_for_status()
        url = resp.json()["products_link_url"]
        if urlsplit(url).scheme != "https":
            raise ValueError()
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        raise HTTPException(502, "The grocery service could not create the list.") from None
    return {"url": url}
