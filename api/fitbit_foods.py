"""Explicit, per-entry food writes with separate Google nutrition consent."""

import json
import time
from datetime import datetime, timedelta, timezone
from uuid import UUID
import httpx
from cryptography.fernet import InvalidToken
from fastapi import Depends, HTTPException
from . import db, main
from .health_links import router, settings, TOKEN
from .addon_access import tier
from .targets import Input

KIND = "fitbit-food-export"
CREATE = "https://health.googleapis.com/v4/users/me/dataTypes/nutrition-log/dataPoints"


class FoodTime(Input):
    eaten_at: datetime


def as_log(entry, eaten_at):
    offset = eaten_at.utcoffset()
    if offset is None or eaten_at.date().isoformat() != entry["date"]:
        raise HTTPException(422, "Choose a local meal time on this diary date.")
    start = eaten_at.astimezone(timezone.utc)
    stamp = start.isoformat().replace("+00:00", "Z")
    end = (start + timedelta(seconds=1)).isoformat().replace("+00:00", "Z")
    delta = str(int(offset.total_seconds())) + "s"
    # Represent the recorded minute as a one-second event interval.
    interval = dict(startTime=stamp, endTime=end, startUtcOffset=delta, endUtcOffset=delta)
    n = entry["nutrients"]
    meal = entry["meal"].upper() if entry["meal"] != "snacks" else "ANYTIME"
    result = dict(interval=interval, foodDisplayName=entry["name"], mealType=meal)
    for field, source, unit in (
        ("energy", "kcal", "kcal"),
        ("totalCarbohydrate", "carbs", "grams"),
        ("totalFat", "fat", "grams"),
    ):
        if n.get(source) is not None:
            result[field] = {unit: n[source]}
    if n.get("protein") is not None:
        result["nutrients"] = [{"nutrient": "PROTEIN", "quantity": {"grams": n["protein"]}}]
    return {"nutritionLog": result}


@router.get("/fitbit/foods")
def state(day: main.Date, ctx: main.Ctx):
    return {
        r["id"]: json.loads(r["data"])["status"]
        for r in ctx[0].rows(
            "select id,data from addon_records where user_id=? and kind=? and day=?",
            (ctx[1], KIND, str(day)),
        )
    }


@router.post("/fitbit/foods/{key}")
def send_food(key: UUID, b: FoodTime, uid=Depends(db.identity)):
    cfg = settings()
    if not cfg:
        raise HTTPException(503, "Configure Google Health first.")
    main.throttle((uid, "fitbit-food-export"), 30)
    k = str(key)
    with db.transaction(uid) as conn:
        if tier(conn, uid) not in ("premium", "plus", "preview"):
            raise HTTPException(403, "Named food export requires FitBuds Premium.")
        allowed = conn.one(
            "select 1 from health_secrets where user_id=? and provider='fitbit-food'", (uid,)
        )
        record = conn.one(
            "select secret from health_secrets where user_id=? and provider='fitbit'", (uid,)
        )
        if not record or not allowed:
            raise HTTPException(403, "Grant nutrition-write access in Connections first.")
        raw = conn.one("select data from diary_entries where user_id=? and id=?", (uid, k))
        if not raw:
            raise HTTPException(404, "Diary entry not found.")
        entry = json.loads(raw["data"])
        payload = as_log(entry, b.eaten_at)
        old = conn.one(
            "select data from addon_records where user_id=? and kind=? and id=?", (uid, KIND, k)
        )
        if old:
            return json.loads(old["data"])
    try:
        refresh = cfg["cipher"].decrypt(record["secret"].encode()).decode()
        auth = httpx.post(
            TOKEN,
            data=dict(
                grant_type="refresh_token",
                refresh_token=refresh,
                client_id=cfg["CLIENT_ID"],
                client_secret=cfg["CLIENT_SECRET"],
            ),
            timeout=10,
        )
        auth.raise_for_status()
        access = auth.json()["access_token"]
    except (httpx.HTTPError, ValueError, KeyError, InvalidToken):
        raise HTTPException(
            502, "Could not renew the Fitbit connection. Reconnect and try again."
        ) from None
    with db.transaction(uid) as conn:
        # Reserve before the external write. An interrupted reply can never trigger an automatic repeat.
        current = conn.one(
            "select secret from health_secrets where user_id=? and provider='fitbit'", (uid,)
        )
        if not current or current["secret"] != record["secret"]:
            raise HTTPException(409, "The connection changed. Reconnect and try again.")
        pending = {"status": "pending", "at": int(time.time())}
        won = conn.one(
            "insert into addon_records values (?,?,?,?,?) on conflict do nothing returning id",
            (uid, KIND, k, entry["date"], db.dump(pending)),
        )
        if not won:
            r = conn.one(
                "select data from addon_records where user_id=? and kind=? and id=?",
                (uid, KIND, k),
            )
            return json.loads(r["data"]) if r else pending
    status = "check Fitbit before retrying"
    try:
        posted = httpx.post(
            CREATE, headers={"Authorization": "Bearer " + access}, json=payload, timeout=14
        )
        if 400 <= posted.status_code < 500 and posted.status_code != 408:
            status = "rejected"
        else:
            posted.raise_for_status()
            operation = posted.json()
            if operation.get("error"):
                status = "rejected"
            elif operation.get("done") and operation.get("response", {}).get("name"):
                status = "sent"
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        pass
    receipt = {"status": status, "at": int(time.time())}
    with db.transaction(uid) as conn:
        conn.sql(
            "update addon_records set data=? where user_id=? and kind=? and id=?",
            (db.dump(receipt), uid, KIND, k),
        )
    return receipt


@router.delete("/fitbit/foods/{key}/attempt")
def reset_attempt(key: UUID, ctx: main.Ctx):
    row = ctx[0].one(
        "select data from addon_records where user_id=? and kind=? and id=?",
        (ctx[1], KIND, str(key)),
    )
    if row:
        v = json.loads(row["data"])
        if v["status"] == "sent" or (v["status"] == "pending" and time.time() - v["at"] < 600):
            raise HTTPException(409, "This entry was sent or a send is still in progress.")
        ctx[0].sql(
            "delete from addon_records where user_id=? and kind=? and id=?",
            (ctx[1], KIND, str(key)),
        )
    return {"cleared": True}
