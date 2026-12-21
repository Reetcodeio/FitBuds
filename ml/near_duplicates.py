"""Find photos that are the same picture as a holdout photo, or nearly so.

    python -m ml.near_duplicates stream --workers 16 --recorded-by "<who, where>"
    open var/near-dup/pairs.html       # answer same or different for every pair, then save
    python -m ml.near_duplicates review ~/Downloads/near-duplicate-reviews.csv

``stream`` compares every holdout photo with every training photo without keeping the training
photos, so 13.5 GB of them pass through a small disk:

1. It fetches and proves all holdout photos, keeps them and hashes them. Until that is done no
   training photo is fetched, because nobody could say yet which ones look alike.
2. It takes the training photos in batches. Each photo is downloaded, checked against its host's
   length and MD5, decoded and hashed. The batch is recorded in data/datasets/compared-photos.csv
   and only then are its photos deleted, except the look-alikes: those stay for the review.
3. When every photo has a record it writes the pairs and the page to review them.

Stop it at any time, by Ctrl-C or worse, and run the same command again: a photo with a record is
not fetched again, one without a record is. It stops by itself when the disk has less than
--keep-free-gb left, or the network is gone. Only listed training photos under
var/near-dup/train/ are ever deleted.

Each photo gets a 64-bit difference hash (dHash): a 9x8 grey thumbnail, one bit per pair of
neighbouring pixels. Resizing, recompression and light edits leave it within a few bits;
different photos differ in about half of the 64. Photos within MAX_DISTANCE bits are look-alikes.
A 256-bit hash then suggests an answer: within CONFIRM_DISTANCE bits ``confirmed``, otherwise
``look``. A person decides every pair. (On 20 real Nutrition5k plates, which share one
background, the closest of 190 pairs of different plates was 14 bits apart on the first hash and
65 on the second.)

Written:
  data/datasets/compared-photos.csv         one record per photo: size, MD5, SHA-256 and hash. It
                                            is also where ``stream`` resumes, and the pairs can be
                                            found again from it without the photos
  data/datasets/near-duplicates.csv         the pairs and their reviews, which later runs keep
  data/datasets/near-duplicate-runs.csv     one line per run that compared something new
  var/near-dup/pairs.html                   the pairs side by side, unanswered ones first
  var/near-dup/failed.csv, unavailable.csv  what did not arrive, and why

``ml.photo_pairs`` holds the rules for what a pair means. ``ml.build_dataset plan`` then drops
the training copies and ``ml.unseen_holdout check`` says what is still missing.
"""

import argparse
import csv
import fcntl
import html
import os
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from PIL import Image, ImageOps

from ml import fetch_photos, photo_pairs, unseen_holdout
from ml.photo_pairs import (
    CONFIRM_DISTANCE,
    MAX_DISTANCE,
    PAIR_FIELDS,
    RECORD_FIELDS,
    close_pairs,
    find,
    hamming,
    read_csv,
    write_csv,
)
from ml.sources import nutrition5k

__all__ = ["close_pairs", "dhash", "find", "hamming"]
RUN_FIELDS = [
    "run_date",
    "recorded_by",
    "openimages_holdout_photos",
    "nutrition5k_holdout_photos",
    "train_photos",
    "max_distance",
    "holdout_pairs",
    "train_pairs",
]


def dhash(image, size=8):
    """Difference hash of a PIL image as an int of size*size bits."""
    grey = ImageOps.exif_transpose(image).convert("L")
    small = grey.resize((size + 1, size), Image.Resampling.LANCZOS)
    px = small.tobytes()
    bits = 0
    for y in range(size):
        row = y * (size + 1)
        for x in range(size):
            bits = (bits << 1) | (px[row + x] > px[row + x + 1])
    return bits


def hash_file(path, size=8):
    with Image.open(path) as im:
        return dhash(im, size)


def confirm(rows, files, sources, previous=()):
    """Add the finer distance, what it suggests, and any review a person already gave."""
    reviews = {
        (p["holdout_ref"], p["other_ref"], p["other_set"]): p["review"] for p in previous
    }
    fine = {}

    def fine_hash(ref):
        if ref not in fine:
            fine[ref] = hash_file(files[ref], 16)
        return fine[ref]

    for r in rows:
        d = hamming(fine_hash(r["holdout_ref"]), fine_hash(r["other_ref"]))
        r["other_source"] = sources[r["other_ref"]]
        r["distance_256"] = d
        r["verdict"] = "confirmed" if d <= CONFIRM_DISTANCE else "look"
        r["review"] = reviews.get((r["holdout_ref"], r["other_ref"], r["other_set"]), "")
    return rows


PAGE = """<!doctype html><meta charset=utf-8><title>Look-alike pairs</title>
<style>body{font:15px system-ui;margin:24px}img{width:380px;vertical-align:top}
figure{margin:0 0 28px;border-top:1px solid #999;padding-top:8px}label{margin-right:18px}
header{position:sticky;top:0;background:#fff;color:#000;padding:8px 0}
button{font:inherit;padding:6px 14px}</style>
<header><b>%(count)s pairs</b>. Left: holdout photo. Right: its look-alike. Are they the same
picture? <button id=save>Save answers</button> <span id=left></span></header>
%(figures)s
<script>
const figures = [...document.querySelectorAll("figure")], key = "fitbuds-near-duplicates";
const id = f => f.dataset.holdout + "," + f.dataset.other;
const answer = f => (f.querySelector("input:checked") || {}).value || "";
let kept = {};
try { kept = JSON.parse(localStorage.getItem(key)) || {}; } catch (e) {}
for (const f of figures)
  for (const i of f.querySelectorAll("input")) if (kept[id(f)] === i.value) i.checked = true;
function count() {
  const left = figures.filter(f => !answer(f)).length;
  document.getElementById("left").textContent = left ? left + " without an answer" : "all answered";
}
document.addEventListener("change", e => {
  kept[id(e.target.closest("figure"))] = e.target.value;
  try { localStorage.setItem(key, JSON.stringify(kept)); } catch (e) {}
  count();
});
document.getElementById("save").onclick = () => {
  const lines = figures.filter(answer).map(f => id(f) + "," + answer(f));
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob(["holdout_ref,other_ref,review\\n" + lines.join("\\n") + "\\n"]));
  a.download = "near-duplicate-reviews.csv";
  a.click();
};
count();
</script>
"""


def write_sheet(path, pairs, files, label):
    """Page to review every pair that could change something, unanswered pairs first."""
    path = Path(path)
    shown = [
        p
        for p in pairs
        if p["other_set"] == "train" or label.get(p["holdout_ref"]) == label.get(p["other_ref"])
    ]
    shown.sort(key=lambda p: (bool(p["review"]), p["other_set"] != "train", p["distance_256"]))
    figures = []
    for n, p in enumerate(shown):
        a, b = p["holdout_ref"], p["other_ref"]
        kind = "training" if p["other_set"] == "train" else "holdout"
        title = (
            f"{a} / {kind} {b}: {p['distance']} of 64 bits apart, "
            f"{p['distance_256']} of 256 ({p['verdict']})"
        )
        images = " ".join(
            f'<img loading=lazy src="{html.escape(os.path.relpath(files[ref], path.parent))}">'
            for ref in (a, b)
        )
        buttons = "".join(
            f"<label><input type=radio name=p{n} value={v}{' checked' * (p['review'] == v)}> "
            f"{v}</label>"
            for v in ("same", "different")
        )
        figures.append(
            f'<figure data-holdout="{html.escape(a)}" data-other="{html.escape(b)}">'
            f"<figcaption>{html.escape(title)}<br>{buttons}</figcaption>{images}</figure>"
        )
    path.write_text(PAGE % {"count": f"{len(shown):,}", "figures": "\n".join(figures)})
    return len(shown)


def merge_reviews(pairs_path, reviews_path, label):
    """Put saved answers into the pairs file. One bad line and nothing changes."""
    pairs, answers = read_csv(pairs_path), read_csv(reviews_path)
    known = {(p["holdout_ref"], p["other_ref"]): p for p in pairs}
    bad = [
        a
        for a in answers
        if (a.get("holdout_ref"), a.get("other_ref")) not in known
        or a.get("review") not in ("same", "different")
    ]
    if bad or not answers:
        print(f"nothing changed: {len(bad):,} of {len(answers):,} answers unusable, {bad[:1]}")
        return 1
    for a in answers:
        known[(a["holdout_ref"], a["other_ref"])]["review"] = a["review"]
    write_csv(pairs_path, PAIR_FIELDS, pairs)
    left = sum(photo_pairs.needs_look(p, label) for p in pairs)
    print(f"{len(answers):,} answers recorded, {left:,} pairs still waiting for a review")
    return 0


def record_run(path, records, held, rows, by):
    """Append what has been compared so far, unless the last line already says it."""
    done = Counter(source for source, ref in records if (source, ref) in held)
    pairs = Counter(r["other_set"] for r in rows)
    counts = {
        "openimages_holdout_photos": done["openimages"],
        "nutrition5k_holdout_photos": done["nutrition5k"],
        "train_photos": len(records.keys() - held),
        "max_distance": MAX_DISTANCE,
        "holdout_pairs": pairs["holdout"],
        "train_pairs": pairs["train"],
    }
    runs = read_csv(path)
    if runs and all(runs[-1][k] == str(v) for k, v in counts.items()):
        return
    run = {"run_date": date.today().isoformat(), "recorded_by": by, **counts}
    write_csv(path, RUN_FIELDS, [*runs, run])


class Stream:
    """One run over the list: what is recorded, and which photos must stay on disk."""

    def __init__(self, photos, root, records_path):
        listed = {self.key(p) for p in photos}
        self.root, self.records_path = Path(root), Path(records_path)
        self.held = {p.ref: p for p in photos if p.set == "holdout"}
        self.train = {p.ref: p for p in photos if p.set == "train"}
        records = photo_pairs.read_records(records_path)
        self.records = {k: r for k, r in records.items() if k in listed}
        self.near = set()

    def file(self, photo):
        return self.root / photo.path

    def key(self, photo):
        return photo.source, photo.ref

    def hashes(self, photos):
        found = {p.ref: self.records.get(self.key(p)) for p in photos}
        return {ref: int(r["dhash"], 16) for ref, r in found.items() if r}

    def record(self, new):
        """Save these records for good. Only after this may a photo be deleted."""
        with self.records_path.open("a", newline="") as f:
            csv.DictWriter(f, fieldnames=RECORD_FIELDS).writerows(new)
            f.flush()
            os.fsync(f.fileno())
        self.records.update({(r["source"], r["image_ref"]): r for r in new})

    def row(self, photo, proof, bits):
        """The record of a photo that was just proven good (``proof`` is its ledger row)."""
        return {
            "source": photo.source,
            "image_ref": photo.ref,
            "bytes": str(proof["bytes"]),
            "md5": proof["md5"] or fetch_photos.file_hash(self.file(photo), "md5"),
            "md5_from": "host" if proof["md5"] else "file",
            "sha256": proof["sha256"],
            "dhash": f"{bits:016x}",
        }

    def tidy(self):
        """One good line per photo, in order; a line cut short by a crash is dropped."""
        write_csv(
            self.records_path, RECORD_FIELDS, [self.records[k] for k in sorted(self.records)]
        )

    def hash_holdout(self, workers):
        proofs = {r["path"]: r for r in read_csv(self.root / "verified.csv")}
        todo = [
            p
            for p in self.held.values()
            if self.records.get(self.key(p), {}).get("sha256") != proofs[p.path]["sha256"]
        ]
        with ThreadPoolExecutor(workers) as pool:
            bits = list(pool.map(lambda p: hash_file(self.file(p)), todo))
        self.record([self.row(p, proofs[p.path], b) for p, b in zip(todo, bits, strict=True)])

    def look_alikes(self, photos):
        """Which of these training photos look like a holdout photo."""
        held = self.hashes(self.held.values())
        return {b for _, b, _ in close_pairs(held, self.hashes(photos))}

    def discard(self, photos):
        """Delete recorded training photos, except the look-alikes a person must see."""
        for p in photos:
            if p.set == "train" and self.key(p) in self.records and p.ref not in self.near:
                self.file(p).unlink(missing_ok=True)

    def batch(self, photos, workers):
        """Fetch, prove, hash, record, then discard one batch."""
        known = {
            p.path: self.records[self.key(p)] for p in photos if self.key(p) in self.records
        }
        new = []

        def arrived(p, how, proof, bits):
            if how != "kept":
                new.append(self.row(p, proof, bits))

        try:
            out = fetch_photos.fetch_many(photos, self.root, workers, known, arrived, dhash)
        finally:  # also when interrupted: what arrived is proven
            self.record(new)
        self.near |= self.look_alikes(photos)
        self.discard(photos)
        return out

    def run(self, workers, size, keep_free):
        """Work through what has no record yet; returns (lost, failed, why it stopped early)."""
        self.tidy()
        self.hash_holdout(workers)
        training = list(self.train.values())
        self.near = self.look_alikes(training)
        self.discard(training)
        # A look-alike is checked on disk every time: the review needs its photo.
        todo = [p for p in training if self.key(p) not in self.records or p.ref in self.near]
        lost, failed = [], []
        for at in range(0, len(todo), size):
            photos = todo[at : at + size]
            need = sum(p.bytes or fetch_photos.TYPICAL_BYTES for p in photos)
            free = shutil.disk_usage(self.root).free
            if free - need < keep_free:
                return lost, failed, f"only {free / 1e9:.1f} GB of disk is free"
            out = self.batch(photos, workers)
            lost += out.lost
            failed += out.failed
            print(
                f"  {len(self.records):,} of {len(self.held) + len(self.train):,} photos "
                f"recorded, {len(self.near):,} look-alikes kept, "
                f"{shutil.disk_usage(self.root).free / 1e9:.1f} GB free",
                flush=True,
            )
            if out.stopped:
                return lost, failed, "the network or a host stopped answering"
        return lost, failed, ""


def stream(a):
    root = Path(a.root)
    root.mkdir(parents=True, exist_ok=True)
    with (root / "stream.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print("another stream is already running; nothing done")
            return 1
        return stream_locked(a, root)


def stream_locked(a, root):
    frozen, selection = read_csv(a.holdout), read_csv(a.selection)
    held = {(r["source"], r["image_ref"]) for r in frozen}
    lost_before = unseen_holdout.lost_photos(read_csv(a.unavailable)) - held
    # ``plan`` takes copies out of the selection after a review; they are still on the list.
    recorded = set(photo_pairs.read_records(a.records)) - held
    training = {(r["source"], r["image_ref"]) for r in selection} | recorded
    if unseen_holdout.plan_digest(frozen, training | lost_before) != unseen_holdout.PLAN_SHA256:
        print("the holdout and training selection are not the approved list; nothing done")
        return 1
    photos = fetch_photos.photo_list(
        frozen,
        [
            {"source": s, "image_ref": ref, "split": "train"}
            for s, ref in training - lost_before
        ],
        nutrition5k.overhead_photos(a.overhead),
    )
    print("1. holdout photos", flush=True)
    if fetch_photos.fetch([p for p in photos if p.set == "holdout"], root, a.workers):
        print(
            "NOT finished: every holdout photo comes first. Run this command again; if a holdout "
            "photo is unavailable, stop and report it"
        )
        return 1
    print("2. training photos, in batches", flush=True)
    s = Stream(photos, root, a.records)
    lost, failed, stopped = s.run(a.workers, a.batch, a.keep_free_gb * 1e9)
    s.tidy()
    fetch_photos.write_lost(root, lost)
    fetch_photos.write_failed(root, failed)
    fetch_photos.say_problems(lost, failed)
    left = sum(s.key(p) not in s.records for p in photos)
    unseen = [ref for ref in s.near if not s.file(s.train[ref]).exists()]
    if stopped or failed or left or unseen:
        print(
            f"NOT finished: {left:,} of {len(photos):,} photos without a record, "
            f"{len(failed):,} failed (see {root / 'failed.csv'}), "
            f"{len(lost):,} unavailable (see {root / 'unavailable.csv'})"
        )
        if stopped:
            print(f"stopped because {stopped}")
        if lost and not (stopped or failed):
            print("next: ml.fetch_photos record-unavailable, ml.build_dataset plan, then this")
        else:
            print("next: run this command again; it carries on from here")
        return 1
    print("3. pairs", flush=True)
    label = photo_pairs.labels(frozen)
    rows = confirm(
        find(s.hashes(s.held.values()), s.hashes(s.train.values())),
        {p.ref: s.file(p) for p in photos},
        {p.ref: p.source for p in photos},
        read_csv(a.pairs),
    )
    write_csv(a.pairs, PAIR_FIELDS, rows)
    shown = write_sheet(root / "pairs.html", rows, {p.ref: s.file(p) for p in photos}, label)
    record_run(a.runs, s.records, held, rows, a.recorded_by)
    look = sum(photo_pairs.needs_look(r, label) for r in rows)
    print(f"all {len(photos):,} photos recorded; {len(rows):,} pairs, {look:,} to review")
    print(f"{shown:,} pairs are shown in {root / 'pairs.html'}")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("stream", help="compare every photo, keeping only the look-alikes")
    s.add_argument("--workers", type=int, default=8)
    s.add_argument("--batch", type=int, default=400, help="training photos on disk at a time")
    s.add_argument(
        "--keep-free-gb", type=float, default=6, help="stop with less disk than this"
    )
    s.add_argument("--recorded-by", default="ml.near_duplicates")
    s.add_argument("--root", default=str(fetch_photos.OUT))
    s.add_argument("--selection", default=str(unseen_holdout.SELECTION))
    s.add_argument("--overhead", default=str(nutrition5k.OVERHEAD))
    s.add_argument("--unavailable", default=str(unseen_holdout.UNAVAILABLE))
    s.add_argument("--records", default=str(unseen_holdout.NEAR_RECORDS))
    s.add_argument("--runs", default=str(unseen_holdout.NEAR_RUNS))
    r = sub.add_parser("review", help="record the answers saved from pairs.html")
    r.add_argument("answers")
    for x in (s, r):
        x.add_argument("--holdout", default=str(unseen_holdout.HOLDOUT))
        x.add_argument("--pairs", default=str(unseen_holdout.NEAR_PAIRS))
    a = p.parse_args(argv)
    if a.cmd == "review":
        return merge_reviews(a.pairs, a.answers, photo_pairs.labels(read_csv(a.holdout)))
    try:
        return stream(a)
    except KeyboardInterrupt:
        print("\nstopped; run the same command again to carry on")
        return 130


if __name__ == "__main__":
    sys.exit(main())
