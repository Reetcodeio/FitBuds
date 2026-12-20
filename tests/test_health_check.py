"""/health-check answers GET and HEAD for load balancers and uptime monitors."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from api import db
from api.tracker import app


def sent_by_app(method, path):
    """Status, headers and body exactly as the app sends them.

    Test clients and servers drop a HEAD body before anyone reads it, so only this shows
    whether the app itself sent one."""
    sent = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [(b"host", b"testserver")],
        "client": ("127.0.0.1", 50000),
        "server": ("testserver", 80),
    }
    asyncio.run(app(scope, receive, send))
    start = next(m for m in sent if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return start["status"], {k.decode(): v.decode() for k, v in start["headers"]}, body


class HealthCheckTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(db, "DB_PATH", str(Path(tmp.name) / "test.sqlite3")))
        self.c = self.enterContext(TestClient(app))

    def test_get_returns_ok(self):
        r = self.c.get("/health-check")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json(), {"ok": True})

    def test_head_returns_200_without_a_body(self):
        r = self.c.head("/health-check")
        self.assertEqual((r.status_code, r.content), (200, b""))
        status, headers, body = sent_by_app("HEAD", "/health-check")
        self.assertEqual((status, body), (200, b""))
        # The same headers as GET, so Content-Length still states GET's length, as HTTP asks.
        _, get_headers, get_body = sent_by_app("GET", "/health-check")
        self.assertEqual(headers, get_headers)
        self.assertEqual(int(headers["content-length"]), len(get_body))

    def test_health_is_unchanged(self):
        r = self.c.get("/health")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(set(r.json()), {"ok", "auth", "mode"})
        self.assertIs(r.json()["ok"], True)


if __name__ == "__main__":
    unittest.main()
