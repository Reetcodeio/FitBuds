import hashlib
import json
import os
import secrets
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import httpx
from fastapi import Header, HTTPException

from .food import CAT, ING, KEYS, LABELS, ROOT, per100

MODE = os.getenv("APP_ENV", "development")
if MODE not in ("development", "test", "production"):
    raise RuntimeError("Invalid APP_ENV")
LOCAL = MODE != "production" and not os.getenv("DATABASE_URL")
SUPA = os.getenv("SUPABASE_URL", "").rstrip("/")
SERVICE = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
PUBLIC = os.getenv("SUPABASE_PUBLISHABLE_KEY", "")
if not LOCAL and not (
    SUPA.startswith("https://") and SERVICE and PUBLIC and os.getenv("DATABASE_URL")
):
    raise RuntimeError("Hosted mode requires PostgreSQL and Supabase server settings.")
DB_PATH = os.getenv("TRACKER_DB", "var/tracker.sqlite3")


def dump(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


class DB:
    def __init__(self, conn):
        self.conn = conn

    def sql(self, query, args=()):
        return self.conn.execute(query if LOCAL else query.replace("?", "%s"), tuple(args))

    def one(self, query, args=()):
        return self.sql(query, args).fetchone()

    def rows(self, query, args=()):
        return [dict(x) for x in self.sql(query, args).fetchall()]


@contextmanager
def transaction(user=None):
    if LOCAL:
        Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(DB_PATH, timeout=12, check_same_thread=False)
        c.row_factory = sqlite3.Row
        c.execute("pragma foreign_keys=on")
        c.execute("begin immediate")
    else:
        import psycopg
        from psycopg.rows import dict_row

        # Supabase's transaction pooler can hand the next transaction a different
        # server session. Psycopg's named prepared statements are session-bound and
        # otherwise fail intermittently with DuplicatePreparedStatement.
        c = psycopg.connect(
            os.environ["DATABASE_URL"], row_factory=dict_row, prepare_threshold=None
        )
        c.execute("set local search_path=tracker,public,extensions")
        if user:
            c.execute("set local role tracker_api")
            c.execute("select set_config('tracker.uid',%s,true)", (user,))
    try:
        yield DB(c)
        c.commit()
    except BaseException:
        c.rollback()
        raise
    finally:
        c.close()


def seed(db):
    def add(f, v):
        cols = [
            "id",
            "kind",
            "group_name",
            "name",
            "source",
            "source_id",
            "version",
            "updated_at",
            *KEYS,
            "default_portion_g",
            "data",
        ]
        vals = [
            f["id"],
            f["kind"],
            f.get("group", "Ingredients"),
            f["name"],
            f["source"],
            f["source_id"],
            f["version"],
            f["updated_at"],
            *(v[k] for k in KEYS),
            f.get("portion"),
            dump(f),
        ]
        db.sql(
            f"insert into foods ({','.join(cols)}) values ({','.join('?' for _ in cols)}) on conflict(id) do nothing",
            vals,
        )

    sample = json.loads((ROOT / "data/off-sample.json").read_text())
    db.sql(
        "insert into off_cache values (?,?,?) on conflict do nothing",
        (sample["product"]["barcode"], sample["fetched_at"], dump(sample["product"])),
    )
    for key, v in ING.items():
        add(dict(v, id="fdc-" + key, kind="ingredient"), v["per100"])
    for key, f in CAT.items():
        add(f, per100(f))
        for lang, name in [
            ("en", f["name"]),
            ("hi", f["hindi"]),
            *(("alias", n) for n in f["aliases"]),
        ]:
            db.sql(
                "insert into food_names values (?,?,?) on conflict do nothing",
                (key, lang, name),
            )
        units = {f["unit"]: f["portion"], "gram": 1}
        if f["kind"] == "dish":
            units["ladle"] = 75
        for unit, g in units.items():
            db.sql(
                "insert into food_portions values (?,?,?) on conflict do nothing",
                (key, unit, g),
            )
        for ingredient, g in f["ingredients"].items():
            db.sql(
                "insert into dish_ingredients values (?,?,?,?) on conflict do nothing",
                (key, "fdc-" + ingredient, g, "home"),
            )
    db.sql(
        "insert into model_versions values ('fixture-v1','fixture','development','{}','2026-11-29') on conflict do nothing"
    )
    for i, key in enumerate(LABELS):
        db.sql(
            "insert into model_classes values (?,?,?,?,?) on conflict do nothing",
            (
                "fixture-v1",
                i,
                key,
                key if key in CAT else None,
                CAT.get(key, {}).get("portion"),
            ),
        )


def initialize():
    if not LOCAL:
        return
    with transaction() as db:
        db.conn.executescript(
            (ROOT / "api/schema.sql").read_text().replace("VECTOR_TYPE", "text")
        )
        db.sql(
            "create table if not exists dev_tokens (hash text primary key,user_id text unique not null)"
        )
        seed(db)


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def new_session():
    if not LOCAL:
        raise HTTPException(404)
    uid, token = str(uuid4()), secrets.token_urlsafe(32)
    with transaction() as db:
        db.sql("insert into dev_tokens values (?,?)", (token_hash(token), uid))
    return {"user_id": uid, "access_token": token}


def identity(authorization: str = Header(default="")):
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token or len(token) > 10000:
        raise HTTPException(401, "Sign in to continue.")
    if token.startswith("fb7."):
        import time
        with transaction() as db:
            active = db.one("select user_id from app_tokens where hash=? and purpose='session' and expires>?", (token_hash(token), int(time.time())))
        if not active:
            raise HTTPException(401, "Reopen add-ons from your signed-in diary.")
        return active["user_id"]
    if LOCAL:
        with transaction() as db:
            r = db.one("select user_id from dev_tokens where hash=?", (token_hash(token),))
        if r:
            return r["user_id"]
    else:
        try:
            r = httpx.get(
                SUPA + "/auth/v1/user",
                headers={"apikey": PUBLIC, "Authorization": "Bearer " + token},
                timeout=5,
            )
        except httpx.RequestError:
            raise HTTPException(503, "Sign-in service unavailable.") from None
        if r.status_code == 200:
            return r.json()["id"]
        if r.status_code >= 500:
            raise HTTPException(503, "Sign-in service unavailable.")
    raise HTTPException(401, "Sign in to continue.")
