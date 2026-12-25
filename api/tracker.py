"""ASGI entry for the expanded tracker. All diary writes use the original API."""

from contextlib import asynccontextmanager
from importlib import import_module
import os

from fastapi import FastAPI, Query
from fastapi.routing import APIRoute
from fastapi.staticfiles import StaticFiles
from . import db, main, reference_library, catalog_store
from .food import norm
from . import addon_access, diary_addons, health_links, meal_capture, food_search, billing, voice, voice_guard


@asynccontextmanager
async def lifespan(app):
    defaults = {
        "OFF_LOOKUP": "1",
        "OFF_USER_AGENT": "FitBuds/10.0 (https://github.com/Reetcodeio/FitBuds)",
    }
    provided = {k: v for k, v in defaults.items() if k not in os.environ}
    os.environ.update(provided)
    try:
        async with main.app.router.lifespan_context(main.app):
            if db.LOCAL:
                reference_library.seed()
            stop = voice_guard.start_tidying()
            try:
                yield
            finally:
                stop()
    finally:
        for k, v in provided.items():
            if os.environ.get(k) == v:
                os.environ.pop(k, None)


app = FastAPI(
    title="fitbuds",
    version="7.0.0",
    lifespan=lifespan,
    middleware=main.app.user_middleware,
    exception_handlers=main.app.exception_handlers,
)


@app.get("/v1/foods/search")
def search(
    ctx: main.Ctx,
    q: str = Query("", max_length=100),
    group: str | None = Query(None, max_length=60),
):
    if group == "Expanded catalog":
        ports = main.kitchen(ctx)
        found = catalog_store.search(q) if q.strip() else catalog_store.browse(limit=30)
        return [main.listed(f, ports) for f in found]
    local = main.search(ctx, q, group)
    if group and group != "USDA foods":
        return local
    conn, uid, _ = ctx
    fav = {
        r["food_id"] for r in conn.rows("select food_id from favorites where user_id=?", (uid,))
    }
    recent = {
        r["food_id"]
        for r in conn.rows("select distinct food_id from diary_entries where user_id=?", (uid,))
    }
    extended = reference_library.results(q, group, fav | recent)
    ports = main.kitchen(ctx)
    additions = [
        main.listed(f, ports, favorite=f["id"] in fav, recent=f["id"] in recent)
        for f in extended
    ]
    if not q.strip():
        return local + additions
    direct = [f for f in local if main.matches(f, q) >= 0.94]
    ids = {f["id"] for f in direct}
    terms = set(reference_library.words(q))
    # USDA descriptions carry preparation details that a curated display name may omit.
    if terms and not group:
        for f in reference_library.CURATED.values():
            if f["id"] not in ids and terms.issubset(reference_library.words(f["usda_name"])):
                direct.append(
                    main.listed(f, ports, favorite=f["id"] in fav, recent=f["id"] in recent)
                )
                ids.add(f["id"])
    home = direct + additions + [f for f in local if f["id"] not in ids]
    # The bundled catalog is ranked by its own FTS index. Keep every local and
    # reference result ahead of it, and avoid repeating the same product.
    seen_ids = {f["id"] for f in home}
    seen_names = {(norm(f["name"]), norm(f.get("brand", ""))) for f in home}
    branded = []
    if not group:
        for f in catalog_store.search(q):
            name = (norm(f["name"]), norm(f.get("brand", "")))
            if f["id"] in seen_ids or name in seen_names:
                continue
            seen_ids.add(f["id"])
            seen_names.add(name)
            branded.append(main.listed(f, ports))
    return home + branded


@app.get("/v1/groups")
def groups(ctx: main.Ctx):
    return sorted(set(main.groups(ctx)) | {"USDA foods", "Expanded catalog"})


@app.get("/v1/foods/group/{group}")
def by_group(group: str, ctx: main.Ctx, q: str = Query("", max_length=100)):
    return search(ctx, q, group[:60])


@app.get("/v1/library/categories")
def categories(ctx: main.Ctx):
    return [{"name": k, "count": len(v)} for k, v in reference_library.categories().items()]


@app.get("/v1/library/foods")
def browse(ctx: main.Ctx, category: str = Query(max_length=100), offset: int = Query(0, ge=0)):
    rows = reference_library.categories().get(category, [])
    ports = main.kitchen(ctx)
    return {
        "total": len(rows),
        "items": [
            main.listed(reference_library.for_browse(r), ports)
            for r in rows[offset : offset + 30]
        ],
    }


# Keep the original authentication, validation, and handlers on every delegated route.
extended_paths = {route.path for route in app.routes}
app.router.routes.extend(
    route
    for route in main.app.routes
    if isinstance(route, APIRoute) and route.path not in extended_paths
)


# These modules attach routes to diary_addons.router and health_links.router on import.
for name in ("planning", "diary_extras", "fitbit_foods"):
    import_module(f".{name}", __package__)
for addition in (addon_access, diary_addons, health_links, meal_capture, food_search, billing, voice):
    app.include_router(addition.router)
app.mount("/addons", StaticFiles(directory=main.store.ROOT / "addons_web", html=True), name="addons")
app.mount("/", StaticFiles(directory=main.store.ROOT / "preview", html=True), name="diary")
