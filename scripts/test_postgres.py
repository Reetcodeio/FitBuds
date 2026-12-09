"""Exercise repeatable migrations and owner isolation on an expendable local PG database."""

import os
from unittest.mock import patch
from uuid import uuid4

import psycopg
from psycopg.errors import InsufficientPrivilege

from api import db
from api.food import CAT, ROOT


def main():
    url = os.environ["TEST_DATABASE_URL"]
    if not url.startswith(
        ("postgresql://postgres@127.0.0.1:", "postgresql://postgres@localhost:")
    ):
        raise ValueError("Use a disposable local database")
    with psycopg.connect(url, autocommit=True) as con:
        if con.execute("select to_regnamespace('tracker')").fetchone()[0]:
            raise ValueError("Expected a fresh database")
        con.execute(
            "create role authenticated;create role anon;create schema storage;create table storage.buckets(id text primary key,name text,public bool)"
        )
        migration = (ROOT / "supabase/migrations/0001_tracker.sql").read_text()
        con.execute(migration)
        con.execute(migration)
    a, b = str(uuid4()), str(uuid4())
    with patch.object(db, "LOCAL", False), patch.dict(os.environ, DATABASE_URL=url):
        with db.transaction() as t:
            db.seed(t)
            db.seed(t)
        with db.transaction(a) as t:
            t.sql("insert into profiles values (?, '{}')", (a,))
            assert t.one("select count(*) as n from foods where kind='dish'")["n"] == len(CAT)
            t.sql(
                "insert into fingerprints values (?, 's','roti','v',?)",
                (a, "[" + ",".join(["0"] * 128) + "]"),
            )
        with db.transaction(b) as t:
            assert not t.rows("select * from profiles") and not t.rows(
                "select * from fingerprints"
            )
            assert not t.sql("delete from profiles where user_id=?", (a,)).rowcount
        try:
            with db.transaction(b) as t:
                t.sql("insert into profiles values (?, '{}')", (a,))
        except InsufficientPrivilege:
            pass
        else:
            raise AssertionError("Cross-owner write passed")
        with db.transaction(a) as t:
            t.sql("delete from profiles where user_id=?", (a,))
            assert not t.rows("select * from fingerprints")
    print(
        "PASS PostgreSQL + pgvector: migration twice, seed twice, catalog coverage, private vectors, RLS reads/writes/deletes, cascade."
    )


if __name__ == "__main__":
    main()
