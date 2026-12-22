"""Voice-with-AI limits on a real, expendable PostgreSQL: migration, privacy between accounts and races.

    TEST_DATABASE_URL=postgresql://postgres@127.0.0.1:5432/empty_database python -m scripts.test_postgres_voice
"""

import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import psycopg
from fastapi import HTTPException
from psycopg.errors import CheckViolation, InsufficientPrivilege

from api import db, voice_guard
from api.food import ROOT
from api.voice_ai import NOTICE

FILES = ("0001_tracker", "0002_water_additions", "0003_addons", "0004_cook_video", "0005_voice_ai")
TABLES = ("voice_days", "voice_requests", "voice_spend")
PROFILE = {"body": {"age": 30}, "voice_consent": {"version": NOTICE["version"]}}


def refused(kind, work):
    try:
        work()
    except kind as e:
        return getattr(e, "status_code", True)
    raise AssertionError("It was not refused")


def main():
    url = os.environ["TEST_DATABASE_URL"]
    if not url.startswith(("postgresql://postgres@127.0.0.1:", "postgresql://postgres@localhost:")):
        raise ValueError("Use a disposable local database")
    with psycopg.connect(url, autocommit=True) as con:
        if con.execute("select to_regnamespace('tracker')").fetchone()[0]:
            raise ValueError("Expected a fresh database")
        for role in ("authenticated", "anon"):
            if not con.execute("select 1 from pg_roles where rolname=%s", (role,)).fetchone():
                con.execute(f"create role {role}")
        con.execute("create schema storage;create table storage.buckets(id text primary key,name text,public bool)")
        for name in (*FILES, FILES[-1]):
            con.execute((ROOT / f"supabase/migrations/{name}.sql").read_text())
        for table in TABLES:
            for role in ("anon", "authenticated"):
                for right in ("select", "insert", "update", "delete"):
                    assert not con.execute(f"select has_table_privilege('{role}','tracker.{table}','{right}')").fetchone()[0]
            assert con.execute("select relrowsecurity from pg_class where oid=%s::regclass", (f"tracker.{table}",)).fetchone()[0]

    def account():
        uid = str(uuid4())
        with db.transaction(uid) as t:
            t.sql("insert into profiles values (?,?)", (uid, db.dump(PROFILE)))
        return uid

    def reserve(uid, key=None, kind="read", seconds=0, usd=0.10):
        with db.transaction(uid) as t:
            return voice_guard.reserve((t, uid, PROFILE), key or uuid4(), kind, "mark", usd, seconds)

    def together(jobs):
        start = Barrier(len(jobs))

        def go(job):
            start.wait()
            try:
                return job() and 200
            except HTTPException as e:
                return e.status_code

        with ThreadPoolExecutor(len(jobs)) as pool:
            return sorted(pool.map(go, jobs))

    with (
        patch.object(db, "LOCAL", False),
        patch.dict(os.environ, DATABASE_URL=url),
        patch.multiple(voice_guard, CLIPS=2, SECONDS=60, READS=3, BUDGET=1),
    ):
        # One account, no lock around it: exactly three readings get through.
        a = account()
        assert together([lambda: reserve(a)] * 12) == [200] * 3 + [429] * 9
        b = account()
        reserve(b, kind="hear", seconds=50)
        assert refused(HTTPException, lambda: reserve(b, kind="hear", seconds=11)) == 429
        # The whole app: four of ten 10-cent holds are taken, so six more fit.
        people = [account() for _ in range(12)]
        assert together([lambda u=u: reserve(u) for u in people]) == [200] * 6 + [503] * 6
        with db.transaction(a) as t:
            assert t.one("select micros from voice_spend")["micros"] == 1_000_000
            assert len(t.rows("select * from voice_days")) == 1, "another account's count is visible"
        # A finished answer belongs to its owner, and a save must match it.
        c, key = account(), uuid4()
        with patch.object(voice_guard, "BUDGET", 2):
            claim = reserve(c, key)
        voice_guard.finish(c, key, claim, {"items": [{"options": [{"id": "rice"}]}]}, 0.03)
        with db.transaction() as t:
            t.sql("update voice_requests set digest=? where id=?", (voice_guard.digest("rice"), str(key)))
            assert t.one("select micros from voice_spend")["micros"] == 1_030_000
        entry = SimpleNamespace(food_id="rice", id=uuid4())
        with db.transaction(c) as t:
            voice_guard.reviewed((t, c, {}), key, "rice", [entry])
            assert refused(HTTPException, lambda: voice_guard.reviewed((t, c, {}), key, "15 g rice", [entry])) == 409
            voice_guard.saved((t, c, {}), key)
        with db.transaction(a) as t:
            assert refused(HTTPException, lambda: voice_guard.reviewed((t, c, {}), key, "rice", [entry])) == 409
            assert not t.sql("update voice_requests set data='{}' where user_id=?", (c,)).rowcount

        def cross():
            with db.transaction(a) as t:
                t.sql("insert into voice_days values (?,'2026-01-01',0,0,0)", (c,))

        def below():
            with db.transaction(a) as t:
                t.sql("update voice_spend set micros=-1")

        refused(InsufficientPrivilege, cross), refused(CheckViolation, below)
        with patch.object(voice_guard, "now", return_value=voice_guard.now() + voice_guard.KEEP + 1):
            voice_guard.tidy()
        with db.transaction() as t:
            assert not t.rows("select * from voice_requests")
            t.sql("delete from profiles where user_id=?", (c,))
            assert not t.rows("select 1 from voice_days where user_id=?", (c,))
    print("PASS PostgreSQL: migration twice, closed to public roles, 12 calls at once against both limits, private answers, matched saves, clean-up, cascade.")


if __name__ == "__main__":
    main()
