"""Daily, user-authorized measurements. A diary uses one selected provider per day."""

import base64
import hashlib
import json
import os
import secrets
from datetime import date, timedelta
from typing import Literal
from urllib.parse import urlencode, urlsplit

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse
from pydantic import Field

from . import db
from .addon_access import issue, consume
from .main import Ctx, Date, throttle
from .targets import Input

router = APIRouter(prefix="/v1/health-links")
Native = Literal["apple", "android"]
Source = Literal["apple", "android", "fitbit", "manual"]
SCOPE = "https://www.googleapis.com/auth/googlehealth.activity_and_fitness.readonly"
FOOD_SCOPE = "https://www.googleapis.com/auth/googlehealth.nutrition.writeonly"
TOKEN = "https://oauth2.googleapis.com/token"
PERMISSIONS = "https://accounts.google.com/o/oauth2/v2/auth"


class Reading(Input):
    day: Date
    steps: int | None = Field(None, ge=0, le=1000000)
    active_kcal: float | None = Field(None, ge=0, le=100000)


def settings():
    cfg = {
        k: os.getenv("FITBIT_" + k, "")
        for k in ["CLIENT_ID", "CLIENT_SECRET", "REDIRECT_URI", "TOKEN_KEY"]
    }
    u = urlsplit(cfg["REDIRECT_URI"])
    if not all(cfg.values()) or not (
        u.scheme == "https"
        or (db.LOCAL and u.scheme == "http" and u.hostname in ("localhost", "127.0.0.1"))
    ):
        return None
    try:
        cfg["cipher"] = Fernet(cfg["TOKEN_KEY"].encode())
    except (ValueError, TypeError):
        return None
    return cfg


def selected(conn, uid):
    r = conn.one(
        "select data from addon_records where user_id=? and kind='settings' and id='activity'",
        (uid,),
    )
    return json.loads(r["data"]) if r else "manual"


def select(conn, uid, source):
    conn.sql(
        "insert into addon_records values (?,'settings','activity','',?) on conflict(user_id,kind,id) do update set data=excluded.data",
        (uid, db.dump(source)),
    )


def store_day(conn, uid, provider, b):
    conn.sql(
        "insert into health_daily values (?,?,?,?,?) on conflict(user_id,provider,day) do update set steps=excluded.steps,active_kcal=excluded.active_kcal",
        (uid, provider, str(b.day), b.steps, b.active_kcal),
    )


def daily(conn, uid, day):
    source = selected(conn, uid)
    row = conn.one(
        "select steps,active_kcal from health_daily where user_id=? and provider=? and day=?",
        (uid, source, str(day)),
    )
    return {
        "provider": source,
        "steps": row["steps"] if row else None,
        "active_kcal": row["active_kcal"] if row else None,
    }


@router.get("")
def overview(ctx: Ctx, day: date):
    conn, uid, _ = ctx
    return {
        **daily(conn, uid, day),
        "fitbit_configured": bool(settings()),
        "food_permission": bool(
            conn.one(
                "select 1 from health_secrets where user_id=? and provider='fitbit-food'",
                (uid,),
            )
        ),
        "fitbit_connected": bool(
            conn.one(
                "select 1 from health_secrets where user_id=? and provider='fitbit'", (uid,)
            )
        ),
        "sources": conn.rows(
            "select provider,steps,active_kcal from health_daily where user_id=? and day=? order by provider",
            (uid, str(day)),
        ),
    }


@router.put("/primary/{source}")
def choose(source: Source, ctx: Ctx):
    select(ctx[0], ctx[1], source)
    return {"provider": source}


@router.put("/device/{source}")
def device(source: Native, b: Reading, ctx: Ctx):
    store_day(ctx[0], ctx[1], source, b)
    select(ctx[0], ctx[1], source)
    return daily(ctx[0], ctx[1], b.day)


@router.post("/fitbit/connect")
def start(ctx: Ctx, food: bool = False):
    cfg = settings()
    if not cfg:
        raise HTTPException(503, "Fitbit needs a configured Google Health OAuth client.")
    verifier = secrets.token_urlsafe(48)
    encrypted = (
        cfg["cipher"]
        .encrypt(json.dumps({"verifier": verifier, "food": food}).encode())
        .decode()
    )
    state = issue(ctx[0], ctx[1], "google-state", 600, encrypted)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .decode()
        .rstrip("=")
    )
    return {
        "url": PERMISSIONS
        + "?"
        + urlencode(
            dict(
                response_type="code",
                client_id=cfg["CLIENT_ID"],
                redirect_uri=cfg["REDIRECT_URI"],
                scope=" ".join([SCOPE, FOOD_SCOPE]) if food else SCOPE,
                access_type="offline",
                prompt="consent",
                state=state,
                code_challenge=challenge,
                code_challenge_method="S256",
            )
        )
    }


@router.get("/fitbit/callback", response_class=HTMLResponse)
def callback(
    state: str = Query(min_length=25, max_length=160),
    code: str = Query("", max_length=2500),
    error: str = "",
):
    cfg = settings()
    if not cfg:
        raise HTTPException(503, "Google Health is not configured.")
    with db.transaction() as conn:
        record = consume(conn, state, "google-state")
    if not record:
        raise HTTPException(400, "Connection link expired. Start again from FitBuds.")
    if error or not code:
        return "Permission was not granted. You can close this tab."
    try:
        request = json.loads(cfg["cipher"].decrypt(record["data"].encode()).decode())
        verifier = request["verifier"]
        r = httpx.post(
            TOKEN,
            data=dict(
                client_id=cfg["CLIENT_ID"],
                client_secret=cfg["CLIENT_SECRET"],
                code=code,
                redirect_uri=cfg["REDIRECT_URI"],
                code_verifier=verifier,
                grant_type="authorization_code",
            ),
            timeout=10,
        )
        r.raise_for_status()
        reply = r.json()
        if SCOPE not in reply.get("scope", "").split() or not reply.get("refresh_token"):
            raise ValueError("Missing consent")
        secret = cfg["cipher"].encrypt(reply["refresh_token"].encode()).decode()
    except (httpx.HTTPError, ValueError, KeyError, InvalidToken):
        raise HTTPException(
            400, "Google could not complete the connection. Please reconnect."
        ) from None
    with db.transaction(record["user_id"]) as conn:
        conn.sql(
            "insert into health_secrets values (?,'fitbit',?) on conflict(user_id,provider) do update set secret=excluded.secret",
            (record["user_id"], secret),
        )
        conn.sql(
            "delete from health_secrets where user_id=? and provider='fitbit-food'",
            (record["user_id"],),
        )
        if request["food"] and FOOD_SCOPE in reply.get("scope", "").split():
            conn.sql(
                "insert into health_secrets values (?,'fitbit-food',?)",
                (record["user_id"], "granted"),
            )
        select(conn, record["user_id"], "fitbit")
    return '<p>Fitbit connected. Return to FitBuds and tap Sync Fitbit.</p><a href="/addons/#tab=activity">Return to activity</a>'


def rollup(token, day, datatype, key, metric):
    def civil(d):
        return {"date": {"year": d.year, "month": d.month, "day": d.day}, "time": {}}

    r = httpx.post(
        f"https://health.googleapis.com/v4/users/me/dataTypes/{datatype}/dataPoints:dailyRollUp",
        headers={"Authorization": "Bearer " + token},
        json={
            "range": {"start": civil(day), "end": civil(day + timedelta(days=1))},
            "windowSizeDays": 1,
        },
        timeout=10,
    )
    r.raise_for_status()
    for point in r.json().get("rollupDataPoints", []):
        v = point.get(key, {}).get(metric)
        if v is not None:
            return v
    return None


@router.post("/fitbit/sync")
def sync(day: Date, uid=Depends(db.identity)):
    throttle((uid, "fitbit-sync"), 12)
    cfg = settings()
    if not cfg:
        raise HTTPException(503, "Google Health is not configured.")
    with db.transaction(uid) as conn:
        row = conn.one(
            "select secret from health_secrets where user_id=? and provider='fitbit'", (uid,)
        )
    if not row:
        raise HTTPException(409, "Connect Fitbit first.")
    try:
        refresh = cfg["cipher"].decrypt(row["secret"].encode()).decode()
        r = httpx.post(
            TOKEN,
            data=dict(
                grant_type="refresh_token",
                refresh_token=refresh,
                client_id=cfg["CLIENT_ID"],
                client_secret=cfg["CLIENT_SECRET"],
            ),
            timeout=10,
        )
        r.raise_for_status()
        token = r.json()["access_token"]
        b = Reading(
            day=day,
            steps=rollup(token, day, "steps", "steps", "countSum"),
            active_kcal=rollup(
                token, day, "active-energy-burned", "activeEnergyBurned", "kcalSum"
            ),
        )
    except (httpx.HTTPError, ValueError, KeyError, InvalidToken):
        raise HTTPException(502, "Fitbit sync failed. Check Google consent or retry.") from None
    with db.transaction(uid) as conn:
        lock = "" if db.LOCAL else " for update"
        current = conn.one(
            "select secret from health_secrets where user_id=? and provider='fitbit'" + lock,
            (uid,),
        )
        if not current or current["secret"] != row["secret"]:
            raise HTTPException(409, "The Fitbit connection changed. Sync again.")
        store_day(conn, uid, "fitbit", b)
    return b


@router.delete("/{source}")
def disconnect(source: Literal["apple", "android", "fitbit"], ctx: Ctx):
    conn, uid, _ = ctx
    conn.sql("delete from health_daily where user_id=? and provider=?", (uid, source))
    conn.sql("delete from health_secrets where user_id=? and provider=?", (uid, source))
    if source == "fitbit":
        conn.sql("delete from app_tokens where user_id=? and purpose='google-state'", (uid,))
        conn.sql(
            "delete from health_secrets where user_id=? and provider='fitbit-food'", (uid,)
        )
    if selected(conn, uid) == source:
        select(conn, uid, "manual")
    return {"disconnected": source}
