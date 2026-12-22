"""What has to be true before a voice entry goes to an outside company, and what is kept after.

The same rules as cooking video (cook_guard.py), with their own consent, counts and money:
- The person is an adult and has agreed to these companies receiving their entry.
- The account is within its clips, minutes and readings for the day.
- The most the call could cost still fits in the whole app's voice money for the day.
- The same request never runs twice: a repeat gets the first answer.

A failed call may be sent again by the person. It counts again, and is held against the day's money
again, so no number of retries can pass the limits. The server itself never repeats a call.
"""

import hashlib
import json
import math
import time
from datetime import UTC, datetime
from threading import Event, Thread
from typing import NamedTuple

from fastapi import HTTPException

from . import db as store
from . import voice_ai
from .cook_guard import ADULT, Problem, setting, spell, today
from .db import dump, transaction

CLIPS = int(setting("VOICE_DAILY_CLIPS", 60))  # Each account, each day.
SECONDS = int(setting("VOICE_DAILY_MINUTES", 15) * 60)
READS = int(setting("VOICE_DAILY_READS", 90))
BUDGET = setting("VOICE_DAILY_BUDGET_USD", 1)  # The whole app, each day. 0 switches it off.
CLIP_SECONDS = 60
KEEP = 24 * 3600  # Words and proposals nobody saved.
LOST = 3 * 60  # A call still "running" after this was cut off by a restart.

RULES = "Use plain rules, or search for the food."
FULL = "Voice with AI is used up for everyone today. " + RULES


def now():
    return int(time.time())


def digest(content):
    return hashlib.sha256(content if isinstance(content, bytes) else content.encode()).hexdigest()


# ---------- who may use it ----------


def age_problem(profile):
    age = (profile.get("body") or {}).get("age")
    if age is None:
        return Problem("age_unknown", 403, "Voice with AI is for people aged 18 and over. Add your age under Diet and calorie goal first.")
    if age < ADULT:
        return Problem("age", 403, "Voice with AI is for people aged 18 and over. " + RULES)


def agreed(profile):
    return (profile.get("voice_consent") or {}).get("version") == voice_ai.NOTICE["version"]


def agree(ctx, version):
    db, uid, profile = ctx
    if not voice_ai.available():
        raise HTTPException(503, voice_ai.OFF)
    if problem := age_problem(profile):
        raise HTTPException(problem.code, problem.message)
    if version != voice_ai.NOTICE["version"]:
        raise HTTPException(409, "This has changed since you read it. Read it again, then choose.")
    given = {"version": version, "at": datetime.now(UTC).isoformat(timespec="seconds")}
    db.sql("update profiles set data=? where user_id=?", (dump({**profile, "voice_consent": given}), uid))
    return given


def withdraw(db, uid, profile):
    """Stop new calls and drop the words that are waiting. The day's counts stay."""
    new = {k: v for k, v in profile.items() if k != "voice_consent"}
    db.sql("update profiles set data=? where user_id=?", (dump(new), uid))
    db.sql("delete from voice_requests where user_id=?", (uid,))


# ---------- today's allowance ----------


def left(db, uid):
    used = db.one("select clips,seconds,reads from voice_days where user_id=? and day=?", (uid, today()))
    clips, seconds, reads = (used["clips"], used["seconds"], used["reads"]) if used else (0, 0, 0)
    return {"clips": max(0, CLIPS - clips), "seconds": max(0, SECONDS - seconds), "reads": max(0, READS - reads)}


def problem_with(db, uid, profile, kind):
    """The first thing that stops this person's next call, or None."""
    if problem := age_problem(profile):
        return problem
    if not agreed(profile):
        return Problem("consent", 403, "Allow voice with AI first. Nothing was sent.")
    have = left(db, uid)
    if not have["reads"] or kind == "hear" and not (have["clips"] and have["seconds"]):
        return Problem("limit", 429, "You’ve used today’s voice entries with AI. They start again at midnight. " + RULES)
    spent = db.one("select micros from voice_spend where day=?", (today(),))
    if (spent["micros"] if spent else 0) >= BUDGET * 1e6:
        return Problem("budget", 503, FULL)


def status(ctx):
    """What the Voice log screen needs to know before anything is recorded."""
    db, uid, profile = ctx
    out = {"available": False, "reason": "off", "message": voice_ai.OFF, "notice": None, "left": None, "clip_seconds": CLIP_SECONDS}
    if not voice_ai.available():
        return out
    problem = problem_with(db, uid, profile, "hear")
    return {
        **out,
        "available": problem is None,
        "reason": problem and problem.reason,
        "message": problem and problem.message,
        "notice": voice_ai.NOTICE,
        "left": left(db, uid),
    }


# ---------- one call ----------


class Claim(NamedTuple):
    day: str
    kind: str
    seconds: int
    micros: int


def earlier(db, uid, key, kind, mark):
    """The answer this request already has, or None if it may be sent."""
    row = db.one("select * from voice_requests where user_id=? and id=?", (uid, str(key)))
    if row is None or row["created"] < now() - KEEP:
        return None
    if row["kind"] != kind or row["digest"] != mark:
        raise HTTPException(409, "This request was already used for something else.")
    if row["state"] == "saved":
        raise HTTPException(409, "This entry is already in your diary.")
    if row["state"] == "running" and row["created"] >= now() - LOST:
        raise HTTPException(409, "Still working on this. Try again in a moment.")
    return json.loads(row["data"]) if row["state"] == "done" else None


def reserve(ctx, key, kind, mark, usd, seconds=0):
    """Take this call's allowance and the most it can cost, or raise and take nothing.

    Each count moves in one statement that only succeeds inside its limit, so calls that arrive
    together can't both take the last of anything. An error undoes the whole transaction.
    """
    db, uid, profile = ctx
    if problem := problem_with(db, uid, profile, kind):
        raise HTTPException(problem.code, problem.message)
    micros = math.ceil(round(usd * 1e6, 3)) if math.isfinite(usd) else 0
    if micros <= 0:
        raise HTTPException(503, voice_ai.OFF)
    claim = Claim(today(), kind, seconds, micros)
    clip, read = (1, 0) if kind == "hear" else (0, 1)
    if not db.one(
        "insert into voice_days values (?,?,?,?,?) on conflict(user_id,day) do update"
        " set clips=voice_days.clips+excluded.clips, seconds=voice_days.seconds+excluded.seconds,"
        " reads=voice_days.reads+excluded.reads"
        " where voice_days.clips+excluded.clips<=? and voice_days.seconds+excluded.seconds<=?"
        " and voice_days.reads+excluded.reads<=? returning clips",
        (uid, claim.day, clip, seconds, read, CLIPS, SECONDS, READS),
    ) or seconds > SECONDS:
        raise HTTPException(429, f"You have {spell(left(db, uid)['seconds'])} of voice with AI left today. " + RULES)
    cap = int(BUDGET * 1e6)
    if micros > cap or not db.one(
        "insert into voice_spend values (?,?) on conflict(day) do update"
        " set micros=voice_spend.micros+excluded.micros"
        " where voice_spend.micros+excluded.micros<=? returning micros",
        (claim.day, micros, cap),
    ):
        raise HTTPException(503, FULL)
    db.sql("delete from voice_requests where user_id=? and (id=? or created<?)", (uid, str(key), now() - KEEP))
    db.sql("insert into voice_requests values (?,?,?,'running',?,?,'{}')", (uid, str(key), kind, now(), mark))
    return claim


def finish(uid, key, claim, result=None, usd=None, unused=False):
    """Record how it ended. usd: what was billed, or None if nobody knows: then the hold stays."""
    with transaction(uid) as db:
        db.sql(
            "update voice_requests set state=?, data=? where user_id=? and id=? and state='running'",
            ("failed" if result is None else "done", dump(result or {}), uid, str(key)),
        )
        if unused:
            clip, read = (1, 0) if claim.kind == "hear" else (0, 1)
            db.sql(
                "update voice_days set clips=clips-?, seconds=seconds-?, reads=reads-? where user_id=? and day=?",
                (clip, claim.seconds, read, uid, claim.day),
            )
            usd = 0
        if usd is not None:
            db.sql(
                "update voice_spend set micros=micros+? where day=?",
                (math.ceil(round(usd * 1e6, 3)) - claim.micros, claim.day),
            )


# ---------- the save a person confirmed ----------


def reviewed(ctx, key, text, entries):
    """Refuse a save that isn't from the words and foods this person was shown."""
    db, uid, _ = ctx
    row = db.one("select * from voice_requests where user_id=? and id=? and kind='read'", (uid, str(key)))
    again = HTTPException(409, "These foods no longer match your words. Tap Find matches again.")
    if row is None or row["digest"] != digest(text):
        raise again
    if row["state"] == "saved":
        # A repeat after a lost connection. main.save() returns what is already there.
        if all(db.one("select 1 from diary_entries where user_id=? and id=?", (uid, str(e.id))) for e in entries):
            return
        raise again
    shown = {o["id"] for i in json.loads(row["data"]).get("items", []) for o in i["options"]}
    if row["state"] != "done" or any(e.food_id not in shown for e in entries):
        raise again


def saved(ctx, key):
    """The entry is in the diary, so the words it came from are no longer needed."""
    db, uid, _ = ctx
    db.sql("update voice_requests set state='saved', data='{}' where user_id=? and id=?", (uid, str(key)))
    db.sql("delete from voice_requests where user_id=? and id<>? and state<>'running'", (uid, str(key)))


# ---------- words nobody saved ----------


def tidy():
    with transaction() as db:
        db.sql("delete from voice_requests where created<?", (now() - KEEP,))


def start_tidying(every=3600):
    """At start and every hour while the server is awake. Returns the function that stops it."""
    stop = Event()

    def work():
        while True:
            try:
                tidy()
            except Exception as e:  # noqa: BLE001 - the diary must keep working without it.
                print(f"[voice] clean-up failed, will retry: {type(e).__name__}", flush=True)
            if store.LOCAL or stop.wait(every):
                return

    if store.LOCAL:
        work()
    else:
        Thread(target=work, name="voice-clean-up", daemon=True).start()
    return stop.set
