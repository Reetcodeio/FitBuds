"""/v1/today: Today's profile, diary and weights in one request."""
import tempfile
import unittest
import uuid
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from api import db, main
from api.main import buckets
from api.tracker import app

DAY = "2026-12-20"


class TodayTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(db, "DB_PATH", str(Path(tmp.name) / "test.sqlite3")))
        buckets.clear()
        self.c = self.enterContext(TestClient(app))
        token = self.c.post("/v1/dev/session").json()["access_token"]
        self.c.headers["Authorization"] = "Bearer " + token

    def test_returns_what_the_three_requests_return(self):
        food = self.c.get("/v1/foods/search", params={"q": "dal"}).json()[0]["id"]
        entry = {"id": str(uuid.uuid4()), "date": DAY, "meal": "lunch", "food_id": food,
                 "grams": 150, "source": "search"}
        self.assertEqual(self.c.post("/v1/diary", json=entry).status_code, 200)
        other_day = dict(entry, id=str(uuid.uuid4()), date="2026-12-19")
        self.assertEqual(self.c.post("/v1/diary", json=other_day).status_code, 200)
        for day, kg in ((DAY, 72.5), ("2026-12-19", 72.8)):
            self.assertEqual(self.c.put("/v1/weights", json={"date": day, "kg": kg}).status_code, 200)
        today = self.c.get("/v1/today", params={"date": DAY})
        self.assertEqual(today.status_code, 200, today.text)
        self.assertEqual(today.json(), {
            "profile": self.c.get("/v1/profile").json(),
            "diary": self.c.get("/v1/diary", params={"date": DAY}).json(),
            "weights": self.c.get("/v1/weights").json(),
        })
        # Only the asked-for day's diary, and the whole weight log, newest first.
        self.assertEqual([e["id"] for e in today.json()["diary"]["entries"]], [entry["id"]])
        self.assertEqual([w["date"] for w in today.json()["weights"]], [DAY, "2026-12-19"])

    def test_one_request_context_instead_of_three(self):
        opened = []
        real = main.transaction

        @contextmanager
        def counted(user=None):
            opened.append(user)
            with real(user) as conn:
                yield conn

        with patch.object(main, "transaction", counted):
            self.assertEqual(self.c.get("/v1/today", params={"date": DAY}).status_code, 200)
            self.assertEqual(len(opened), 1)
            for path in ("/v1/profile", "/v1/diary?date=" + DAY, "/v1/weights"):
                self.assertEqual(self.c.get(path).status_code, 200)
            self.assertEqual(len(opened), 4)

    def test_sign_in_and_date_checks_match_the_diary(self):
        for params in ({"date": "1899-12-31"}, {"date": "2026-02-30"}, {}):
            with self.subTest(params=params):
                self.assertEqual(self.c.get("/v1/today", params=params).status_code,
                                 self.c.get("/v1/diary", params=params).status_code)
                self.assertEqual(self.c.get("/v1/today", params=params).status_code, 422)
        del self.c.headers["Authorization"]
        self.assertEqual(self.c.get("/v1/today", params={"date": DAY}).status_code, 401)


if __name__ == "__main__":
    unittest.main()
