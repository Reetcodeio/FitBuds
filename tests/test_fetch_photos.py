"""The photo fetcher keeps only proven photos, resumes, and never hides one it cannot get."""

import base64
import csv
import fcntl
import hashlib
import io
import json
import random
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from PIL import Image

from ml import fetch_photos, near_duplicates, photo_pairs, unseen_holdout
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


# --- streaming the training photos ---------------------------------------------------------


def art(seed):
    """A picture whose hash is its own: 9x8 random greys, enlarged."""
    rng = random.Random(seed)
    small = Image.new("L", (9, 8))
    small.putdata([rng.randrange(256) for _ in range(72)])
    return small.resize((160, 128), Image.Resampling.BICUBIC).convert("RGB")


def encoded(im, kind="JPEG", **options):
    buf = io.BytesIO()
    im.save(buf, kind, **options)
    return buf.getvalue()


class StreamWorld:
    """Three holdout photos and 14 training photos: t03 copies h1, and dish_t1 copies dish_h."""

    def __init__(self, host, tmp_path, monkeypatch):
        self.host, self.tmp, self.root = host, tmp_path, tmp_path / "near-dup"
        overhead = "/n5k/imagery/realsense_overhead/{}/rgb.png".format
        self.path = {"h1": "/oi/test/h1.jpg", "h2": "/oi/validation/h2.jpg"}
        self.path |= {f"t{i:02}": f"/oi/train/t{i:02}.jpg" for i in range(12)}
        self.path |= {d: overhead(d) for d in ("dish_h", "dish_t0", "dish_t1")}
        for n, (ref, path) in enumerate(self.path.items()):
            host.files[path] = encoded(art(n), "PNG" if ref.startswith("dish") else "JPEG")
        host.files[self.path["t03"]] = encoded(art(0).resize((96, 80)), quality=70)
        host.files[self.path["dish_t1"]] = encoded(art(14).resize((120, 96)), "PNG")
        held = [("openimages", "h1", "test"), ("openimages", "h2", "validation")]
        held.append(("nutrition5k", "dish_h", "cafe2"))
        chosen = [("openimages", f"t{i:02}", "train") for i in range(12)]
        chosen += [("nutrition5k", d, "train") for d in ("dish_t0", "dish_t1")]
        self.write("holdout.csv", "source,image_ref,split,class_ids,grams", held, ",pizza,")
        self.write("selection.csv", "source,image_ref,split", chosen)
        with (tmp_path / "overhead.csv").open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(nutrition5k.OVERHEAD_FIELDS)
            for d in ("dish_h", "dish_t0", "dish_t1"):
                data = host.files[self.path[d]]
                w.writerow(
                    [d, len(data), base64.b64encode(hashlib.md5(data).digest()).decode()]
                )
        self.approve(monkeypatch)

    def write(self, name, header, found, more=""):
        lines = [",".join(r) + more for r in found]
        (self.tmp / name).write_text("\n".join([header, *lines]) + "\n")

    def approve(self, monkeypatch):
        training = [(r["source"], r["image_ref"]) for r in self.csv("selection.csv")]
        digest = unseen_holdout.plan_digest(self.csv("holdout.csv"), training)
        monkeypatch.setattr(unseen_holdout, "PLAN_SHA256", digest)

    def csv(self, name):
        return read_csv(self.tmp / name)

    def run(self, *more, batch=4):
        names = ("holdout", "selection", "overhead", "unavailable", "records", "pairs", "runs")
        args = [x for n in names for x in (f"--{n}", str(self.tmp / f"{n}.csv"))]
        fixed = ["--root", str(self.root), "--workers", "2", "--batch", str(batch)]
        return near_duplicates.main(["stream", *args, *fixed, "--keep-free-gb", "0", *more])

    def on_disk(self):
        return {p.stem for p in (self.root / "train").rglob("*") if p.is_file()}

    def records(self):
        return photo_pairs.read_records(self.tmp / "records.csv")

    def coverage(self):
        """(last line, complete) of the check, for what this run left behind."""
        overhead = nutrition5k.overhead_photos(self.tmp / "overhead.csv")
        lost = unseen_holdout.lost_photos(self.csv("unavailable.csv"))
        held, pairs, records = self.csv("holdout.csv"), self.csv("pairs.csv"), self.records()
        bad = unseen_holdout.pair_problems(pairs, records, held)
        lines, complete = unseen_holdout.near_coverage(
            records, pairs, held, self.csv("selection.csv"), lost, overhead, blocked=bool(bad)
        )
        return lines[-1], complete

    def asked(self, ref):
        return sum(path == self.path[ref] for path, _ in gets(self.host))


@pytest.fixture
def world17(host, tmp_path, monkeypatch):
    return StreamWorld(host, tmp_path, monkeypatch)


def test_stream_compares_every_photo_but_keeps_only_the_look_alikes(world17, monkeypatch):
    w, most, discard = world17, [], near_duplicates.Stream.discard

    def watched(self, photos):
        # Whatever is deleted must be on record in the file already, not only in memory.
        before, saved = w.on_disk(), w.records()
        most.append(len(before))
        discard(self, photos)
        assert all(any(k[1] == ref for k in saved) for ref in before - w.on_disk())

    monkeypatch.setattr(near_duplicates.Stream, "discard", watched)
    assert w.run("--recorded-by", "test") == 0
    assert w.on_disk() == {"t03", "dish_t1"} and max(most) <= 4 + 1
    assert {p.stem for p in (w.root / "holdout").rglob("*.*g")} == {"h1", "h2", "dish_h"}
    records = w.records()
    assert {ref for _, ref in records} == set(w.path)
    for (_, ref), r in records.items():
        data = w.host.files[w.path[ref]]
        assert (int(r["bytes"]), r["md5_from"]) == (len(data), "host")
        assert r["md5"] == hashlib.md5(data).hexdigest()
        assert r["sha256"] == hashlib.sha256(data).hexdigest()
        with Image.open(io.BytesIO(data)) as im:
            assert int(r["dhash"], 16) == near_duplicates.dhash(im)
    pairs = w.csv("pairs.csv")
    assert list(pairs[0]) == photo_pairs.PAIR_FIELDS
    assert [
        (p["holdout_ref"], p["other_ref"], p["other_source"], p["review"]) for p in pairs
    ] == [
        ("dish_h", "dish_t1", "nutrition5k", ""),
        ("h1", "t03", "openimages", ""),
    ]
    (run,) = w.csv("runs.csv")
    counted = [run[k] for k in near_duplicates.RUN_FIELDS[1:]]
    assert counted == ["test", "2", "1", "14", "6", "0", "2"]
    assert w.coverage() == (
        "cross-set near-duplicate check: NOT complete; 2 pairs waiting for a review",
        False,
    )
    # Nothing is left to do: no photo is asked for again and no second run line is written.
    w.host.log.clear()
    assert w.run() == 0 and gets(w.host) == [] and len(w.csv("runs.csv")) == 1


def test_stream_after_a_crash_repeats_no_recorded_photo_and_cleans_up(world17, monkeypatch):
    w, discard, calls = world17, near_duplicates.Stream.discard, []

    def crash(self, photos):
        calls.append(1)
        if len(calls) == 3:  # the tidy-up at the start, batch 1, then batch 2 before deleting
            raise SystemExit("power cut")
        discard(self, photos)

    with monkeypatch.context() as m:
        m.setattr(near_duplicates.Stream, "discard", crash)
        with pytest.raises(SystemExit):
            w.run()
    assert len(w.on_disk()) == 5 and len(w.records()) == 3 + 8
    assert not (w.tmp / "pairs.csv").exists() and not w.coverage()[1]
    # The crash also cut the last line of the record short: only that photo is done again.
    torn = (w.tmp / "records.csv").read_bytes()
    (w.tmp / "records.csv").write_bytes(torn[:-20])
    assert len(w.records()) == 10
    assert w.run() == 0
    assert all(w.asked(ref) == 1 for ref in w.path)
    assert w.on_disk() == {"t03", "dish_t1"} and len(w.records()) == 17


def test_stream_interrupted_mid_batch_keeps_what_had_arrived(world17, monkeypatch, capsys):
    w, fetch_one = world17, fetch_photos.fetch_one

    def interrupted(photo, *args):
        if photo.ref == "t06":
            raise KeyboardInterrupt
        return fetch_one(photo, *args)

    with monkeypatch.context() as m:
        m.setattr(fetch_photos, "fetch_one", interrupted)
        assert w.run("--workers", "1", batch=14) == 130
    assert "run the same command again" in capsys.readouterr().out
    assert {ref for _, ref in w.records()} >= {"t00", "t05"} and not w.coverage()[1]
    assert w.asked("dish_t1") == 0  # it does not work through the rest of the batch first
    assert w.run() == 0 and all(w.asked(ref) == 1 for ref in w.path)
    assert w.on_disk() == {"t03", "dish_t1"}


def test_stream_with_failures_is_not_finished_until_each_photo_arrives(
    world17, monkeypatch, capsys
):
    w = world17
    # One batch, one at a time: two failures with a good photo between them are not a dead
    # network, so the rest of the batch still goes ahead.
    monkeypatch.setattr(fetch_photos, "STOP_AFTER", 2)
    w.host.etags[w.path["t08"]] = "0" * 32
    w.host.faults[w.path["t10"]] = [503] * fetch_photos.ATTEMPTS
    assert w.run("--workers", "1") == 1
    out = capsys.readouterr().out
    assert "NOT finished: 2 of 17 photos without a record, 2 failed" in out
    failed = {r["image_ref"]: r["reason"] for r in read_csv(w.root / "failed.csv")}
    assert set(failed) == {"t08", "t10"} and "MD5 differs" in failed["t08"]
    assert "2 photos not processed" in w.coverage()[0]
    w.host.log.clear()
    w.host.etags.clear()
    assert w.run() == 0
    assert {path for path, _ in gets(w.host)} == {w.path["t08"], w.path["t10"]}
    assert not (w.root / "failed.csv").exists()


def test_a_lost_training_photo_is_recorded_then_counted_not_forgotten(world17, capsys):
    w = world17

    def lose(ref):
        del w.host.files[w.path[ref]]
        assert w.run() == 1
        assert "next: ml.fetch_photos record-unavailable" in capsys.readouterr().out
        assert fetch_photos.record_unavailable(w.root, w.tmp / "unavailable.csv", "test") == 0
        w.host.log.clear()
        assert w.run() == 0 and w.asked(ref) == 0  # it is not asked for again

    def plan(ref):
        chosen = [r for r in w.csv("selection.csv") if r["image_ref"] != ref]
        photo_pairs.write_csv(w.tmp / "selection.csv", list(chosen[0]), chosen)

    lose("t05")
    assert "1 photos not processed" in w.coverage()[0]  # until plan takes it out
    plan("t05")
    assert "2 pairs waiting for a review" in w.coverage()[0]
    # A look-alike that is gone here and at its host cannot be reviewed, nor trained on.
    (w.root / "train/openimages/t03.jpg").unlink()
    lose("t03")
    plan("t03")
    assert [p["other_ref"] for p in w.csv("pairs.csv")] == ["dish_t1"]
    assert w.coverage()[0].endswith("NOT complete; 1 pairs waiting for a review")


def test_no_training_photo_is_fetched_before_the_whole_holdout_is_there(world17, capsys):
    w = world17
    del w.host.files[w.path["h2"]]
    assert w.run() == 1 and "every holdout photo comes first" in capsys.readouterr().out
    assert not any("/train/" in path or "dish_t" in path for path, _ in gets(w.host))
    assert w.records() == {} and not w.coverage()[1]
    assert fetch_photos.record_unavailable(w.root, w.tmp / "unavailable.csv", "test") == 1


def test_stream_stops_when_the_disk_is_nearly_full(world17, monkeypatch, capsys):
    w = world17
    free = [50e9, 50e9, 50e9, 6.0005e9]  # holdout, batch 1 before and after, batch 2
    usage = type(
        "U", (), {"free": property(lambda _: free.pop(0) if len(free) > 1 else free[0])}
    )
    with monkeypatch.context() as m:
        m.setattr(near_duplicates.shutil, "disk_usage", lambda _: usage())
        assert w.run("--keep-free-gb", "6") == 1
    out = capsys.readouterr().out
    assert "stopped because only 6.0 GB of disk is free" in out and "10 of 17" in out
    assert len(w.records()) == 7 and not w.coverage()[1]
    assert w.run() == 0 and all(w.asked(ref) == 1 for ref in w.path)


def test_stream_stops_on_a_dead_network_and_carries_on_later(world17, monkeypatch, capsys):
    w = world17
    for ref in w.path:
        if ref > "t03":
            w.host.faults[w.path[ref]] = [500] * 50
    monkeypatch.setattr(fetch_photos, "STOP_AFTER", 2)
    assert w.run("--workers", "1") == 1
    out = capsys.readouterr().out
    assert "stopped answering" in out and "10 of 17" in out
    assert w.asked("t07") == 0 and w.asked("t11") == 0
    w.host.faults.clear()
    assert w.run() == 0 and "2 pairs waiting for a review" in w.coverage()[0]


def test_a_missing_or_damaged_look_alike_comes_back_and_reviews_stay(world17):
    w = world17
    assert w.run() == 0
    pairs = w.csv("pairs.csv")
    pairs[1]["review"] = "same"
    photo_pairs.write_csv(w.tmp / "pairs.csv", photo_pairs.PAIR_FIELDS, pairs)
    before = (w.tmp / "records.csv").read_bytes()
    (w.root / "train/openimages/t03.jpg").unlink()
    (w.root / "train/nutrition5k/dish_t1.png").write_bytes(b"damaged")
    w.host.log.clear()
    assert w.run() == 0
    assert {path for path, _ in gets(w.host)} == {w.path["t03"], w.path["dish_t1"]}
    assert w.on_disk() == {"t03", "dish_t1"} and w.csv("pairs.csv") == pairs
    assert (w.tmp / "records.csv").read_bytes() == before
    # plan takes the copy out of the selection; its record and its pair stay on file.
    chosen = [r for r in w.csv("selection.csv") if r["image_ref"] != "t03"]
    photo_pairs.write_csv(w.tmp / "selection.csv", list(chosen[0]), chosen)
    assert w.run() == 0 and w.csv("pairs.csv") == pairs
    assert "1 pairs waiting for a review" in w.coverage()[0]


def test_stream_refuses_another_list_and_a_second_run_at_once(world17, monkeypatch, capsys):
    w = world17
    (w.root).mkdir()
    with (w.root / "stream.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        assert w.run() == 1 and "already running" in capsys.readouterr().out
    chosen = w.csv("selection.csv")
    photo_pairs.write_csv(w.tmp / "selection.csv", list(chosen[0]), chosen[1:])
    assert w.run() == 1 and "not the approved list" in capsys.readouterr().out
    assert w.host.log == []


def test_reviews_saved_from_the_page_go_into_the_pairs_file(world17, capsys):
    w = world17
    assert w.run() == 0
    page = (w.root / "pairs.html").read_text()
    assert page.count("<figure ") == 2 and 'src="train/openimages/t03.jpg"' in page
    assert 'data-holdout="h1" data-other="t03"' in page

    def review(text):
        (w.tmp / "answers.csv").write_text("holdout_ref,other_ref,review\n" + text)
        files = ["--pairs", str(w.tmp / "pairs.csv"), "--holdout", str(w.tmp / "holdout.csv")]
        return near_duplicates.main(["review", str(w.tmp / "answers.csv"), *files])

    before = w.csv("pairs.csv")
    for bad in ("", "h1,t03,maybe\n", "h1,t04,same\n", "h1,t03,same\nh9,t03,same\n"):
        assert review(bad) == 1 and w.csv("pairs.csv") == before
    assert review("h1,t03,same\n") == 0
    assert "1 answers recorded, 1 pairs still waiting" in capsys.readouterr().out
    assert not w.coverage()[1]
    assert review("dish_h,dish_t1,different\n") == 0
    assert [p["review"] for p in w.csv("pairs.csv")] == ["different", "same"]
    assert w.coverage() == ("cross-set near-duplicate check: complete", True)
    assert photo_pairs.training_copies(w.csv("pairs.csv")) == {"t03"}
