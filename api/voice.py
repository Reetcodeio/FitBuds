"""Voice entries with AI: hear a clip, then read its words. Neither step can write to the diary.

The person checks the proposal in the app, and only POST /v1/capture/log saves it.
"""

from contextlib import contextmanager
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Query, Request, UploadFile
from pydantic import Field

from . import db, main, voice_ai, voice_entry, voice_guard
from .meal_capture import choices
from .targets import Input

router = APIRouter(prefix="/v1/voice")
CLIP_BYTES = voice_guard.CLIP_SECONDS * voice_ai.RATE * 2 + 64 * 1024
FOODS = 40  # The most catalog names sent with an entry.


@router.get("/status")
def status(ctx: main.Ctx):
    return voice_guard.status(ctx)


class Consent(Input):
    version: str = Field(min_length=1, max_length=60)


@router.put("/consent")
def allow(b: Consent, ctx: main.Ctx):
    return {"voice_consent": voice_guard.agree(ctx, b.version)}


@router.delete("/consent")
def stop(ctx: main.Ctx):
    voice_guard.withdraw(*ctx)
    return {"voice_consent": None}


def call(uid, key, claim, work):
    """Run one paid call outside any transaction and record how it ended, whatever happens."""
    end = {}
    try:
        end["result"], end["usd"] = work()
        return end["result"]
    except voice_ai.Failed as e:
        end = {"usd": e.usd, "unused": e.unused}
        raise HTTPException(502, "The AI service didn’t give a usable answer. Try again, or use plain rules.") from None
    finally:
        voice_guard.finish(uid, key, claim, **end)


@router.post("/transcribe")
def transcribe(
    request: Request,
    later: BackgroundTasks,
    id: UUID = Query(),
    clip: UploadFile = File(...),
    uid: str = Depends(db.identity),
):
    """The words in one clip, for the person to check and correct."""
    hears, _ = voice_ai.providers()
    main.throttle((uid, "voice"), 20)
    blob = clip.file.read(CLIP_BYTES + 1)
    if len(blob) > CLIP_BYTES:
        raise HTTPException(413, f"A clip can be up to {voice_guard.CLIP_SECONDS} seconds.")
    sound = voice_ai.samples(blob)
    if not sound:
        raise HTTPException(415, "This recording can’t be read. Record it again.")
    seconds = -(-len(sound) // (voice_ai.RATE * 2))
    if seconds > voice_guard.CLIP_SECONDS + 1:
        raise HTTPException(413, f"A clip can be up to {voice_guard.CLIP_SECONDS} seconds.")
    if voice_ai.silent(sound):
        raise HTTPException(422, "Nothing was heard. Check the microphone and record again.")
    mark = voice_guard.digest(blob)
    with contextmanager(main.context)(request, uid) as ctx:
        if done := voice_guard.earlier(ctx[0], uid, id, "hear", mark):
            return done
        claim = voice_guard.reserve(ctx, id, "hear", mark, hears.ceiling(seconds), seconds)

    def work():
        text, copy = hears.hear(sound)
        if copy:
            later.add_task(hears.forget, copy)
        return {"text": text, "engine": hears.name}, None  # The answer doesn't say what it cost.

    return call(uid, id, claim, work)


class Words(Input):
    id: UUID
    text: str = Field(min_length=1, max_length=1200)


def known_foods(ctx, text):
    """Catalog foods the entry may mean. Plain rules find the words to look up; the AI sees only names."""
    entry = voice_entry.read(text)
    labels = [i["label"] for i in entry["items"]]
    whole = [" and ".join(labels)] if 1 < len(labels) <= 3 else []  # "mac and cheese"
    found = {}
    for term in [*labels, *whole]:
        for food in choices(ctx, term):
            found.setdefault(food["id"], food)
    return list(found.values())[:FOODS]


@router.post("/interpret")
def interpret(b: Words, request: Request, uid: str = Depends(db.identity)):
    """A proposal from exactly these words: foods to choose from, grams and a meal. Saves nothing."""
    _, reads = voice_ai.providers()
    main.throttle((uid, "voice"), 20)
    if not b.text.strip():
        raise HTTPException(422, "Say or type a food first.")
    mark = voice_guard.digest(b.text)
    with contextmanager(main.context)(request, uid) as ctx:
        if done := voice_guard.earlier(ctx[0], uid, b.id, "read", mark):
            return done
        foods = known_foods(ctx, b.text)
        claim = voice_guard.reserve(ctx, b.id, "read", mark, reads.ceiling(b.text, foods))

    def work():
        reading, usd = reads.read(b.text, foods)
        got = voice_ai.check(reading, b.text, foods)
        with db.transaction(uid) as conn:
            for item in got["items"]:
                options = [f for f in foods if f["id"] == item["suggested"]]
                options += [f for f in choices((conn, uid, {}), item.pop("search")) if f["id"] != item["suggested"]]
                item["options"] = options[:5]
        return {"id": str(b.id), "engine": reads.name, "ai": True, **got}, usd

    return call(uid, b.id, claim, work)
