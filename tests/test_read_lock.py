"""Hosted reads don't queue behind an account's other requests; writes still run one at a time."""
import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException

from api import main
from api.db import dump

UID = "account"


class FakeDb:
    """Answers context()'s own queries and records them in order."""

    def __init__(self, profile=True, deleting=False):
        self.profile, self.deleting, self.asked = profile, deleting, []

    def sql(self, query, args=()):
        self.asked.append(query)
        if query.startswith("insert into profiles"):
            self.profile = True

    def one(self, query, args=()):
        self.asked.append(query)
        if "deletion_requests" in query:
            return {"user_id": UID} if self.deleting else None
        return {"data": dump({"diet": "Jain"})} if self.profile else None

    def used(self, text):
        return any(text in q for q in self.asked)


class ReadLockTest(unittest.TestCase):
    def open(self, method, path="/v1/foods/search", **state):
        fake = FakeDb(**state)

        @contextmanager
        def transaction(user=None):
            yield fake

        request = SimpleNamespace(method=method, url=SimpleNamespace(path=path))
        with (
            patch.object(main.store, "LOCAL", False),
            patch.object(main, "transaction", transaction),
        ):
            opened = main.context(request, UID)
            try:
                return fake, next(opened)
            finally:
                opened.close()

    def test_a_read_takes_no_lock_and_writes_nothing(self):
        fake, (_, uid, profile) = self.open("GET")
        self.assertEqual((uid, profile["diet"]), (UID, "Jain"))
        for text in ("advisory", "for update", "insert"):
            self.assertFalse(fake.used(text), fake.asked)

    def test_a_write_still_waits_its_turn(self):
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            with self.subTest(method=method):
                fake, _ = self.open(method, "/v1/diary")
                self.assertIn("advisory", fake.asked[0])
                self.assertTrue(fake.used("for update"))

    def test_the_first_read_of_a_new_account_creates_its_profile_under_the_lock(self):
        fake, (_, _, profile) = self.open("GET", profile=False)
        self.assertEqual(profile["diet"], "Jain")
        lock = next(i for i, q in enumerate(fake.asked) if "advisory" in q)
        insert = next(i for i, q in enumerate(fake.asked) if q.startswith("insert"))
        self.assertLess(lock, insert)

    def test_an_account_being_deleted_is_refused_for_reads_too(self):
        for profile in (True, False):
            with self.subTest(profile=profile), self.assertRaises(HTTPException) as raised:
                self.open("GET", profile=profile, deleting=True)
            self.assertEqual(raised.exception.status_code, 410)


if __name__ == "__main__":
    unittest.main()
