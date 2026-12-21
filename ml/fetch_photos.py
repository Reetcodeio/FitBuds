"""Fetch exactly the photos the cross-set near-duplicate check needs, and prove each one.

    python -m ml.fetch_photos plan                     # what is needed, and the list's SHA-256
    python -m ml.fetch_photos estimate --workers 32    # exact download size; nothing is saved
    python -m ml.fetch_photos fetch --workers 16       # rerun it until it says "all there"
    python -m ml.fetch_photos verify --workers 8       # every file still matches its SHA-256
    python -m ml.fetch_photos record-unavailable --recorded-by "<who, where>"

The list is every photo of the current holdout and of data/datasets/selection.csv. A Nutrition5k
dish must be in data/datasets/nutrition5k-overhead.csv, the bucket's own list of overhead photos;
a dish with side-angle video only stops ``plan`` before anything is downloaded.

A download stays a ``.part`` file until its length, the host's MD5, a full decode and its format
all check out; an interrupted one resumes with a Range request. Verified photos are listed in
var/near-dup/verified.csv with their SHA-256 and are skipped while that still matches. A photo
that an earlier run or tool left at the right path is kept if it passes the same checks, so
nothing good is downloaded twice.

404 and 410 mean the host no longer has the photo, and a file that matches the host's MD5 but
does not decode is broken at the source: both are written to var/near-dup/unavailable.csv and
never retried. 403 is reported as refused. None of them stops the rest; a dead network does,
after STOP_AFTER failures in a row. ``record-unavailable`` copies lost *training* photos to
data/datasets/unavailable-photos.csv, which ``ml.build_dataset plan`` leaves out. It refuses when
a holdout photo is lost: that takes a new holdout version, never an edit.

Photos stay in var/near-dup/, which git ignores.
"""

import argparse
import csv
import hashlib
import json
import shutil
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from PIL import Image

from ml import unseen_holdout
from ml.photo_pairs import read_csv
from ml.sources import nutrition5k

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "var/near-dup"
OPENIMAGES = "https://open-images-dataset.s3.amazonaws.com"
# Published average of an Open Images training photo; only for the free-space check.
TYPICAL_BYTES = 294_000
FORMATS = {".jpg": {"JPEG", "MPO"}, ".png": {"PNG"}}
VERIFIED_FIELDS = ["path", "bytes", "md5", "sha256"]
LOST_FIELDS = ["set", "source", "image_ref", "status", "url"]
UNAVAILABLE_FIELDS = ["source", "image_ref", "status", "checked", "recorded_by"]
GONE = (404, 410)
UNDECODABLE = "undecodable"
RECORDABLE = {*map(str, GONE), UNDECODABLE}
ATTEMPTS = 5
STOP_AFTER = 40
PAUSE = 1.0  # seconds before the first retry; doubles each time
CHUNK = 1 << 16


@dataclass(frozen=True)
class Photo:
    set: str
    source: str
    ref: str
    split: str
    url: str
    path: str
    bytes: int = 0  # known before asking the host, for Nutrition5k only
    md5: str = ""


class Lost(Exception):
    """The host answered, and will not give this photo."""

    def __init__(self, status):
        super().__init__(status)
        self.status = status


class Broken(Exception):
    """What arrived is not the photo the host describes, or does not decode."""


class Unreachable(Exception):
    """No usable answer after every retry; another run may do better."""


def photo_list(holdout_rows, selection_rows, overhead):
    """Every photo to compare, holdout first; raises when one cannot exist or repeats."""
    photos, without, seen = [], [], set()
    for which, rows in (("holdout", holdout_rows), ("train", selection_rows)):
        for r in sorted(rows, key=lambda r: (r["source"] != "openimages", r["image_ref"])):
            source, ref = r["source"], r["image_ref"]
            if (source, ref) in seen:
                raise ValueError(f"{source} {ref} is listed twice")
            seen.add((source, ref))
            if source == "openimages":
                url = f"{OPENIMAGES}/{r['split']}/{ref}.jpg"
                path = f"{which}/openimages/{ref}.jpg"
                photos.append(Photo(which, source, ref, r["split"], url, path))
            elif source == "nutrition5k":
                if ref not in overhead:
                    without.append(ref)
                    continue
                photos.append(
                    Photo(
                        which,
                        source,
                        ref,
                        r["split"],
                        nutrition5k.overhead_url(ref),
                        f"{which}/nutrition5k/{ref}.png",
                        overhead[ref]["bytes"],
                        overhead[ref]["md5"],
                    )
                )
            else:
                raise ValueError(f"no download source for {source} {ref}")
    if without:
        raise ValueError(
            f"{len(without):,} Nutrition5k dishes have no overhead photo, e.g. {without[0]}"
        )
    return photos


def digest(photos):
    lines = "".join(f"{p.set},{p.source},{p.split},{p.ref}\n" for p in photos)
    return hashlib.sha256(lines.encode()).hexdigest()


def file_hash(path, name):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, name).hexdigest()


def host_md5(headers):
    """The MD5 a host publishes for an object, or '' (S3 multipart ETags are not one)."""
    etag = (headers.get("ETag") or "").strip('"').lower()
    return etag if len(etag) == 32 and all(c in "0123456789abcdef" for c in etag) else ""


def ask(request, timeout=60):
    """Open a URL, retrying what can pass; raises Lost for an answer that will not change."""
    for attempt in range(ATTEMPTS):
        try:
            return urlopen(request, timeout=timeout)
        except HTTPError as e:
            e.close()
            if e.code in (403, *GONE):
                raise Lost(e.code) from None
            if e.code == 416:
                raise
            why = str(e)
        except (OSError, HTTPException) as e:
            why = str(e) or type(e).__name__
        if attempt < ATTEMPTS - 1:
            time.sleep(PAUSE * 2**attempt)
    raise Unreachable(why)


def describe(photo):
    """(bytes, md5) of a photo without downloading it."""
    if photo.md5:
        return photo.bytes, photo.md5
    with ask(Request(photo.url, method="HEAD")) as r:
        return int(r.headers["Content-Length"]), host_md5(r.headers)


def check_photo(path, suffix, size, md5):
    """Raise Broken unless the file has this length and MD5 and decodes fully as its format."""
    actual = path.stat().st_size
    if actual == 0 or actual != size:
        raise Broken(f"{actual} bytes, expected {size}")
    if md5 and file_hash(path, "md5") != md5:
        raise Broken("MD5 differs from the host's")
    try:
        with Image.open(path) as im:
            kind = im.format
            im.load()
    except Exception as e:  # Pillow raises many types for damaged files
        kind, why = None, f"does not decode: {e}"
    if kind not in FORMATS[suffix]:
        if md5:  # exactly what the host stores, so another download cannot help
            raise Lost(UNDECODABLE)
        raise Broken(why if kind is None else f"is {kind}, not a {suffix} photo")


def download(photo, part):
    """Bring part up to the whole photo, resuming what is there; returns (bytes, md5)."""
    have = part.stat().st_size if part.exists() else 0
    headers = {"Range": f"bytes={have}-"} if have else {}
    try:
        r = ask(Request(photo.url, headers=headers))
    except HTTPError:  # 416: nothing after ``have``, so the part is whole or too long
        return describe(photo)
    with r:
        resumed = r.status == 206
        if resumed and not (r.headers.get("Content-Range") or "").startswith(f"bytes {have}-"):
            raise Broken("the host sent a different range")
        size = int(r.headers["Content-Length"]) + (have if resumed else 0)
        with part.open("ab" if resumed else "wb") as f:
            while block := r.read(CHUNK):
                f.write(block)
        if part.stat().st_size < size:
            raise ConnectionError("cut off")  # keep the part: the next try resumes it
        return size, photo.md5 or host_md5(r.headers)


def fetch_one(photo, root, verified):
    """('kept' | 'adopted' | 'fetched', ledger row) for one photo that is proven good."""
    path = root / photo.path
    row = verified.get(photo.path)
    if path.exists():
        if row and file_hash(path, "sha256") == row["sha256"]:
            return "kept", row
        try:
            size, md5 = describe(photo)
            check_photo(path, path.suffix, size, md5)
            return "adopted", ledger_row(photo, path, md5)
        except Broken:
            path.unlink()  # damaged: fetch it again
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    cuts = spoiled = 0
    while True:
        try:
            size, md5 = download(photo, part)
            check_photo(part, path.suffix, size, md5)
            break
        except Lost:
            part.unlink(missing_ok=True)
            raise
        except Broken:
            # A bad resume can spoil a good photo, so try once more from the first byte.
            part.unlink(missing_ok=True)
            spoiled += 1
            if spoiled > 1:
                raise
        except (OSError, HTTPException) as e:
            cuts += 1
            if cuts == ATTEMPTS:
                raise Unreachable(str(e) or type(e).__name__) from None
            time.sleep(PAUSE * 2 ** (cuts - 1))
    part.replace(path)
    return "fetched", ledger_row(photo, path, md5)


def ledger_row(photo, path, md5):
    return {
        "path": photo.path,
        "bytes": path.stat().st_size,
        "md5": md5,
        "sha256": file_hash(path, "sha256"),
    }


def write_lost(root, lost):
    """Write the photos the hosts will not give, or remove the file when there are none."""
    target = root / "unavailable.csv"
    if not lost:
        target.unlink(missing_ok=True)
        return
    root.mkdir(parents=True, exist_ok=True)
    with target.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=LOST_FIELDS)
        w.writeheader()
        for p, status in sorted(lost, key=lambda x: (x[0].set, x[0].source, x[0].ref)):
            w.writerow(
                {
                    "set": p.set,
                    "source": p.source,
                    "image_ref": p.ref,
                    "status": status,
                    "url": p.url,
                }
            )


def estimate(photos, root, workers):
    lost, failed, sizes, lock = [], [], Counter(), threading.Lock()

    def one(p):
        if not sizes and len(failed) >= STOP_AFTER:
            return
        try:
            size, _ = describe(p)
            with lock:
                sizes[f"{p.set} {p.source}"] += size
        except Lost as e:
            with lock:
                lost.append((p, e.status))
        except Unreachable as e:
            with lock:
                failed.append((p, str(e)))

    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(one, photos))
    write_lost(root, lost)
    print(
        json.dumps(
            {
                "photos": len(photos),
                "bytes": sum(sizes.values()),
                "GB": round(sum(sizes.values()) / 1e9, 2),
                "bytes_by_part": dict(sorted(sizes.items())),
                "unavailable": len(lost),
                "no_answer": len(failed),
            },
            indent=1,
        )
    )
    return 1 if lost or failed else 0


def fetch(photos, root, workers):
    root.mkdir(parents=True, exist_ok=True)
    ledger = root / "verified.csv"
    verified = {r["path"]: r for r in read_csv(ledger)}
    todo = [p for p in photos if not (root / p.path).exists()]
    need = sum(p.bytes or TYPICAL_BYTES for p in todo)
    free = shutil.disk_usage(root).free
    if free < need * 1.1:
        print(f"needs about {need / 1e9:.1f} GB, only {free / 1e9:.1f} GB free; nothing done")
        return 1
    done, lost, failed, lock = Counter(), [], [], threading.Lock()
    new = not ledger.exists()
    with ledger.open("a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=VERIFIED_FIELDS)
        if new:
            w.writeheader()

        in_a_row = 0

        def one(p):
            nonlocal in_a_row
            if in_a_row >= STOP_AFTER:
                with lock:
                    done["not tried"] += 1
                return
            try:
                how, row = fetch_one(p, root, verified)
            except Lost as e:
                with lock:
                    in_a_row = 0
                    done["unavailable"] += 1
                    lost.append((p, e.status))
                return
            except (Broken, Unreachable, OSError) as e:
                with lock:
                    in_a_row += 1
                    done["failed"] += 1
                    failed.append((p, str(e)))
                return
            with lock:
                in_a_row = 0
                done[how] += 1
                if how != "kept":
                    w.writerow(row)
                    f.flush()
                if sum(done.values()) % 1000 == 0:
                    print(f"  {sum(done.values()):,} of {len(photos):,}", flush=True)

        with ThreadPoolExecutor(workers) as pool:
            list(pool.map(one, photos))
    write_lost(root, lost)
    for p, why in failed[:20]:
        print(f"failed: {p.set} {p.source} {p.ref}: {why}")
    for p, status in lost[:20]:
        print(f"unavailable ({status}): {p.set} {p.source} {p.ref}")
    print(json.dumps(dict(sorted(done.items()))))
    if lost or failed:
        print(
            f"NOT all there: {len(lost):,} unavailable (see {root / 'unavailable.csv'}), "
            f"{len(failed):,} failed, {done['not tried']:,} not tried"
        )
        print("next: " + ("run fetch again" if failed else "run record-unavailable, then plan"))
        return 1
    print(f"all there: {len(photos):,} photos")
    return 0


def verify(photos, root, workers):
    verified = {r["path"]: r for r in read_csv(root / "verified.csv")}

    def state(p):
        path = root / p.path
        if not path.exists():
            return "missing"
        row = verified.get(p.path)
        if row is None:
            return "unverified"
        return "good" if file_hash(path, "sha256") == row["sha256"] else "damaged"

    with ThreadPoolExecutor(workers) as pool:
        states = list(pool.map(state, photos))
    counts = Counter(states)
    good = [p for p, s in zip(photos, states, strict=True) if s == "good"]
    size = sum((root / p.path).stat().st_size for p in good)
    print(json.dumps({**dict(sorted(counts.items())), "bytes": size}))
    ok = counts["good"] == len(photos)
    print("photos: complete" if ok else "photos: NOT complete; run fetch again")
    return 0 if ok else 1


def record_unavailable(root, target, by):
    lost = read_csv(root / "unavailable.csv")
    held = [r for r in lost if r["set"] == "holdout"]
    if held:
        print(
            f"{len(held):,} holdout photos are unavailable, e.g. {held[0]['image_ref']}. "
            "The holdout is frozen: stop and report them; nothing was recorded."
        )
        return 1
    refused = [r for r in lost if r["status"] not in RECORDABLE]
    if refused:
        print(f"{len(refused):,} photos were refused, not missing; report them")
        return 1
    rows = {(r["source"], r["image_ref"]): r for r in read_csv(target)}
    for r in lost:
        rows[(r["source"], r["image_ref"])] = {
            "source": r["source"],
            "image_ref": r["image_ref"],
            "status": r["status"],
            "checked": date.today().isoformat(),
            "recorded_by": by,
        }
    with Path(target).open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=UNAVAILABLE_FIELDS)
        w.writeheader()
        w.writerows(rows[k] for k in sorted(rows))
    print(f"{len(lost):,} training photos recorded in {target}; now run ml.build_dataset plan")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("cmd", choices=["plan", "estimate", "fetch", "verify", "record-unavailable"])
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--root", default=str(OUT))
    p.add_argument("--holdout", default=str(unseen_holdout.HOLDOUT))
    p.add_argument("--selection", default=str(unseen_holdout.SELECTION))
    p.add_argument("--overhead", default=str(nutrition5k.OVERHEAD))
    p.add_argument("--unavailable", default=str(unseen_holdout.UNAVAILABLE))
    p.add_argument("--recorded-by", default="ml.fetch_photos")
    a = p.parse_args(argv)
    root = Path(a.root)
    if a.cmd == "record-unavailable":
        return record_unavailable(root, a.unavailable, a.recorded_by)
    photos = photo_list(
        read_csv(a.holdout), read_csv(a.selection), nutrition5k.overhead_photos(a.overhead)
    )
    if a.cmd == "plan":
        parts = Counter(f"{x.set} {x.source}" for x in photos)
        known = sum(x.bytes for x in photos)
        guess = known + TYPICAL_BYTES * sum(1 for x in photos if not x.bytes)
        print(json.dumps(dict(sorted(parts.items())), indent=1))
        print(f"{len(photos):,} photos, about {guess / 1e9:.1f} GB; sha256 {digest(photos)}")
        return 0
    return {"estimate": estimate, "fetch": fetch, "verify": verify}[a.cmd](
        photos, root, a.workers
    )


if __name__ == "__main__":
    sys.exit(main())
