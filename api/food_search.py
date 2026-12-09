"""Explicit online search. Neither provider runs inside a diary database transaction."""

from functools import lru_cache
import os
import time
import httpx
from fastapi import APIRouter, Depends, Query
from . import catalog_store as cat, db
from .main import Ctx, throttle
from .reference_library import snapshot

router = APIRouter(prefix="/v1/catalog")


@router.get("/status")
def status(ctx: Ctx):
    return dict(
        reference_foods=len(snapshot()),
        **cat.stats(),
        off_online=os.getenv("OFF_LOOKUP", "1") == "1",
        usda_online=bool(os.getenv("FDC_API_KEY")),
    )


@lru_cache(maxsize=320)
def fetch(source, query, bucket):
    if source == "off":
        resp = httpx.get(
            "https://world.openfoodfacts.org/cgi/search.pl",
            params={
                "action": "process",
                "search_terms": query,
                "json": 1,
                "page_size": 25,
                "fields": "code,product_name,product_name_en,brands,nutriments,serving_quantity,serving_quantity_unit,nutrition_data_per,product_quantity_unit,quantity,serving_size,last_modified_t",
            },
            headers={"User-Agent": os.getenv("OFF_USER_AGENT", "FitBuds/7 (food search)")},
            timeout=9,
        )
        resp.raise_for_status()
        return [f for r in resp.json().get("products", []) if (f := cat.from_off(r))]
    resp = httpx.post(
        "https://api.nal.usda.gov/fdc/v1/foods/search",
        params={"api_key": os.environ["FDC_API_KEY"]},
        json={"query": query, "dataType": ["Branded", "Foundation"], "pageSize": 25},
        timeout=9,
    )
    resp.raise_for_status()
    return [f for r in resp.json().get("foods", []) if (f := cat.from_fdc(r))]


@router.get("/online")
def online(q: str = Query(min_length=2, max_length=100), uid=Depends(db.identity)):
    throttle((uid, "online-search"), 10)
    found, errors = {}, []
    configured = []
    if os.getenv("OFF_LOOKUP", "1") == "1":
        configured.append("off")
    if os.getenv("FDC_API_KEY"):
        configured.append("usda")
    for source in configured:
        try:
            for f in fetch(source, q.strip().casefold(), int(time.time()) // 900):
                found.setdefault(f["id"], f)
        except (httpx.HTTPError, OSError, ValueError, TypeError, KeyError):
            errors.append(source)
    with db.transaction(uid) as conn:
        for f in found.values():
            conn.sql(
                "insert into catalog_cache values (?,?) on conflict(id) do update set data=excluded.data",
                (f["id"], db.dump(f)),
            )
    return {"foods": list(found.values()), "unavailable": errors, "providers": configured}


@router.get("/items")
def browse(
    ctx: Ctx, after: str = Query("", max_length=80), limit: int = Query(30, ge=1, le=100)
):
    items = cat.browse(after, limit + 1)
    page = items[:limit]
    return {"items": page, "next": page[-1]["id"] if len(items) > limit else None}
