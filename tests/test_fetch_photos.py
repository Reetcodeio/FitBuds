"""The photo fetcher keeps only proven photos, resumes, and never hides one it cannot get."""

import base64
import csv
import hashlib
import io
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from PIL import Image

from ml import fetch_photos, unseen_holdout
from ml.photo_pairs import read_csv
from ml.sources import nutrition5k

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/datasets"


def photo_bytes(seed, kind="JPEG"):
    im = Image.effect_noise((160, 120), 40 + seed).convert("RGB")
    buf = io.BytesIO()
    im.save(buf, kind)
    return buf.getvalue()


class Host(BaseHTTPRequestHandler):
    """Both photo hosts in one: ranges, ETags, a bucket listing, and faults on request."""

    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def reply(self, status, body=b"", **headers):
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k.replace("_", "-"), v)
        self.send_header("Content-Length", str(headers.pop("length", len(body))))
        self.end_headers()
        if self.command == "GET":
            self.wfile.write(body)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        s = self.server
        url = urlparse(self.path)
        with s.lock:
            s.log.append((self.command, url.path, self.headers.get("Range")))
        if url.path == "/listing":
            return self.listing(parse_qs(url.query))
        fault = s.faults.get(url.path, [])
        now = fault.pop(0) if fault else None
        if isinstance(now, int):
            return self.reply(now)
        data = s.files.get(url.path)
        if data is None:
            return self.reply(404)
        etag = f'"{s.etags.get(url.path) or hashlib.md5(data).hexdigest()}"'
        start = 0
        if self.headers.get("Range"):
            start = int(self.headers["Range"].removeprefix("bytes=").rstrip("-"))
            if start >= len(data):
                return self.reply(416)
        body, status, extra = data[start:], 200, {}
        if start:
            status = 206
            extra["Content_Range"] = f"bytes {start}-{len(data) - 1}/{len(data)}"
        if now == "cut" and self.command == "GET":
            self.send_response(status)
            self.send_header("ETag", etag)
            for k, v in extra.items():
                self.send_header(k.replace("_", "-"), v)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body[: len(body) // 2])
            self.close_connection = True
            return None
        return self.reply(status, body, ETag=etag, **extra)

    def listing(self, query):
        """One object per page, as the real listing does with its pages."""
        items = self.server.objects
        at = int(query.get("pageToken", ["0"])[0])
        page = {"items": items[at : at + 1]}
        if at + 1 < len(items):
            page["nextPageToken"] = str(at + 1)
        self.reply(200, json.dumps(page).encode())


@pytest.fixture
def host(monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Host)
    server.files, server.faults, server.etags = {}, {}, {}
    server.log, server.objects, server.lock = [], [], threading.Lock()
    base = f"http://127.0.0.1:{server.server_port}"
    server.base = base
    monkeypatch.setattr(fetch_photos, "OPENIMAGES", base + "/oi")
    monkeypatch.setattr(nutrition5k, "BUCKET", base + "/n5k")
    monkeypatch.setattr(fetch_photos, "PAUSE", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def world(host, tmp_path):
    """One holdout photo and one training photo per source, on the fake hosts."""
    dish = "/n5k/imagery/realsense_overhead/{}/rgb.png"
    host.files = {
        "/oi/test/h1.jpg": photo_bytes(1),
        "/oi/train/t1.jpg": photo_bytes(2),
        dish.format("dish_h"): photo_bytes(3, "PNG"),
        dish.format("dish_t"): photo_bytes(4, "PNG"),
    }
    overhead = {
        d: {
            "bytes": len(host.files[dish.format(d)]),
            "md5": hashlib.md5(host.files[dish.format(d)]).hexdigest(),
        }
        for d in ("dish_h", "dish_t")
    }
    held = [
        {"source": "openimages", "image_ref": "h1", "split": "test"},
        {"source": "nutrition5k", "image_ref": "dish_h", "split": "test"},
    ]
    chosen = [
        {"source": "nutrition5k", "image_ref": "dish_t", "split": "train"},
        {"source": "openimages", "image_ref": "t1", "split": "train"},
    ]
    photos = fetch_photos.photo_list(held, chosen, overhead)
    return host, photos, tmp_path / "near-dup"


def gets(host):
    return [(path, rng) for cmd, path, rng in host.log if cmd == "GET"]


def test_the_real_list_covers_the_holdout_and_selection_and_every_dish_has_a_photo():
    held, chosen = read_csv(unseen_holdout.HOLDOUT), read_csv(unseen_holdout.SELECTION)
    overhead = nutrition5k.overhead_photos()
    photos = fetch_photos.photo_list(held, chosen, overhead)
    assert len(photos) == len(held) + len(chosen)
    assert len({p.path for p in photos}) == len(photos)
    assert all(p.md5 and p.bytes for p in photos if p.source == "nutrition5k")
    assert len(overhead) == 3490 and sum(v["bytes"] for v in overhead.values()) == 1454144607
    # The list that failed on the Mac: v1 asks for dishes that have no overhead photo.
    with pytest.raises(ValueError, match="186 Nutrition5k dishes have no overhead photo"):
        fetch_photos.photo_list(read_csv(DATA / "holdout-v1.csv"), chosen, overhead)
    with pytest.raises(ValueError, match="listed twice"):
        fetch_photos.photo_list(held, [*chosen, held[0]], overhead)


def test_fetch_verifies_records_and_skips(world):
    host, photos, root = world
    assert fetch_photos.fetch(photos, root, 2) == 0
    ledger = {r["path"]: r for r in read_csv(root / "verified.csv")}
    assert set(ledger) == {p.path for p in photos}
    for p in photos:
        data = (root / p.path).read_bytes()
        assert ledger[p.path]["sha256"] == hashlib.sha256(data).hexdigest()
        assert ledger[p.path]["md5"] == hashlib.md5(data).hexdigest()
    assert fetch_photos.verify(photos, root, 2) == 0
    host.log.clear()
    assert fetch_photos.fetch(photos, root, 2) == 0
    assert host.log == [] and not list(root.rglob("*.part"))


def test_an_interrupted_download_resumes_where_it_stopped(world):
    host, photos, root = world
    path = "/oi/train/t1.jpg"
    half = len(host.files[path]) // 2
    host.faults[path] = ["cut"]
    assert fetch_photos.fetch(photos, root, 1) == 0
    assert [rng for p, rng in gets(host) if p == path] == [None, f"bytes={half}-"]
    assert (root / "train/openimages/t1.jpg").read_bytes() == host.files[path]


def test_a_part_left_by_an_earlier_run_is_resumed_or_restarted(world):
    host, photos, root = world
    data = host.files["/oi/train/t1.jpg"]
    part = root / "train/openimages/t1.jpg.part"
    part.parent.mkdir(parents=True)
    for left, ranges in (
        (data[:100], ["bytes=100-"]),  # a true start: carry on
        (b"x" * 100, ["bytes=100-", None]),  # not this photo: MD5 fails, start again
        (data, [f"bytes={len(data)}-"]),  # all of it was already there
        (data + b"x", [f"bytes={len(data) + 1}-", None]),  # too long: start again
    ):
        (root / "train/openimages/t1.jpg").unlink(missing_ok=True)
        part.write_bytes(left)
        host.log.clear()
        assert fetch_photos.fetch(photos, root, 1) == 0
        assert [rng for p, rng in gets(host) if p.endswith("t1.jpg")] == ranges
        assert (root / "train/openimages/t1.jpg").read_bytes() == data


def test_photos_from_an_earlier_tool_are_kept_after_the_same_checks(world):
    host, photos, root = world
    for p in photos:
        (root / p.path).parent.mkdir(parents=True, exist_ok=True)
    good = root / "holdout/openimages/h1.jpg"
    good.write_bytes(host.files["/oi/test/h1.jpg"])
    dish = root / "holdout/nutrition5k/dish_h.png"
    dish.write_bytes(host.files["/n5k/imagery/realsense_overhead/dish_h/rgb.png"])
    bad = root / "train/openimages/t1.jpg"
    bad.write_bytes(b"not the photo")
    assert fetch_photos.fetch(photos, root, 1) == 0
    assert sorted(p for p, _ in gets(host)) == [
        "/n5k/imagery/realsense_overhead/dish_t/rgb.png",
        "/oi/train/t1.jpg",
    ]
    assert bad.read_bytes() == host.files["/oi/train/t1.jpg"]
    assert fetch_photos.verify(photos, root, 1) == 0


@pytest.mark.parametrize("fault", ["md5", "listing", "empty"])
def test_a_photo_that_does_not_match_its_host_is_never_kept(world, fault, capsys):
    host, photos, root = world
    if fault == "md5":
        host.etags["/oi/train/t1.jpg"] = "0" * 32
    elif fault == "empty":
        host.files["/oi/train/t1.jpg"] = b""
    else:  # the bucket's file changed since the committed listing
        dish = "/n5k/imagery/realsense_overhead/dish_t/rgb.png"
        host.files[dish] = photo_bytes(9, "PNG")
    assert fetch_photos.fetch(photos, root, 1) == 1
    kept = {r["path"] for r in read_csv(root / "verified.csv")}
    assert len(kept) == 3 and not list(root.rglob("*.part"))
    assert '"failed": 1' in capsys.readouterr().out
    assert fetch_photos.verify(photos, root, 1) == 1


@pytest.mark.parametrize("body", [photo_bytes(2)[:-900], photo_bytes(2, "PNG"), b"<html>"])
def test_a_file_that_is_broken_at_the_host_is_reported_once_not_retried(world, body):
    host, photos, root = world
    host.files["/oi/train/t1.jpg"] = body  # its MD5 is right, so downloading again cannot help
    assert fetch_photos.fetch(photos, root, 1) == 1
    assert len([p for p, _ in gets(host) if p.endswith("t1.jpg")]) == 1
    (lost,) = read_csv(root / "unavailable.csv")
    assert (lost["image_ref"], lost["status"]) == ("t1", "undecodable")
    assert not (root / "train/openimages/t1.jpg").exists()


def test_missing_is_reported_without_retry_and_passing_errors_are_retried(world):
    host, photos, root = world
    del host.files["/oi/train/t1.jpg"]
    host.faults["/oi/test/h1.jpg"] = [503, 500, 429]
    assert fetch_photos.fetch(photos, root, 2) == 1
    asked = [p for p, _ in gets(host)]
    assert asked.count("/oi/train/t1.jpg") == 1 and asked.count("/oi/test/h1.jpg") == 4
    (lost,) = read_csv(root / "unavailable.csv")
    assert (lost["set"], lost["image_ref"], lost["status"]) == ("train", "t1", "404")
    # The photo comes back: the list of lost photos must not outlive the problem.
    host.files["/oi/train/t1.jpg"] = photo_bytes(2)
    assert fetch_photos.fetch(photos, root, 2) == 0
    assert not (root / "unavailable.csv").exists()


def test_estimate_adds_up_the_hosts_sizes_and_saves_no_photo(world, capsys):
    host, photos, root = world
    assert fetch_photos.estimate(photos, root, 2) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["bytes"] == sum(map(len, host.files.values())) and out["unavailable"] == 0
    assert gets(host) == [] and not list(root.rglob("*.jpg"))
    host.faults["/oi/train/t1.jpg"] = [404]
    assert fetch_photos.estimate(photos, root, 2) == 1
    assert json.loads(capsys.readouterr().out)["unavailable"] == 1


def test_a_dead_network_stops_the_run_instead_of_retrying_everything(
    world, monkeypatch, capsys
):
    host, photos, root = world
    host.shutdown()
    host.server_close()
    monkeypatch.setattr(fetch_photos, "STOP_AFTER", 2)
    monkeypatch.setattr(fetch_photos, "ATTEMPTS", 2)
    assert fetch_photos.fetch(photos, root, 1) == 1
    out = capsys.readouterr().out
    assert '"failed": 2' in out and '"not tried": 2' in out


def test_a_full_disk_is_noticed_before_downloading(world, monkeypatch, capsys):
    host, photos, root = world
    usage = type("U", (), {"free": 1000})
    monkeypatch.setattr(fetch_photos.shutil, "disk_usage", lambda _: usage)
    assert fetch_photos.fetch(photos, root, 1) == 1
    assert host.log == [] and "nothing done" in capsys.readouterr().out


def test_verify_finds_damage_and_gaps(world, capsys):
    _, photos, root = world
    fetch_photos.fetch(photos, root, 1)
    (root / photos[0].path).write_bytes(b"changed on disk")
    (root / photos[1].path).unlink()
    capsys.readouterr()
    assert fetch_photos.verify(photos, root, 1) == 1
    out = capsys.readouterr().out
    assert '"damaged": 1' in out and '"missing": 1' in out and "NOT complete" in out
    # fetch does not trust its own ledger either: it replaces both.
    assert fetch_photos.fetch(photos, root, 1) == 0
    assert '"fetched": 2, "kept": 2' in capsys.readouterr().out
    assert fetch_photos.verify(photos, root, 1) == 0


def test_only_lost_training_photos_can_be_recorded(tmp_path, capsys):
    def lost(*found):
        with (tmp_path / "unavailable.csv").open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(fetch_photos.LOST_FIELDS)
            w.writerows([s, "openimages", ref, status, "u"] for s, ref, status in found)

    target = tmp_path / "committed.csv"
    lost(("train", "t1", 404), ("holdout", "h1", 404))
    assert fetch_photos.record_unavailable(tmp_path, target, "test") == 1
    assert "frozen" in capsys.readouterr().out and not target.exists()
    lost(("train", "t1", 403))
    assert (
        fetch_photos.record_unavailable(tmp_path, target, "test") == 1 and not target.exists()
    )
    lost(("train", "t2", "undecodable"))
    assert fetch_photos.record_unavailable(tmp_path, target, "test") == 0
    lost(("train", "t1", 404), ("train", "t2", "undecodable"))
    assert fetch_photos.record_unavailable(tmp_path, target, "test") == 0
    assert [(r["image_ref"], r["status"]) for r in read_csv(target)] == [
        ("t1", "404"),
        ("t2", "undecodable"),
    ]


def test_overhead_list_is_compared_with_the_buckets_own_listing(host, tmp_path, capsys):
    md5 = base64.b64encode(hashlib.md5(b"x").digest()).decode()
    host.objects = [
        {"name": f"{nutrition5k.OVERHEAD_PREFIX}{d}/rgb.png", "size": "5", "md5Hash": md5}
        for d in ("dish_2", "dish_1", "dish_3")
    ]
    args = type("A", (), {"listing": host.base + "/listing", "file": tmp_path / "o.csv"})
    args.check = False
    assert nutrition5k.overhead(args) == 0
    assert list(nutrition5k.overhead_photos(args.file)) == ["dish_1", "dish_2", "dish_3"]
    args.check = True
    assert nutrition5k.overhead(args) == 0
    assert "matches the bucket (3 photos, 15 bytes)" in capsys.readouterr().out
    host.objects[0] = dict(host.objects[0], size="6")
    assert nutrition5k.overhead(args) == 1
    assert "1 changed: dish_2" in capsys.readouterr().out
    host.objects[1]["name"] = f"{nutrition5k.OVERHEAD_PREFIX}dish_9/rgb.png"
    before = args.file.read_bytes()
    assert nutrition5k.overhead(args) == 1
    out = capsys.readouterr().out
    assert "1 gone: dish_1" in out and "1 new: dish_9" in out and "1 changed: dish_2" in out
    assert args.file.read_bytes() == before
