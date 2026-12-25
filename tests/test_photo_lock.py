"""Reading a photo can take most of a minute. Nothing else may wait on the database meanwhile."""
import io
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from PIL import Image

from api import db, main, photo_scan, recognition
from api.tracker import app

# Bundled with the repo, so this lookup needs no network.
SAMPLE_CODE = "3017620422003"
READERS = {"/v1/recognize": "observations", "/v1/scanner/barcode-photo": "read_barcodes"}
ANSWERS = {"observations": ([], [], "unavailable"), "read_barcodes": []}


def photo():
    out = io.BytesIO()
    Image.new("RGB", (120, 90), (120, 90, 60)).save(out, "JPEG")
    return {"photo": ("p.jpg", out.getvalue(), "image/jpeg")}


class PhotoLockTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        store = patch.object(db, "DB_PATH", folder.name + "/db")
        store.start()
        self.addCleanup(store.stop)
        main.buckets.clear()
        self.addCleanup(main.buckets.clear)
        self.client = TestClient(app, raise_server_exceptions=False)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        token = self.client.post("/v1/dev/session").json()["access_token"]
        self.auth = {"Authorization": "Bearer " + token}

    def test_a_barcode_lookup_and_today_answer_while_a_photo_is_being_read(self):
        for path, reader in READERS.items():
            with self.subTest(path=path):
                self.check_others_answer(path, reader, ANSWERS[reader])

    def check_others_answer(self, path, reader, answer):
        started, finish, sent = threading.Event(), threading.Event(), []

        def slow(_blob):
            started.set()
            finish.wait(30)
            return answer

        def send():
            sent.append(self.client.post(path, headers=self.auth, files=photo()))

        with patch.object(photo_scan, reader, slow):
            upload = threading.Thread(target=send)
            upload.start()
            try:
                self.assertTrue(started.wait(10))
                began = time.monotonic()
                code = self.client.get("/v1/foods/barcode/" + SAMPLE_CODE, headers=self.auth)
                today = self.client.get("/v1/today?date=2026-12-23", headers=self.auth)
                took = time.monotonic() - began
            finally:
                finish.set()
                upload.join(30)
        self.assertEqual((code.status_code, today.status_code), (200, 200))
        self.assertLess(took, 5)
        self.assertEqual(sent[0].status_code, 200, sent[0].text)

    def test_a_photo_still_needs_a_signed_in_person(self):
        for path, reader in READERS.items():
            with self.subTest(path=path), patch.object(photo_scan, reader) as read:
                self.assertEqual(self.client.post(path, files=photo()).status_code, 401)
                read.assert_not_called()

    def test_photos_are_still_limited_to_thirty_a_minute(self):
        for path, reader in READERS.items():
            with self.subTest(path=path), patch.object(photo_scan, reader, return_value=ANSWERS[reader]) as read:
                codes = [self.client.post(path, headers=self.auth, files=photo()).status_code for _ in range(31)]
                self.assertEqual((codes[:30], codes[30]), ([200] * 30, 429))
                self.assertEqual(read.call_count, 30)


class HostedPhotoTest(unittest.TestCase):
    """The same rule for the hosted path, checked with a stand-in database."""

    def read(self, deleting=False):
        state = {"open": 0, "read_while_open": None}

        class Fake:
            def sql(self, query, args=()):
                return None

            def one(self, query, args=()):
                if "deletion_requests" in query:
                    return {"user_id": "a"} if deleting else None
                return {"data": "{}"}

        @contextmanager
        def transaction(user=None):
            state["open"] += 1
            try:
                yield Fake()
            finally:
                state["open"] -= 1

        def reader(_blob):
            state["read_while_open"] = state["open"] > 0
            return []

        data = photo()["photo"]
        upload = SimpleNamespace(content_type=data[2], file=io.BytesIO(data[1]))
        request = SimpleNamespace(method="POST", url=SimpleNamespace(path="/v1/scanner/barcode-photo"))
        with (
            patch.object(main.store, "LOCAL", False),
            patch.object(main, "transaction", transaction),
            patch.object(photo_scan, "read_barcodes", reader),
        ):
            try:
                recognition.barcode_photo(request, uid="hosted-photo", photo=upload)
            except HTTPException as e:
                state["status"] = e.status_code
        return state

    def test_no_transaction_is_open_while_the_photo_is_read(self):
        self.assertIs(self.read()["read_while_open"], False)

    def test_an_account_being_deleted_is_refused_before_its_photo_is_read(self):
        state = self.read(deleting=True)
        self.assertEqual((state["status"], state["read_while_open"]), (410, None))


if __name__ == "__main__":
    unittest.main()
