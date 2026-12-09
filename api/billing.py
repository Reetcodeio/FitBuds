"""Refresh server entitlements from RevenueCat. Customer data stays on the server."""

import hmac
import os
import time
from datetime import datetime
from urllib.parse import quote, urlsplit
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel
from . import db, main
from .addon_access import tier

router = APIRouter(prefix="/v1/billing")


def checkout(uid):
    template = os.getenv("FITBUDS_WEB_CHECKOUT", "")
    if "{app_user_id}" not in template or urlsplit(template).scheme != "https":
        return None
    return template.replace("{app_user_id}", quote(uid, safe=""))


@router.get("")
def info(ctx: main.Ctx):
    return {
        "tier": tier(ctx[0], ctx[1]),
        "checkout": checkout(ctx[1]),
        "restore": bool(os.getenv("REVENUECAT_SECRET")),
    }


def resolve(entitlements, now):
    for name, label in [("PLUS", "plus"), ("PREMIUM", "premium")]:
        config = os.getenv("FITBUDS_ENTITLEMENT_" + name, label)
        item = entitlements.get(config)
        if not isinstance(item, dict) or "expires_date" not in item:
            continue
        if item["expires_date"] is None:
            return label, None
        ends = [
            datetime.fromisoformat(d.replace("Z", "+00:00")).timestamp()
            for d in (item["expires_date"], item.get("grace_period_expires_date"))
            if d
        ]
        if max(ends) > now:
            return label, int(max(ends))
    return "free", None


def refresh(uid):
    key = os.getenv("REVENUECAT_SECRET")
    if not key:
        raise HTTPException(503, "Subscription service has not been configured.")
    try:
        r = httpx.get(
            "https://api.revenuecat.com/v1/subscribers/" + quote(uid, safe=""),
            headers={"Authorization": "Bearer " + key},
            timeout=8,
        )
        r.raise_for_status()
        label, expires = resolve(r.json()["subscriber"]["entitlements"], time.time())
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        raise HTTPException(502, "Could not verify your subscription. Please retry.") from None
    with db.transaction() as conn:
        if conn.one("select user_id from profiles where user_id=?", (uid,)):
            conn.sql(
                "insert into app_access values (?,?,?) on conflict(user_id) do update set tier=excluded.tier,expires=excluded.expires",
                (uid, label, expires),
            )
    return {"tier": label}


@router.post("/refresh")
def restore(uid=Depends(db.identity)):
    main.throttle((uid, "restore-paid"), 5)
    return refresh(uid)


class Event(BaseModel):
    event: dict


@router.post("/webhook")
def webhook(b: Event, authorization: str = Header("")):
    value = os.getenv("REVENUECAT_WEBHOOK_AUTH", "")
    if not value or not hmac.compare_digest(authorization, value):
        raise HTTPException(401)
    event = b.event
    ids = [
        event.get("app_user_id"),
        event.get("original_app_user_id"),
        *(event.get("transferred_from") or []),
        *(event.get("transferred_to") or []),
    ]
    for raw in set(str(i) for i in ids if i):
        try:
            uid = str(UUID(raw))
        except ValueError:
            continue
        with db.transaction() as conn:
            known = conn.one("select user_id from profiles where user_id=?", (uid,))
        if known:
            refresh(uid)
    return {"ok": True}
