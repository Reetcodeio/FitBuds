"""What has to be true before a cooking video is analyzed, and what is cleaned up after.

- The person is an adult and has agreed to this company receiving their video.
- The account is within its analyses and minutes for the day.
- The most the analysis could cost still fits in the whole app's money for the day.
- The same request never runs twice.
- Every copy a company may hold is written down before it can exist, and struck off only once
  the company confirms it is gone.

All of it lives in the database, so a restart forgets nothing. Days follow India time.
"""

import json
import math
import os
import time
from datetime import UTC, datetime, timedelta, timezone
from threading import Event, Thread
from typing import NamedTuple

import httpx
from fastapi import HTTPException

from . import video_ai
from . import db as store
from .db import dump, transaction


def setting(name, default):
    """A limit from the environment. One that makes no sense means none allowed, never no limit."""
    try:
        value = float(os.getenv(name, default))
    except ValueError:
        return 0
    return value if math.isfinite(value) and value > 0 else 0


ANALYSES = int(setting("COOK_DAILY_ANALYSES", 3))  # Each account, each day.
SECONDS = int(setting("COOK_DAILY_MINUTES", 10) * 60)
BUDGET = setting("COOK_DAILY_BUDGET_USD", 1)  # The whole app, each day. 0 switches video off.
ADULT = 18
KEEP = 24 * 3600  # A finished list waits this long for a phone that lost its connection.
LOST = 20 * 60  # An analysis still "running" after this was cut off by a restart.
PAUSE = 1  # Seconds between tries to delete a copy.
INDIA = timezone(timedelta(hours=5, minutes=30))
# Names no account. The copies belong to the server, and must be removed even after one is deleted.
SERVER = "cook-clean-up"


def now():
    return int(time.time())


def today():
    return datetime.fromtimestamp(now(), INDIA).date().isoformat()


def spell(seconds):
    m, s = divmod(int(seconds), 60)
    return " ".join([f"{m} min"] * (m > 0) + [f"{s} s"] * (s > 0 or not m))


# ---------- who may send a video ----------


class Problem(NamedTuple):
    reason: str
    code: int
    message: str


def age_problem(profile):
    age = (profile.get("body") or {}).get("age")
    if age is None:
        return Problem("age_unknown", 403, "Cooking videos are for people aged 18 and over. Add your age under Diet and calorie goal first.")
    if age < ADULT:
        return Problem(
            "age", 403, "Cooking videos are for people aged 18 and over. You can list the ingredients yourself."
        )


def offered(profile):
    """Whether the app should offer recording to this person at all."""
    problem = age_problem(profile)
    return video_ai.available() and not (problem and problem.reason == "age")


def agreed(profile, ai):
    return (profile.get("cook_consent") or {}).get("version") == ai.notice["version"]


def agree(ctx, version):
    db, uid, profile = ctx
    ai = video_ai.for_server()
    if problem := age_problem(profile):
        raise HTTPException(problem.code, problem.message)
    if version != ai.notice["version"]:
        raise HTTPException(409, "This has changed since you read it. Read it again, then choose.")
    at = datetime.now(UTC).isoformat(timespec="seconds")
    new = {**profile, "cook_consent": {"version": version, "at": at}}
    db.sql("update profiles set data=? where user_id=?", (dump(new), uid))
    return new["cook_consent"]


def withdraw(db, uid, profile):
    """Stop new uploads and drop the lists that are waiting. The day's count stays."""
    new = {k: v for k, v in profile.items() if k != "cook_consent"}
    db.sql("update profiles set data=? where user_id=?", (dump(new), uid))
    db.sql("delete from cook_analyses where user_id=?", (uid,))


# ---------- today's allowance ----------


def left(db, uid):
    used = db.one("select analyses,seconds from cook_days where user_id=? and day=?", (uid, today()))
    analyses, seconds = (used["analyses"], used["seconds"]) if used else (0, 0)
    return {"analyses": max(0, ANALYSES - analyses), "seconds": max(0, SECONDS - seconds)}


def most(ai, seconds, clips):
    """The most this analysis can cost, in millionths of a dollar. Refuses a provider that can't say."""
    if not ai.paid:
        return 0
    try:
        micros = math.ceil(round(ai.ceiling(seconds, clips) * 1e6, 3))
    except (AttributeError, TypeError, ValueError, OverflowError):
        micros = 0
    if micros <= 0:
        raise HTTPException(503, video_ai.OFF)
    return micros


FULL = "Cooking videos are used up for everyone today. Try again tomorrow, or list the ingredients yourself."


def problem_with(db, uid, profile, ai):
    """The first thing that stops this person sending a video now, or None."""
    if problem := age_problem(profile):
        return problem
    if not agreed(profile, ai):
        return Problem("consent", 403, "Allow cooking videos first. Nothing was sent.")
    have = left(db, uid)
    if not have["analyses"]:
        return Problem("limit", 429, f"You’ve used today’s {ANALYSES} cooking videos. They start again at midnight.")
    if not have["seconds"]:
        return Problem(
            "limit", 429, f"You’ve used today’s {spell(SECONDS)} of cooking video. It starts again at midnight."
        )
    spent = db.one("select micros from cook_spend where day=?", (today(),))
    if BUDGET <= 0 or (spent["micros"] if spent else 0) + most(ai, 1, 1) > BUDGET * 1e6:
        return Problem("budget", 503, FULL)


def status(ctx):
    """What the Cook screen needs to know before anyone films anything."""
    db, uid, profile = ctx
    db.sql("delete from cook_analyses where user_id=? and created<?", (uid, now() - KEEP))
    out = {
        "available": False,
        "reason": "off",
        "message": video_ai.OFF,
        "notice": None,
        "demo": False,
        "left": left(db, uid),
        "limits": {"analyses": ANALYSES, "seconds": SECONDS},
    }
    try:
        ai = video_ai.for_server()
        problem = problem_with(db, uid, profile, ai)
    except HTTPException:
        return out
    return {
        **out,
        "available": problem is None,
        "reason": problem and problem.reason,
        "message": problem and problem.message,
        "notice": ai.notice,
        "demo": ai.demo,
    }


# ---------- one analysis ----------


class Claim(NamedTuple):
    day: str
    seconds: int
    micros: int


def find(db, uid, key):
    """An earlier request with this ID: its state and answer, or None."""
    row = db.one("select state,created,data from cook_analyses where user_id=? and id=?", (uid, str(key)))
    if row is None or row["created"] < now() - KEEP:
        return None
    lost = row["state"] == "running" and row["created"] < now() - LOST
    return {"state": "failed" if lost else row["state"], "result": json.loads(row["data"]).get("result")}


def earlier(db, uid, key):
    """The answer this request already has. Raises while it is still being worked out."""
    row = find(db, uid, key)
    if row and row["state"] == "running":
        raise HTTPException(409, "Still working on this video. Wait a moment.")
    return row["result"] if row and row["state"] == "done" else None


def before_upload(uid, key):
    """Turn a video away before it is received. Returns the answer if this request already has one."""
    ai = video_ai.for_server()
    with transaction(uid) as db:
        if done := earlier(db, uid, key):
            return done
        row = db.one("select data from profiles where user_id=?", (uid,))
        problem = problem_with(db, uid, json.loads(row["data"]) if row else {}, ai)
    if problem:
        raise HTTPException(problem.code, problem.message)


def reserve(ctx, key, seconds, clips, ai):
    """Take one analysis, its minutes and the most it can cost, or raise and take nothing.

    Each count moves in a single statement that only succeeds inside its limit, so requests that
    arrive together cannot both take the last of anything. An error undoes the whole transaction.
    """
    db, uid, profile = ctx
    if problem := problem_with(db, uid, profile, ai):
        raise HTTPException(problem.code, problem.message)
    if seconds > SECONDS:
        raise HTTPException(
            422, f"That’s {spell(seconds)} of video. One cook can have up to {spell(SECONDS)}. Remove a clip."
        )
    claim = Claim(today(), seconds, most(ai, seconds, clips))
    taken = db.one(
        "insert into cook_days values (?,?,1,?) on conflict(user_id,day) do update"
        " set analyses=cook_days.analyses+1, seconds=cook_days.seconds+excluded.seconds"
        " where cook_days.analyses<? and cook_days.seconds+excluded.seconds<=? returning analyses",
        (uid, claim.day, seconds, ANALYSES, SECONDS),
    )
    if not taken:
        have = left(db, uid)
        raise HTTPException(
            429,
            f"You have {spell(have['seconds'])} of cooking video left today. Remove a clip, or wait until midnight.",
        )
    cap = int(BUDGET * 1e6)
    if claim.micros > cap or not db.one(
        "insert into cook_spend values (?,?) on conflict(day) do update"
        " set micros=cook_spend.micros+excluded.micros"
        " where cook_spend.micros+excluded.micros<=? returning micros",
        (claim.day, claim.micros, cap),
    ):
        raise HTTPException(503, FULL)
    db.sql("delete from cook_analyses where user_id=? and (id=? or created<?)", (uid, str(key), now() - KEEP))
    db.sql("insert into cook_analyses values (?,?,'running',?,'{}')", (uid, str(key), now()))
    return claim


def known(usd):
    """A bill that can be believed, or None. A negative one would hand money back to the day."""
    real = isinstance(usd, (int, float)) and not isinstance(usd, bool) and math.isfinite(usd) and usd >= 0
    if usd is not None and not real:
        print("[cook] a provider sent a bill that makes no sense; keeping the whole hold", flush=True)
    return usd if real else None


def finish(uid, key, claim, result=None, usd=None, unused=False):
    """Record how it ended. usd: what the provider billed, or None if nobody knows."""
    usd = known(usd)
    with transaction(uid) as db:
        db.sql(
            "update cook_analyses set state=?, data=? where user_id=? and id=? and state='running'",
            ("done" if result else "failed", dump({"result": result} if result else {}), uid, str(key)),
        )
        if unused:
            db.sql(
                "update cook_days set analyses=analyses-1, seconds=seconds-? where user_id=? and day=?",
                (claim.seconds, uid, claim.day),
            )
            usd = 0
        if usd is not None and claim.micros:
            # An unknown bill keeps the whole hold: better to stop early than to overspend.
            db.sql(
                "update cook_spend set micros=micros+? where day=?",
                (math.ceil(round(usd * 1e6, 3)) - claim.micros, claim.day),
            )
            if usd * 1e6 > claim.micros:
                print(f"[cook] an analysis cost more than its provider promised: {usd:.4f} USD", flush=True)


def never_started(error):
    """True only when the provider surely did no work, so nothing was used and nothing is owed."""
    if isinstance(error, httpx.HTTPStatusError):
        return error.response.status_code == 429
    return isinstance(error, (video_ai.NotStarted, httpx.ConnectError, httpx.ConnectTimeout))


# ---------- copies held by a provider ----------


class Uploads:
    """The provider calls this with a copy's name before it starts sending that copy."""

    def __init__(self, ai):
        self.ai, self.names = ai, []

    def __call__(self, remote):
        with transaction(SERVER) as db:
            db.sql("insert into cook_uploads values (?,?,?,0)", (remote, self.ai.name, now()))
        self.names.append(remote)

    def clear(self):
        for remote in self.names:
            remove(self.ai, remote, 3)


def remove(ai, remote, tries):
    for n in range(tries):
        if n:
            time.sleep(PAUSE * n)
        try:
            gone = ai.delete(remote) is True
        except Exception:  # noqa: BLE001 - whatever went wrong, the copy may still be there.
            gone = False
        if gone:
            break
    with transaction(SERVER) as db:
        if gone:
            db.sql("delete from cook_uploads where remote=? and provider=?", (remote, ai.name))
        else:
            db.sql("update cook_uploads set attempts=attempts+? where remote=? and provider=?", (tries, remote, ai.name))
            print(f"[cook] a video copy is not deleted yet: provider={ai.name}", flush=True)


def sweep():
    """Try again to delete copies whose analysis is long over."""
    with transaction(SERVER) as db:
        rows = db.rows("select * from cook_uploads where created<? order by created", (now() - LOST,))
    for name in {r["provider"] for r in rows}:
        try:
            ai = video_ai.load(name)
        except LookupError:
            print(f"[cook] can't delete video copies: provider={name} is not set up", flush=True)
            continue
        try:
            for r in rows:
                if r["provider"] != name:
                    continue
                if ai.expires and r["created"] < now() - ai.expires - 3600:
                    with transaction(SERVER) as db:  # The company deleted it by its own rule.
                        db.sql("delete from cook_uploads where remote=? and provider=?", (r["remote"], name))
                else:
                    remove(ai, r["remote"], 1)
        finally:
            if hasattr(ai, "close"):
                ai.close()


def start_sweeping(every=600):
    """Sweep at start and every ten minutes after. Returns the function that stops it."""
    if store.LOCAL:
        sweep()
        return lambda: None
    stop = Event()

    def work():
        while True:
            try:
                sweep()
            except Exception as e:  # noqa: BLE001 - the diary must keep working without it.
                print(f"[cook] clean-up failed, will retry: {type(e).__name__}", flush=True)
            if stop.wait(every):
                return

    Thread(target=work, name="cook-clean-up", daemon=True).start()
    return stop.set
