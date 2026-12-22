"""Small real MP4 files, plain settings and a signed-in, consenting adult, for the cook tests."""

import os
import struct
import time
from unittest.mock import patch
from uuid import uuid4

from api import cook_guard

BODY = {"age": 30, "sex": "male", "height": 175, "weight": 80, "activity": "moderate", "goal": "maintain"}


def box(kind, *parts):
    data = b"".join(parts)
    return struct.pack(">I4s", 8 + len(data), kind) + data


def times(kind, seconds, scale=1000):
    return box(kind, struct.pack(">IIIII", 0, 0, 0, scale, round(seconds * scale)), bytes(80))


def track(handler, seconds, header=None, edits=None):
    """header: what the track claims. seconds: what its list of frames adds up to."""
    frames = box(b"stts", struct.pack(">IIII", 0, 1, round(seconds * 10), 100))
    return box(
        b"trak",
        b"" if edits is None else box(b"edts", box(b"elst", struct.pack(">IIIII", 0, 1, round(edits * 1000), 0, 65536))),
        box(
            b"mdia",
            times(b"mdhd", seconds if header is None else header),
            box(b"hdlr", bytes(8), handler, bytes(13)),
            box(b"minf", box(b"stbl", frames)),
        ),
    )


def mp4(seconds=12, claims=None, tracks=None, extra=b"", tag=b"clip"):
    """tag: bytes that make one clip different from another."""
    claims = seconds if claims is None else claims
    tracks = tracks or [track(b"vide", seconds, claims), track(b"soun", seconds, claims)]
    return (
        box(b"ftyp", b"isom", bytes(4)) + box(b"mdat", tag) + box(b"moov", times(b"mvhd", claims), *tracks, extra)
    )


def allow(client, headers=None, age=30):
    """An adult who has agreed to send cooking videos."""
    client.put("/v1/profile", json={"body": {**BODY, "age": age}}, headers=headers)
    notice = client.get("/v1/cook/status", headers=headers).json()["notice"]
    return client.put("/v1/cook/consent", json={"version": notice["version"]}, headers=headers)


def plain_settings():
    """The defaults, whatever keys and limits the shell that runs the tests has set."""
    kept = {k: v for k, v in os.environ.items() if not k.startswith(("GEMINI_", "VIDEO_AI_", "COOK_"))}
    return (
        patch.dict(os.environ, kept | {"VIDEO_AI_PROVIDER": "sample"}, clear=True),
        patch.multiple(cook_guard, ANALYSES=3, SECONDS=600, BUDGET=1),
    )


def until(happened, seconds=10):
    """Wait for another thread. Fails instead of waiting for ever."""
    end = time.monotonic() + seconds
    while not happened():
        if time.monotonic() > end:
            raise AssertionError("It never happened")
        time.sleep(0.01)


def path():
    return f"/v1/cook/analyze?id={uuid4()}"
