"""Cooking-video limits on a real, expendable PostgreSQL: migrations, privacy between accounts and races.

    TEST_DATABASE_URL=postgresql://postgres@127.0.0.1:5432/empty_database python -m scripts.test_postgres_cook
"""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

import psycopg
from fastapi import HTTPException
from psycopg.errors import CheckViolation, InsufficientPrivilege, LockNotAvailable

from api import cook_guard, db
from api.food import ROOT

FILES = ("0001_tracker", "0002_water_additions", "0003_addons", "0004_cook_video")
PROFILE = {"body": {"age": 30}, "cook_consent": {"version": "v"}}


class AI:
    name, model, max_clips, paid, expires, demo = "made-up", "m", 6, True, None, False
    notice = {"version": "v"}

    def ceiling(self, seconds, clips):
        return 0.10

    def delete(self, remote):
        return True


def refused(code, work):
    try:
        work()
    except HTTPException as e:
        return e.status_code == code
    return False


TABLES = ("cook_days", "cook_analyses", "cook_spend", "cook_uploads")


def closed_to_the_public(con):
    """Supabase's own roles, which anyone's app key can use, reach none of it."""
    for role in ("anon", "authenticated"):
        for table in TABLES:
            for right in ("select", "insert", "update", "delete"):
                query = f"select has_table_privilege('{role}','tracker.{table}','{right}')"
                assert not con.execute(query).fetchone()[0], (role, table, right)
    for table in TABLES:
        assert con.execute("select relrowsecurity from pg_class where oid=%s::regclass", (f"tracker.{table}",)).fetchone()[0]


def waits_only_briefly(url):
    """A diary change that hangs must make the migration stop, not queue everyone behind it."""
    fresh = "drop table tracker.cook_days,tracker.cook_analyses,tracker.cook_spend,tracker.cook_uploads"
    sql = (ROOT / "supabase/migrations/0004_cook_video.sql").read_text()
    with psycopg.connect(url, autocommit=True) as con, psycopg.connect(url) as busy:
        con.execute(fresh)
        busy.execute("lock table tracker.profiles in row exclusive mode")
        try:
            con.execute(sql.replace("'5s'", "'200ms'"))
        except LockNotAvailable:
            con.execute("rollback")
        else:
            raise AssertionError("The migration did not wait for the diary at all")
        left = con.execute("select count(*) from pg_tables where schemaname='tracker' and tablename like 'cook\\_%'")
        assert not left.fetchone()[0], "a stopped migration left something behind"
        busy.rollback()
        con.execute(sql)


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
        for _ in range(2):
            for name in FILES:
                con.execute((ROOT / f"supabase/migrations/{name}.sql").read_text())
        closed_to_the_public(con)
        waits_only_briefly(url)
    ai = AI()

    def account():
        uid = str(uuid4())
        with db.transaction(uid) as t:
            t.sql("insert into profiles values (?,?)", (uid, db.dump(PROFILE)))
        return uid

    def reserve(uid, key=None, seconds=60):
        with db.transaction(uid) as t:
            return cook_guard.reserve((t, uid, PROFILE), key or uuid4(), seconds, 1, ai)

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

    with patch.object(db, "LOCAL", False), patch.dict(os.environ, DATABASE_URL=url):
        # One account, many requests at once and no lock around them: exactly three get through.
        a = account()
        assert together([lambda: reserve(a)] * 12) == [200] * 3 + [429] * 9
        # Minutes run out before analyses do, on the exact second.
        b = account()
        reserve(b, seconds=400)
        assert refused(429, lambda: reserve(b, seconds=201))
        reserve(b, seconds=200)
        # The whole app: five of the ten 10-cent holds are taken, so five more fit and no others.
        people = [account() for _ in range(12)]
        assert together([lambda u=u: reserve(u) for u in people]) == [200] * 5 + [503] * 7
        with db.transaction(a) as t:
            assert t.one("select micros from cook_spend")["micros"] == 1_000_000
            # Someone refused for money keeps their own allowance.
            assert len(t.rows("select * from cook_days")) == 1, "another account's count is visible"
        with db.transaction() as t:
            used = {r["user_id"] for r in t.rows("select user_id from cook_days")}
            assert len(used & set(people)) == 5
        # Finishing settles the hold and stores the answer for its owner alone.
        c, key = account(), uuid4()
        with patch.object(cook_guard, "BUDGET", 2):
            claim = reserve(c, key)
        cook_guard.finish(c, key, claim, {"dish_name": "Dal"}, 0.03)
        with db.transaction(c) as t:
            assert t.one("select micros from cook_spend")["micros"] == 1_030_000
            assert cook_guard.earlier(t, c, key) == {"dish_name": "Dal"}
        with db.transaction(a) as t:
            assert cook_guard.find(t, c, key) is None, "another account's answer is visible"
            assert not t.sql("update cook_analyses set data='{}' where user_id=?", (c,)).rowcount
        try:
            with db.transaction(a) as t:
                t.sql("insert into cook_days values (?,'2026-01-01',0,0)", (c,))
        except InsufficientPrivilege:
            pass
        else:
            raise AssertionError("Cross-owner write passed")
        # The database itself refuses to hand money back below zero.
        try:
            with db.transaction(a) as t:
                t.sql("update cook_spend set micros=-1")
        except CheckViolation:
            pass
        else:
            raise AssertionError("The day's total went below zero")
        # Copies are listed and removed by the server, not by an account.
        copies = cook_guard.Uploads(ai)
        copies("copy-1")
        with db.transaction() as t:
            assert [r["remote"] for r in t.rows("select * from cook_uploads")] == ["copy-1"]
        copies.clear()
        with db.transaction() as t:
            assert not t.rows("select * from cook_uploads")
            t.sql("insert into cook_uploads values ('old','made-up',?,0)", (cook_guard.now() - cook_guard.LOST - 1,))
        with patch.object(cook_guard.video_ai, "load", return_value=ai):
            cook_guard.sweep()
        # Withdrawing keeps the count; deleting the account removes everything but the app's total.
        with db.transaction(c) as t:
            cook_guard.withdraw(t, c, PROFILE)
            assert "cook_consent" not in json.loads(t.one("select data from profiles")["data"])
            assert t.one("select analyses from cook_days")["analyses"] == 1
            t.sql("delete from profiles where user_id=?", (c,))
        with db.transaction() as t:
            assert not t.rows("select * from cook_uploads")
            assert not t.rows("select 1 from cook_days where user_id=?", (c,))
            assert t.one("select micros from cook_spend")["micros"] == 1_030_000
    print(
        "PASS PostgreSQL: migrations twice, closed to public roles, stops instead of blocking the diary, 12 requests at once against the account limit and against the"
        " app's money, private counts and answers, copy list, withdrawal, cascade."
    )


if __name__ == "__main__":
    main()
