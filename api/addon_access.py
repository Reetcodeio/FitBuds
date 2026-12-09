"""Short-lived account handoff and server-owned feature entitlements."""

import secrets
import time

from fastapi import APIRouter, HTTPException
from pydantic import Field

from . import db
from .main import Ctx
from .targets import Input

router = APIRouter(prefix="/v1/addons")


def issue(conn, uid, purpose, lifetime, data=""):
    token = ("fb7." if purpose == "session" else "") + secrets.token_urlsafe(32)
    now = int(time.time())
    conn.sql("delete from app_tokens where user_id=? and expires<=?", (uid, now))
    conn.sql(
        "insert into app_tokens values (?,?,?,?,?)",
        (db.token_hash(token), uid, purpose, now + lifetime, data),
    )
    return token


def consume(conn, token, purpose):
    return conn.one(
        "delete from app_tokens where hash=? and purpose=? and expires>? returning user_id,data",
        (db.token_hash(token), purpose, int(time.time())),
    )


@router.post("/open")
def handoff(ctx: Ctx):
    return {"code": issue(ctx[0], ctx[1], "join", 75)}


class Join(Input):
    code: str = Field(min_length=25, max_length=128)


@router.post("/join")
def join(b: Join):
    # Only the server role may consume an opaque, single-use browser handoff.
    with db.transaction() as conn:
        rec = consume(conn, b.code, "join")
        if not rec:
            raise HTTPException(401, "This link expired. Open Add-ons from the diary again.")
        return {
            "access_token": issue(conn, rec["user_id"], "session", 4 * 3600),
            "user_id": rec["user_id"],
        }


def tier(conn, uid):
    rec = conn.one("select tier,expires from app_access where user_id=?", (uid,))
    if rec and (rec["expires"] is None or rec["expires"] > time.time()):
        return rec["tier"]
    return "preview" if db.LOCAL else "free"


def check_scan(ctx):
    if tier(ctx[0], ctx[1]) not in ("premium", "plus", "preview"):
        raise HTTPException(
            403, "Premium meal scan requires an active FitBuds Premium entitlement."
        )
