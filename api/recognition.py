from functools import lru_cache
import hashlib
import hmac
import io
import json
import os
import secrets
import time
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import numpy as np
from fastapi import Depends, File, Form, HTTPException, Request, UploadFile
from PIL import Image, ImageOps, UnidentifiedImageError

from . import db as store
from .db import dump, identity
from .food import CAT, LABELS, ROOT
from .main import Ctx, app, getfood, kitchen, listed, opened, throttle

MODE = os.getenv("RECOGNIZER", "fixture" if store.LOCAL else "off")
if MODE not in ("fixture", "onnx", "off") or MODE == "fixture" and not store.LOCAL:
    raise RuntimeError("Fixture recognition is restricted to local development.")
KEY = os.environ.get("FEEDBACK_SECRET", "").encode() or (
    secrets.token_bytes(32) if store.LOCAL else b""
)
if not store.LOCAL and len(KEY) < 32:
    raise RuntimeError("Set a private FEEDBACK_SECRET of at least 32 bytes.")
SAMPLE = ROOT / "mobile/assets/dal-sample.jpg"
PHOTO_ROOT = Path(os.getenv("PHOTO_DIR", "var/private"))


def sanitize(blob):
    try:
        with Image.open(io.BytesIO(blob)) as im:
            if im.format not in ("JPEG", "PNG", "WEBP") or im.width * im.height > 16_000_000:
                raise ValueError()
            im = ImageOps.exif_transpose(im).convert("RGB")
            im.thumbnail((1200, 1200))
            out = io.BytesIO()
            im.save(out, "JPEG", quality=85)
            return out.getvalue()
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise HTTPException(422, "Use a smaller JPEG, PNG or WebP food photo.") from None


def upload(file):
    if file.content_type not in (
        "image/jpeg",
        "image/png",
        "image/webp",
        "application/octet-stream",
    ):
        raise HTTPException(415, "Unsupported image type.")
    b = file.file.read(5 * 1024 * 1024 + 1)
    if len(b) > 5 * 1024 * 1024:
        raise HTTPException(413, "Image exceeds 5 MiB.")
    return sanitize(b)


def tensor(blob):
    im = ImageOps.fit(Image.open(io.BytesIO(blob)), (224, 224))
    a = np.asarray(im, dtype=np.float32) / 255
    return (
        (a - np.array([0.485, 0.456, 0.406], np.float32))
        / np.array([0.229, 0.224, 0.225], np.float32)
    ).transpose(2, 0, 1)[None]


def infer(blob, scenario=None, version=None):
    if MODE == "off":
        return None
    if MODE == "fixture":
        # Named demonstration branches use only the bundled sample.
        if blob != sanitize(SAMPLE.read_bytes()):
            return None
        probs = np.zeros(45)
        indices = [LABELS.index(x) for x in ("yellow-dal", "sambar", "kadhi")]
        probs[indices] = [0.78, 0.14, 0.08]
        if scenario == "group":
            probs[:] = 0
            probs[13:19] = [0.23, 0.22, 0.21, 0.15, 0.10, 0.09]
        elif scenario == "nonfood":
            probs[:] = 0
            probs[-1] = 1
        elif scenario == "unknown":
            probs[:] = 1 / 45
        vec = np.ones(128) / np.sqrt(128)
        return probs, vec, "fixture-v1"
    try:
        sess, meta = load_model(version)
        logits, features = sess.run(["logits", "embedding"], {"image": tensor(blob)})
        scores = logits.reshape(45) / meta["temperature"]
        probs = np.exp(scores - scores.max())
        probs /= probs.sum()
        return probs, features.reshape(128), meta["version"]
    except (OSError, ValueError, KeyError, RuntimeError, ImportError):
        return None


@lru_cache(maxsize=3)
def load_model(version=None):
    import onnxruntime as ort

    path = Path(os.environ["MODEL_DIR"])
    if version:
        if not (path / version).resolve().is_relative_to(path.resolve()):
            raise ValueError("Invalid artifact path")
        path = path / version
    meta = json.loads((path / "model.json").read_text())
    model = path / "model.onnx"
    if (
        meta["labels"] != LABELS
        or meta["temperature"] <= 0
        or meta["sha256"] != hashlib.sha256(model.read_bytes()).hexdigest()
    ):
        raise ValueError("Model contract mismatch")
    if meta.get("fixture") or store.MODE == "production" and not meta.get("approved_release"):
        raise ValueError("Model unavailable for serving")
    return ort.InferenceSession(str(model), providers=["CPUExecutionProvider"]), meta


def result(pred, ctx):
    if pred is None:
        return {
            "route": "search",
            "matches": [],
            "group": None,
            "model_version": "unavailable",
        }
    p, vec, version = pred
    groups = {}
    for i, k in enumerate(LABELS[:-1]):
        groups[CAT[k]["group"]] = groups.get(CAT[k]["group"], 0) + float(p[i])
    group = max(groups, key=groups.get)
    ranking = {k: float(p[i]) for i, k in enumerate(LABELS[:-1])}
    if ctx[2]["memory"] and p[-1] < 0.5:
        for row in ctx[0].rows(
            "select food_id,embedding from fingerprints where user_id=? and model_version=?",
            (ctx[1], version),
        ):
            old = np.array(
                json.loads(row["embedding"])
                if isinstance(row["embedding"], str)
                else row["embedding"]
            )
            sim = np.dot(vec, old) / (np.linalg.norm(vec) * np.linalg.norm(old) + 1e-8)
            if sim > 0.85:
                ranking[row["food_id"]] = max(
                    ranking.get(row["food_id"], 0), min(0.96, float(sim) * 0.93)
                )
    ports = kitchen(ctx)
    top = sorted(ranking, key=ranking.get, reverse=True)[:3]
    route = (
        "nonfood"
        if p[-1] >= 0.5
        else "confirm"
        if ranking[top[0]] >= 0.60
        else "group"
        if groups[group] >= 0.67
        else "uncertain"
    )
    return {
        "route": route,
        "group": group if route in ("confirm", "group") else None,
        "group_confidence": round(groups[group], 4),
        "matches": []
        if route == "nonfood"
        else [
            {
                "id": k,
                "score": round(ranking[k], 4),
                "name": CAT[k]["name"],
                "default_g": ports.get(CAT[k]["unit"], CAT[k]["portion"]),
            }
            for k in top
            if k in CAT
        ],
        "model_version": version,
    }


def ticket(uid, sid, exp, blob):
    return hmac.new(KEY, f"{uid}/{sid}/{exp}/".encode() + blob, hashlib.sha256).hexdigest()


def read_photo(blob, uid, scenario=None):
    """Everything that only needs the photo. It can take most of a minute, so it never uses the database."""
    version = None
    registry = os.getenv("MODEL_REGISTRY")
    if registry and MODE == "onnx":
        from ml.registry import selected

        state = json.loads(Path(registry).read_text())
        version = selected(state, uid)
        trial = state.get("trial")
        if trial and state["candidates"][trial]["stage"] == "shadow":
            # Log only aggregate course agreement, never identity, photos, or scores.
            shadow = infer(blob, version=trial)
            pred = infer(blob, scenario, version) if version else None
            import logging

            if pred and shadow:
                logging.getLogger("model.shadow").info(
                    "shadow label agreement=%d",
                    int(pred[0].argmax() == shadow[0].argmax()),
                )
        else:
            pred = infer(blob, scenario, version) if version else None
    else:
        pred = infer(blob, scenario)
    if pred is not None or scenario is not None:
        return pred, None
    from .photo_scan import observations

    return None, observations(blob)


def recognize(blob, ctx, read):
    pred, noticed = read
    res = result(pred, ctx)
    if noticed is not None:
        # The hosted service has no approved 45-class classifier. Use the
        # bundled zero-shot food encoder as suggestions, never as an exact ID.
        from . import plate_vision
        from .meal_capture import choices
        from .photo_scan import match_photo

        labels, lines, engine = noticed
        observed = match_photo(labels, lines, engine)
        matches = []
        seen = set()
        ports = kitchen(ctx)
        for entry in observed["matches"]:
            try:
                food = getfood(ctx, entry["id"])
            except HTTPException:
                continue
            matches.append({**entry, "food": listed(food, ports)})
            seen.add(entry["id"])
        # The bundled model is exploratory: a real dal-and-rice photo was
        # mislabeled as biryani. Keep it behind an explicit test flag.
        visual = (
            plate_vision.suggest(blob)
            if not matches
            and os.getenv("FITBUDS_EXPERIMENTAL_PLATE_VISION") == "1"
            and plate_vision.available()
            else []
        )
        terms = ([observed["search_term"]] if observed["search_term"] else []) + visual
        for term in terms:
            for option in choices(ctx, term)[:1]:
                if option["id"] not in seen:
                    try:
                        food = getfood(ctx, option["id"])
                    except HTTPException:
                        continue
                    seen.add(option["id"])
                    matches.append({"id": option["id"], "name": food["name"],
                                    "evidence": "Photo suggestion", "food": listed(food, ports)})
            if len(matches) == 3:
                break
        res = {
            "route": "water" if observed["route"] == "water" else "confirm" if matches else "search",
            "matches": matches,
            "group": None,
            "model_version": plate_vision.VERSION if visual else engine,
            "water_candidate": observed.get("water_candidate", False),
            "search_term": observed.get("search_term", ""),
        }
        if not matches and not observed.get("search_term") and MODE == "off":
            raise HTTPException(503, "Food photo recognition is not enabled. Search by name or scan a package barcode.")
    sid = str(uuid4())
    exp = int(time.time()) + 1800
    res.update(id=sid, fixture=res["model_version"] == "fixture-v1", expires=exp)
    ctx[0].sql("insert into scans values (?,?,?,null)", (ctx[1], sid, dump(res)))
    return dict(res, ticket=ticket(ctx[1], sid, exp, blob))


@app.post("/v1/scanner/barcode-photo")
def barcode_photo(request: Request, uid=Depends(identity), photo: UploadFile = File(...)):
    from .photo_scan import read_barcodes
    with opened(request, uid):
        throttle((uid, "barcode-photo"), 30)
    return {"codes": read_barcodes(upload(photo))}


@app.post("/v1/recognize")
def recognize_upload(request: Request, uid=Depends(identity), photo: UploadFile = File(...)):
    with opened(request, uid):
        throttle((uid, "recognition"), 30)
    blob = upload(photo)
    read = read_photo(blob, uid)
    with opened(request, uid) as ctx:
        return recognize(blob, ctx, read)


@app.post("/v1/dev/sample")
def sample(ctx: Ctx, scenario: str = "dish"):
    if MODE != "fixture":
        raise HTTPException(404)
    throttle((ctx[1], "recognition"), 30)
    blob = sanitize(SAMPLE.read_bytes())
    return recognize(blob, ctx, read_photo(blob, ctx[1], scenario))


def storage(method, key, blob=None):
    if store.LOCAL:
        path = PHOTO_ROOT / key
        if method == "DELETE":
            path.unlink(missing_ok=True)
        elif method == "GET":
            return path.read_bytes()
        else:
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            path.write_bytes(blob)
            path.chmod(0o600)
        return
    try:
        r = httpx.request(
            method,
            store.SUPA + "/storage/v1/object/shared-food/" + key,
            headers={
                "Authorization": "Bearer " + store.SERVICE,
                "apikey": store.SERVICE,
                "Content-Type": "image/jpeg",
                "x-upsert": "true",
            },
            content=blob,
            timeout=12,
        )
        if method == "DELETE" and r.status_code == 404:
            return
        r.raise_for_status()
        return r.content
    except httpx.HTTPError:
        raise HTTPException(503, "Private storage unavailable. Retry.") from None


def purge_photos(ctx):
    db, uid, _ = ctx
    # Object keys derive from recorded scan IDs. Include unlinked uploads after a failed commit.
    if store.LOCAL:
        for path in (PHOTO_ROOT / uid).glob("*.jpg"):
            path.unlink(missing_ok=True)
    else:
        for row in db.rows("select id,photo_ref from scans where user_id=?", (uid,)):
            if row["photo_ref"]:
                storage("DELETE", row["photo_ref"])
        # Sweep storage objects whose feedback transaction never committed. Service key is server-only.
        try:
            while True:
                response = httpx.post(
                    store.SUPA + "/storage/v1/object/list/shared-food",
                    headers={
                        "apikey": store.SERVICE,
                        "Authorization": "Bearer " + store.SERVICE,
                    },
                    json={"prefix": uid + "/", "limit": 100, "offset": 0},
                    timeout=10,
                )
                response.raise_for_status()
                objects = response.json()
                if not objects:
                    break
                for obj in objects:
                    key = obj["name"]
                    if "/" in key or key in (".", ".."):
                        raise ValueError("Unexpected storage key")
                    storage("DELETE", uid + "/" + key)
        except (httpx.HTTPError, ValueError):
            raise HTTPException(503, "Could not finish photo deletion. Retry.") from None
    db.sql("update scans set photo_ref=null where user_id=?", (uid,))


@app.post("/v1/scans/{key}/feedback")
def feedback(
    key: UUID,
    ctx: Ctx,
    food_id: str = Form(...),
    photo: UploadFile | None = File(None),
    proof: str = Form(""),
    sample_photo: bool = Form(False),
):
    db, uid, p = ctx
    row = db.one("select * from scans where user_id=? and id=?", (uid, str(key)))
    if not row:
        raise HTTPException(404)
    f = getfood(ctx, food_id)
    r = json.loads(row["data"])
    if f["kind"] != "dish" and r.get("model_version") not in ("apple-vision", "label-ocr"):
        raise HTTPException(422, "Choose a dish.")
    chosen = r.get("chosen")
    if chosen and chosen != food_id:
        raise HTTPException(409, "Scan feedback already recorded.")
    r.update(
        chosen=food_id,
        corrected=bool(r["matches"] and r["matches"][0]["id"] != food_id),
    )
    ref = row["photo_ref"]
    if (photo or sample_photo) and (p["share_photos"] or p["memory"]):
        blob = (
            sanitize(SAMPLE.read_bytes())
            if sample_photo and MODE == "fixture"
            else upload(photo)
            if photo
            else None
        )
        if (
            not blob
            or r["expires"] < time.time()
            or not hmac.compare_digest(proof, ticket(uid, key, r["expires"], blob))
        ):
            raise HTTPException(422, "Photo confirmation expired. Scan again.")
        if (
            p["memory"]
            and (
                pred := infer(
                    blob,
                    version=r["model_version"] if os.getenv("MODEL_REGISTRY") else None,
                )
            )
            is not None
            and pred[2] == r["model_version"]
            and r["route"] != "nonfood"
        ):
            db.sql(
                "insert into fingerprints values (?,?,?,?,?) on conflict(user_id,id) do update set food_id=excluded.food_id",
                (uid, str(key), food_id, pred[2], dump(pred[1].tolist())),
            )
        if p["share_photos"] and r["route"] != "nonfood":
            ref = f"{uid}/{key}.jpg"
            storage("POST", ref, blob)
    db.sql(
        "update scans set data=?,photo_ref=? where user_id=? and id=?",
        (dump(r), ref, uid, str(key)),
    )
    return {"id": key, "chosen": food_id, "photo_shared": bool(ref)}
