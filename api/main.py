import hashlib
import json
import os
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager, contextmanager
from datetime import date as Day
from datetime import timedelta
from threading import Lock
from typing import Annotated, Literal
from uuid import UUID, uuid5

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool
from pydantic import Field

from . import cook_guard
from . import db as store
from . import video_ai
from .db import dump, identity, transaction
from .food import KEYS, flags, matches, nutrients
from .targets import Body, Input, targets


@asynccontextmanager
async def lifespan(app):
    store.initialize()
    stop = cook_guard.start_sweeping()
    try:
        yield
    finally:
        stop()


app = FastAPI(title="AI Calorie Tracker API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv(
        "WEB_ORIGINS",
        "http://localhost:8081,http://127.0.0.1:8081,http://localhost:8082",
    ).split(","),
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)
# Dates outside this window are typos, and arithmetic near date.min/max overflows.
FIRST_DAY, LAST_DAY = Day(1900, 1, 1), Day(2200, 12, 31)
Date = Annotated[Day, Field(ge=FIRST_DAY, le=LAST_DAY)]
LIMIT = 5 * 1024 * 1024 + 32768
COOK_LIMIT = int(os.getenv("COOK_VIDEO_LIMIT_MB", "200")) * 1024 * 1024 + 65536
buckets = {}
mutex = Lock()


def throttle(key, count):
    now = time.monotonic()
    with mutex:
        if len(buckets) > 4096:
            for k in list(buckets):
                if not buckets[k] or buckets[k][-1] < now - 60:
                    del buckets[k]
            if len(buckets) > 4096 and key not in buckets:
                raise HTTPException(429, "Try again in a minute.")
        queue = buckets.setdefault(key, deque())
        while queue and queue[0] < now - 60:
            queue.popleft()
        if len(queue) >= count:
            raise HTTPException(429, "Try again in a minute.")
        queue.append(now)


def note(req, status, began):
    """Diagnostics: one line per API request in the Render log. No query, body or account."""
    if req.url.path.startswith("/v1"):
        print(f"[req] {req.method} {req.url.path} {status} {time.monotonic() - began:.2f}s "
              f"commit={os.getenv('RENDER_GIT_COMMIT', '')[:7]}", flush=True)


@app.middleware("http")
async def protect(req: Request, next_call):
    too_large, began = False, time.monotonic()
    if req.method in ("POST", "PUT", "PATCH"):
        video = req.url.path == "/v1/cook/analyze"
        if video:
            # Check everything that can be known before accepting a video-sized body.
            try:
                uid = await run_in_threadpool(identity, req.headers.get("authorization", ""))
                try:
                    key = UUID(req.query_params.get("id", ""))
                except ValueError:
                    raise HTTPException(400, "Update the app to analyze cooking videos.") from None
                done = await run_in_threadpool(cook_guard.before_upload, uid, key)
            except HTTPException as e:
                note(req, e.status_code, began)
                return JSONResponse({"detail": e.detail}, e.status_code)
            if done:
                note(req, 200, began)
                return JSONResponse(done, headers={"Cache-Control": "no-store"})
        cap = COOK_LIMIT if video else LIMIT
        try:
            if int(req.headers.get("content-length", "0")) > cap:
                return JSONResponse({"detail": "Upload is too large."}, 413)
        except ValueError:
            return JSONResponse({"detail": "Invalid length."}, 400)
        if video:
            # The form parser writes files to disk as they arrive. Count the bytes on the way
            # past instead of holding the whole video in memory.
            arrive, seen = req._receive, 0

            async def counted():
                nonlocal seen, too_large
                message = await arrive()
                seen += len(message.get("body", b""))
                if seen > cap:
                    # Stops the form parser, so a cut-off video never reaches the AI.
                    too_large = True
                    raise HTTPException(413)
                return message

            req._receive = counted
        else:
            parts = bytearray()
            async for chunk in req.stream():
                if len(parts) + len(chunk) > cap:
                    return JSONResponse({"detail": "Upload is too large."}, 413)
                parts.extend(chunk)
            req._body = bytes(parts)
    try:
        # Only routes that work without signing in are limited by network address. Signed-in
        # routes are limited per account after authentication, so anonymous traffic (or users
        # behind one proxy address) cannot use up another person's allowance.
        if req.url.path in ("/v1/dev/session", "/v1/targets/preview"):
            throttle((req.client.host if req.client else "", req.url.path.split("/")[2]), 90)
    except HTTPException as e:
        return JSONResponse({"detail": e.detail}, e.status_code)
    began, status = time.monotonic(), 500
    try:
        resp = await next_call(req)
        if too_large:
            resp = JSONResponse({"detail": "Upload is too large."}, 413)
        status = resp.status_code
    finally:
        note(req, status, began)
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.exception_handler(RequestValidationError)
async def invalid(request: Request, exc: RequestValidationError):
    # FastAPI's default 422 echoes the rejected input. A NaN or Infinity input then
    # cannot be encoded and the client gets a bare 500. Return location and message only.
    return JSONResponse(
        {
            "detail": [
                {
                    "loc": [str(x) for x in e.get("loc", ())],
                    "msg": str(e.get("msg", "Invalid value.")),
                    "type": str(e.get("type", "")),
                }
                for e in exc.errors()
            ]
        },
        422,
    )


DEFAULT = {
    "body": None,
    "targets": None,
    "diet": "vegetarian",
    "allergies": [],
    "hide_numbers": False,
    "share_photos": False,
    "memory": False,
    "chai_milk": True,
    "chai_sugar": True,
    "onboarded": False,
}


def context(request: Request, uid=Depends(identity)):
    with transaction(uid) as db:
        # Hosted writes run one at a time per account. Reads take no lock: a food search can last
        # seconds, and anything queued behind it, such as saving a food, would time out in the app.
        row = None
        if not store.LOCAL:
            if request.method == "GET":
                row = db.one("select data from profiles where user_id=?", (uid,))
            if row is None:
                db.sql("select pg_advisory_xact_lock(hashtextextended(?,0))", (uid,))
            if db.one("select user_id from deletion_requests where user_id=?", (uid,)) and not (
                request.method == "DELETE" and request.url.path == "/v1/account"
            ):
                raise HTTPException(410, "Account deletion is in progress.")
        if store.LOCAL and not db.one("select user_id from dev_tokens where user_id=?", (uid,)):
            raise HTTPException(401)
        if row is None:
            db.sql(
                "insert into profiles values (?,?) on conflict do nothing",
                (uid, dump(DEFAULT)),
            )
            row = db.one(
                "select data from profiles where user_id=?"
                + ("" if store.LOCAL else " for update"),
                (uid,),
            )
        yield db, uid, {**DEFAULT, **json.loads(row["data"])}


Ctx = Annotated[tuple, Depends(context, scope="function")]
# The same checks and transaction for a route that opens them itself, so that slow work such as
# reading a photo happens with the database free. A local database lets one request in at a time.
opened = contextmanager(context)
Meal = Literal["breakfast", "lunch", "dinner", "snacks"]
Diet = Literal["vegetarian", "eggetarian", "Jain", "non-vegetarian"]


class Profile(Input):
    body: Body | None = None
    diet: Diet | None = None
    allergies: list[Annotated[str, Field(min_length=1, max_length=50)]] | None = Field(
        None, max_length=30
    )
    hide_numbers: bool | None = None
    share_photos: bool | None = None
    memory: bool | None = None
    chai_milk: bool | None = None
    chai_sugar: bool | None = None
    onboarded: bool | None = None


class Portions(Input):
    katori: float = Field(ge=10, le=1000)
    roti: float = Field(ge=5, le=400)


class Portion(Input):
    food_id: str = Field(min_length=1, max_length=80)
    grams: float = Field(gt=0, le=5000)
    oil: Literal["less", "normal", "more"] = "normal"
    source: Literal[
        "search", "scan", "barcode", "weighed", "saved meal", "chai", "cook", "quick", "copy"
    ] = "search"
    milk: bool = True
    sugar: bool = True
    scan_id: UUID | None = None


class Entry(Portion):
    id: UUID
    date: Date
    meal: Meal


class PortionPreview(Portion):
    diary_entry_id: UUID | None = None


def getfood(ctx, key, *, editing_saved_food=False):
    db, uid, _ = ctx
    if key.startswith("sr-"):
        from .reference_library import catalog, food
        record = catalog()[0].get(key)
        if record:
            return food(key, record[0])
    if key.startswith("ext-"):
        from .catalog_store import get
        f = get(key)
        if f:
            db.sql("insert into catalog_cache values (?,?) on conflict(id) do update set data=excluded.data", (key,dump(f)))
            return f
        r = db.one("select data from catalog_cache where id=?", (key,))
    elif key.startswith("label-"):
        r = db.one("select data from labels where user_id=? and barcode=?", (uid, key[6:]))
    elif key.startswith("off-"):
        r = db.one("select data from off_cache where barcode=?", (key[4:],))
    elif key.startswith("cook-"):
        r = db.one("select data from cooks where user_id=? and id=?", (uid, key[5:]))
    else:
        r = db.one("select data from foods where id=? and kind!='ingredient'", (key,))
    if not r:
        raise HTTPException(404, "Food is unavailable.")
    f = json.loads(r["data"])
    if (
        store.MODE == "production"
        and not editing_saved_food
        and f["kind"] == "dish"
        and f["review"] != "dietitian reviewed"
    ):
        raise HTTPException(404, "Recipe awaiting review.")
    return f


def kitchen(ctx):
    db, uid, _ = ctx
    return {
        "katori": 150,
        "roti": 40,
        **{
            r["label"]: r["grams"]
            for r in db.rows("select * from user_portions where user_id=?", (uid,))
        },
    }


def foods(ctx):
    db, uid, _ = ctx
    items = [
        json.loads(r["data"])
        for r in db.rows("select data from foods where kind in ('dish','food')")
    ]
    mine = [
        json.loads(r["data"])
        for r in db.rows("select data from labels where user_id=?", (uid,))
    ]
    return [
        f
        for f in items
        # USDA reference foods need no recipe review; drafted recipes do.
        if f["kind"] == "food"
        or store.MODE != "production"
        or f["review"] == "dietitian reviewed"
    ] + [
        # Quick-add entries live in labels so the diary can reopen them, but they are not
        # foods to search for. Foods removed from My foods stay only for old diary entries.
        f
        for f in mine
        if f["kind"] != "quick" and not f.get("hidden")
    ]


def item(f, ports):
    return {**f, "default_g": ports.get(f["unit"], f["portion"])}


def listed(f, ports, **extra):
    """A food for a list: its default serving and the energy in that serving."""
    v = item(f, ports)
    return {**v, "serving_kcal": nutrients(v, v["default_g"])["kcal"], **extra}


def preview(ctx, b, *, editing_saved_food=False):
    f = getfood(ctx, b.food_id, editing_saved_food=editing_saved_food)
    if b.oil != "normal" and not f["oil"]:
        raise HTTPException(422, "This recipe has no oil adjustment.")
    values = nutrients(f, b.grams, b.oil, b.milk, b.sugar)
    return {
        "food_id": b.food_id,
        "name": f["name"],
        "hindi": f["hindi"],
        "version": f["version"],
        "data_source": f["source"],
        "source_id": f["source_id"],
        "review": f["review"],
        "grams": b.grams,
        "nutrients": values,
        "flags": flags(values),
        "basis": f["basis"] if f.get("basis") else "Your cook"
        if f["kind"] == "cook"
        else "Weighed portion"
        if b.source == "weighed"
        else "Quick add"
        if f["kind"] == "quick"
        else "Your food"
        if f["kind"] == "product" and f.get("source") == "My food"
        else "Product label"
        if f["kind"] == "product"
        else "USDA reference"
        if f["kind"] == "food"
        else "Scan estimate"
        if b.source == "scan"
        else "Home-style recipe",
    }


def entries(ctx, date=None):
    db, uid, _ = ctx
    rows = [
        json.loads(r["data"])
        for r in db.rows(
            "select data from diary_entries where user_id=?"
            + (" and date=?" if date else "")
            + " order by date,id",
            (uid, str(date)) if date else (uid,),
        )
    ]
    # In the order they were logged, like a paper diary. Older entries have no time.
    return sorted(rows, key=lambda e: (e["date"], e.get("logged_at", 0)))


def totals(rows):
    return {
        n: (
            None
            if any(e["nutrients"][n] is None for e in rows)
            else round(sum(e["nutrients"][n] for e in rows), 3)
        )
        for n in KEYS
    }


def save(ctx, b, edit=False):
    db, uid, _ = ctx
    attrs = b.model_dump(mode="json")
    key = (uid, str(b.id))
    digest = hashlib.sha256(dump(attrs).encode()).hexdigest()
    old = db.one("select * from diary_entries where user_id=? and id=?", key)
    if not edit and old:
        if old["request_hash"] != digest:
            raise HTTPException(409, "This save key was used for another entry.")
        return json.loads(old["data"])
    if edit and not old:
        raise HTTPException(404)
    confidence = None
    if b.scan_id:
        scan = db.one("select data from scans where user_id=? and id=?", (uid, str(b.scan_id)))
        if not scan:
            raise HTTPException(404, "Scan not found.")
        confidence = next(
            # Photo suggestions from Apple Vision or label text carry evidence, not a score.
            (v.get("score") for v in json.loads(scan["data"])["matches"] if v["id"] == b.food_id),
            None,
        )
    snap = {
        **attrs,
        **preview(ctx, b, editing_saved_food=edit and old["food_id"] == b.food_id),
        "confidence": confidence,
        "logged_at": json.loads(old["data"]).get("logged_at", 0) if old else time.time_ns(),
    }
    if edit:
        previous = json.loads(old["data"])
        if previous.get("eaten_time"):
            snap["eaten_time"] = previous["eaten_time"]
        db.sql(
            "update diary_entries set date=?,meal=?,food_id=?,request_hash=?,data=? where user_id=? and id=?",
            (str(b.date), b.meal, b.food_id, digest, dump(snap), *key),
        )
    else:
        db.sql(
            "insert into diary_entries values (?,?,?,?,?,?,?)",
            (*key, str(b.date), b.meal, b.food_id, digest, dump(snap)),
        )
    return snap


@app.get("/health")
def health():
    return {
        "ok": True,
        "auth": "local development" if store.LOCAL else "Supabase",
        "mode": store.MODE,
    }


# A plain probe for load balancers and uptime monitors, some of which send HEAD. It is left out
# of /docs because one route with two methods gives both the same OpenAPI operation ID.
@app.api_route("/health-check", methods=["GET", "HEAD"], include_in_schema=False)
def health_check(request: Request):
    response = JSONResponse({"ok": True})
    # HEAD gets the status and headers GET would get, and no body.
    return Response(headers=response.headers) if request.method == "HEAD" else response


@app.post("/v1/dev/session")
def session():
    return store.new_session()


@app.post("/v1/targets/preview")
def calc(body: Body):
    return targets(body)


def shown(ctx, data):
    """The profile as the app sees it: the saved part, kitchen sizes and what this server can do."""
    return {**data, "portions": kitchen(ctx), "cook_video": cook_guard.offered(data), "cook_demo": video_ai.demo()}


@app.get("/v1/profile")
def profile(ctx: Ctx):
    return shown(ctx, ctx[2])


@app.post("/v1/profile/first-visit")
def first_visit(ctx: Ctx):
    # The account row is locked by context() for the duration of this request.
    if ctx[2]["onboarded"]:
        return {"show_guide": False}
    db, uid, old = ctx
    used = old.get("body") or any(
        db.one(f"select 1 from {table} where user_id=? limit 1", (uid,))
        for table in ("diary_entries", "water_logs", "exercise_entries", "weight_logs", "saved_meals")
    )
    update(Profile(onboarded=True), ctx)
    return {"show_guide": not used}


@app.put("/v1/profile")
def update(p: Profile, ctx: Ctx):
    from .recognition import purge_photos

    db, uid, old = ctx
    new = {**old, **p.model_dump(exclude_none=True)}
    if p.body:
        new["targets"] = targets(p.body)
    if p.memory is False:
        db.sql("delete from fingerprints where user_id=?", (uid,))
    if p.share_photos is False:
        purge_photos(ctx)
    if p.allergies is not None:
        new["allergies"] = [s.strip().casefold() for s in p.allergies if s.strip()]
    db.sql("update profiles set data=? where user_id=?", (dump(new), uid))
    return shown(ctx, new)


@app.get("/v1/targets")
def current_targets(ctx: Ctx):
    return ctx[2]["targets"]


@app.put("/v1/portions")
def calibrate(p: Portions, ctx: Ctx):
    db, uid, _ = ctx
    for k, v in p.model_dump().items():
        db.sql(
            "insert into user_portions values (?,?,?) on conflict(user_id,label) do update set grams=excluded.grams",
            (uid, k, v),
        )
    return kitchen(ctx)


@app.get("/v1/foods/search")
def search(
    ctx: Ctx,
    q: str = Query("", max_length=100),
    group: str | None = Query(None, max_length=60),
):
    p = kitchen(ctx)
    db, uid, _ = ctx
    fav = {
        r["food_id"] for r in db.rows("select food_id from favorites where user_id=?", (uid,))
    }
    recent = {
        r["food_id"]: r["last_date"]
        for r in db.rows(
            "select food_id,max(date) as last_date from diary_entries where user_id=? group by food_id",
            (uid,),
        )
    }
    result = [(matches(f, q), f) for f in foods(ctx) if not group or f["group"] == group]
    # Production keeps the large USDA reference library outside the user DB.
    # Include its matches in search so foods such as ginger, salt, and sugar are
    # selectable even when they were not pre-seeded into the hosted database.
    if q.strip() and not group:
        from .reference_library import results as reference_results
        result.extend((matches(f, q), f) for f in reference_results(q, None, set()))
    result.sort(
        key=lambda x: (x[0], x[1]["id"] in fav, recent.get(x[1]["id"], "")),
        reverse=True,
    )
    output = []
    seen = set()
    for s, f in sorted(result, key=lambda x: x[0], reverse=True):
        if s < 0.62 or f["id"] in seen:
            continue
        seen.add(f["id"])
        output.append(listed(f, p, favorite=f["id"] in fav, recent=f["id"] in recent))
    return output


@app.get("/v1/foods/group/{group}")
def by_group(group: str, ctx: Ctx, q: str = Query("", max_length=100)):
    return search(ctx, q, group[:60])


def editing_saved_food(ctx, food_id, entry_id):
    if entry_id is None:
        return False
    db, uid, _ = ctx
    row = db.one(
        "select 1 from diary_entries where user_id=? and id=? and food_id=?",
        (uid, str(entry_id), food_id),
    )
    if row is None:
        raise HTTPException(404)
    return True


@app.get("/v1/foods/item/{key}")
def food_item(key: str, ctx: Ctx, diary_entry_id: UUID | None = None):
    # Any food the diary can hold, including this account's cooks and package labels,
    # so an entry can always be reopened for editing.
    db, uid, _ = ctx
    key = key[:80]
    f = getfood(ctx, key, editing_saved_food=editing_saved_food(ctx, key, diary_entry_id))
    fav = db.one("select food_id from favorites where user_id=? and food_id=?", (uid, f["id"]))
    return listed(f, kitchen(ctx), favorite=bool(fav))


@app.get("/v1/groups")
def groups(ctx: Ctx):
    return sorted({f["group"] for f in foods(ctx)})


@app.put("/v1/favorites/{key}")
def favorite(key: str, ctx: Ctx, on: bool = True):
    getfood(ctx, key)
    db, uid, _ = ctx
    if on:
        db.sql("insert into favorites values (?,?) on conflict do nothing", (uid, key))
    else:
        db.sql("delete from favorites where user_id=? and food_id=?", (uid, key))
    return {"favorite": on}


@app.post("/v1/nutrition/preview")
def nutrition(b: PortionPreview, ctx: Ctx):
    return preview(ctx, b, editing_saved_food=editing_saved_food(ctx, b.food_id, b.diary_entry_id))


@app.post("/v1/diary")
def add(b: Entry, ctx: Ctx):
    return save(ctx, b)


def extras(ctx, date):
    """Exercise and water for one day."""
    db, uid, _ = ctx
    ex = sorted(
        (
            json.loads(r["data"])
            for r in db.rows(
                "select data from exercise_entries where user_id=? and date=?", (uid, str(date))
            )
        ),
        key=lambda e: e["logged_at"],
    )
    w = db.one("select ml from water_logs where user_id=? and date=?", (uid, str(date)))
    from .diary_addons import day_settings
    return {
        "exercise": ex,
        **day_settings(ctx,date,round(sum(e["kcal"] for e in ex),1)),
        "water_ml": w["ml"] if w else 0,
    }


@app.get("/v1/diary")
def diary(ctx: Ctx, date: Day = Query(ge=FIRST_DAY, le=LAST_DAY)):
    rows = entries(ctx, date)
    return {"entries": rows, "totals": totals(rows), **extras(ctx, date)}


@app.get("/v1/diary/{key}")
def reopen(key: UUID, ctx: Ctx):
    db, uid, _ = ctx
    row = db.one("select data from diary_entries where user_id=? and id=?", (uid, str(key)))
    if not row:
        raise HTTPException(404)
    return json.loads(row["data"])


@app.patch("/v1/diary/{key}")
def edit(key: UUID, b: Entry, ctx: Ctx):
    if key != b.id:
        raise HTTPException(422, "Entry ID must match.")
    return save(ctx, b, True)


@app.delete("/v1/diary/{key}")
def remove(key: UUID, ctx: Ctx):
    db, uid, _ = ctx
    if not db.sql(
        "delete from diary_entries where user_id=? and id=?", (uid, str(key))
    ).rowcount:
        raise HTTPException(404)
    return {"deleted": True}


@app.get("/v1/progress")
def progress(ctx: Ctx, date: Day = Query(ge=FIRST_DAY, le=LAST_DAY)):
    days = [date - timedelta(days=i) for i in reversed(range(7))]
    return [{"date": str(d), **diary(ctx, d)} for d in days]


class Weight(Input):
    date: Date
    kg: float = Field(ge=15, le=350)


@app.put("/v1/weights")
def weight(b: Weight, ctx: Ctx):
    db, uid, _ = ctx
    db.sql(
        "insert into weight_logs values (?,?,?) on conflict(user_id,date) do update set weight_kg=excluded.weight_kg",
        (uid, str(b.date), b.kg),
    )
    return b


@app.get("/v1/weights")
def weights(ctx: Ctx):
    return ctx[0].rows(
        "select date,weight_kg from weight_logs where user_id=? order by date desc",
        (ctx[1],),
    )


# Everything Today shows, in one request: what /v1/profile, /v1/diary and /v1/weights return.
# Each request pays for a sign-in check, a database connection and the account lock, and an
# account's requests run one at a time, so the app asks once instead of three times.
@app.get("/v1/today")
def today_screen(ctx: Ctx, date: Day = Query(ge=FIRST_DAY, le=LAST_DAY)):
    return {"profile": profile(ctx), "diary": diary(ctx, date), "weights": weights(ctx)}


class MealSave(Input):
    id: UUID
    name: str = Field(min_length=1, max_length=60)
    entries: list[UUID] = Field(min_length=1, max_length=30)


class MealLog(Input):
    id: UUID
    date: Date
    meal: Meal


@app.post("/v1/saved-meals")
def save_meal(b: MealSave, ctx: Ctx):
    db, uid, _ = ctx
    items = [reopen(k, ctx) for k in b.entries]
    if db.one("select id from saved_meals where user_id=? and id=?", (uid, str(b.id))):
        raise HTTPException(409, "Meal already saved.")
    db.sql("insert into saved_meals values (?,?,?)", (uid, str(b.id), b.name))
    for i, e in enumerate(items):
        db.sql(
            "insert into saved_meal_items values (?,?,?,?)",
            (
                uid,
                str(b.id),
                i,
                dump({k: e[k] for k in Portion.model_fields if k not in ("source", "scan_id")}),
            ),
        )
    return {"id": b.id, "name": b.name}


@app.get("/v1/saved-meals")
def saved(ctx: Ctx):
    return ctx[0].rows(
        "select id,name from saved_meals where user_id=? order by name", (ctx[1],)
    )


@app.post("/v1/saved-meals/{key}/log")
def log_saved(key: UUID, b: MealLog, ctx: Ctx):
    rows = ctx[0].rows(
        "select data from saved_meal_items where user_id=? and id=? order by position",
        (ctx[1], str(key)),
    )
    if not rows:
        raise HTTPException(404)
    return [
        save(
            ctx,
            Entry(
                **json.loads(r["data"]),
                id=uuid5(b.id, f"{key}/{i}"),
                date=b.date,
                meal=b.meal,
                source="saved meal",
            ),
        )
        for i, r in enumerate(rows)
    ]


class MealRename(Input):
    name: str = Field(min_length=1, max_length=60)


@app.patch("/v1/saved-meals/{key}")
def rename_meal(key: UUID, b: MealRename, ctx: Ctx):
    if (
        not ctx[0]
        .sql(
            "update saved_meals set name=? where user_id=? and id=?", (b.name, ctx[1], str(key))
        )
        .rowcount
    ):
        raise HTTPException(404)
    return {"id": key, "name": b.name}


@app.delete("/v1/saved-meals/{key}")
def delete_saved(key: UUID, ctx: Ctx):
    if (
        not ctx[0]
        .sql("delete from saved_meals where user_id=? and id=?", (ctx[1], str(key)))
        .rowcount
    ):
        raise HTTPException(404)
    return {"deleted": True}


ALLERGENS = (
    "milk",
    "wheat",
    "egg",
    "fish",
    "peanut",
    "tree nut",
    "soy",
    "sesame",
    "shellfish",
    "mustard",
)


@app.get("/v1/suggestions")
def suggestions(
    ctx: Ctx,
    date: Day = Query(ge=FIRST_DAY, le=LAST_DAY),
    minutes: int = Query(60, ge=1, le=240),
):
    p = ctx[2]
    t = p["targets"]
    note = "Check the label and your own ingredients for allergens and cross-contact."
    if not t or not t["kcal"]:
        return {
            "items": [],
            "note": note,
            "reason": "Personalized ideas need an adult daily target.",
        }
    unknown = sorted(set(p["allergies"]) - set(ALLERGENS))
    if unknown:
        # Recipes only record the allergens in ALLERGENS. Excluding nothing would be unsafe,
        # so say why the list is empty instead of showing a silent blank screen.
        return {
            "items": [],
            "note": note,
            "reason": "Ideas can only screen for "
            + ", ".join(ALLERGENS)
            + ". Remove “"
            + "”, “".join(unknown)
            + "” from your allergies to see ideas, and check recipes for it yourself.",
        }
    used = totals(entries(ctx, date))
    if used["kcal"] is None:
        return {
            "items": [],
            "note": note,
            "reason": "A logged food has unknown energy.",
        }
    # The same sum Today shows: this day's goal, plus exercise, less food.
    day = extras(ctx, date)
    goals = day["day_goals"]
    rem = goals["kcal"] + day["exercise_kcal"] - used["kcal"]
    counts = defaultdict(int)
    for r in ctx[0].rows(
        "select food_id,count(*) as n from diary_entries where user_id=? group by food_id",
        (ctx[1],),
    ):
        counts[r["food_id"]] = r["n"]
    out = []
    ports = kitchen(ctx)
    allergies = set(p["allergies"])
    for f in foods(ctx):
        if f["kind"] != "dish" or f["minutes"] > minutes:
            continue
        if f["diet"] == "non-vegetarian" and p["diet"] != "non-vegetarian":
            continue
        if f["diet"] == "eggetarian" and p["diet"] not in (
            "eggetarian",
            "non-vegetarian",
        ):
            continue
        if p["diet"] == "Jain" and not f["jain"]:
            continue
        if f.get("allergens") is None or allergies.intersection(f["allergens"]):
            continue
        f = item(f, ports)
        n = nutrients(f, f["default_g"])
        if n["kcal"] is None or n["kcal"] > 1.1 * rem:
            continue
        gap = max(0, goals["protein"] - (used["protein"] or 0))
        score = (
            min(gap, n["protein"] or 0) / max(1, gap)
            + (n["fiber"] or 0) / 20
            - f["minutes"] / 120
            + min(counts[f["id"]], 5) * 0.025
            - abs(rem - n["kcal"]) / max(rem, 1) * 0.15
        )
        out.append((score, {**f, "nutrients": n}))
    return {"items": [f for _, f in sorted(out, key=lambda x: -x[0])], "note": note}


@app.get("/v1/account/export")
def export(ctx: Ctx):
    import base64

    from .recognition import storage

    db, uid, p = ctx
    tables = [
        "user_portions",
        "diary_entries",
        "labels",
        "cooks",
        "cook_days",
        "cook_analyses",
        "voice_days",
        "voice_requests",
        "saved_meals",
        "saved_meal_items",
        "favorites",
        "weight_logs",
        "exercise_entries",
        "water_logs",
        "water_additions",
        "health_daily",
        "addon_records",
        "scans",
        "fingerprints",
    ]
    data = {"profile": p}
    for t in tables:
        data[t] = db.rows(f"select * from {t} where user_id=?", (uid,))
        for r in data[t]:
            if "data" in r:
                r["data"] = json.loads(r["data"])
            if t == "scans" and r.get("photo_ref"):
                # One missing or unreachable photo must not block the rest of the export.
                try:
                    r["jpeg_base64"] = base64.b64encode(storage("GET", r["photo_ref"])).decode()
                except (OSError, HTTPException):
                    r["photo_unavailable"] = True
    return data


@app.delete("/v1/account")
def delete(ctx: Ctx):
    from .recognition import purge_photos

    db, uid, _ = ctx
    purge_photos(ctx)
    if store.LOCAL:
        db.sql("delete from dev_tokens where user_id=?", (uid,))
    else:
        db.sql("insert into deletion_requests values (?) on conflict do nothing", (uid,))
        db.sql("delete from profiles where user_id=?", (uid,))
        db.conn.commit()
        try:
            r = httpx.delete(
                store.SUPA + "/auth/v1/admin/users/" + uid,
                headers={
                    "apikey": store.SERVICE,
                    "Authorization": "Bearer " + store.SERVICE,
                },
                timeout=10,
            )
            if r.status_code != 404:
                r.raise_for_status()
        except httpx.HTTPError:
            raise HTTPException(503, "Account service unavailable. Retry deletion.") from None
    if store.LOCAL:
        db.sql("delete from profiles where user_id=?", (uid,))
    return {"deleted": True}


from . import cooking, logbook, micronutrients, packages, recognition  # noqa: E402, F401
