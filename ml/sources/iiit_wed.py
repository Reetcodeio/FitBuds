"""Rebuild the public IIIT Hyderabad dish-weight index from a pinned source."""

import argparse
import base64
import csv
import hashlib
import io
import json
import sys
from pathlib import Path
from urllib.request import urlopen

from ml.servings import positive_grams

REPO = "yasharora102/Indian_Thali_ICVGIP2025"
GIT_BLOB = "b79e5f92cee761b5f0219f156646161a3770d0ca"
SHA256 = "3ef502cc88cd1cfd5b7e8fe9924f98a792e77d58f3a03250e929ce5f197d8b6c"
API_URL = f"https://api.github.com/repos/{REPO}/git/blobs/{GIT_BLOB}"


def extract(raw):
    if hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError("The source bytes differ from the published snapshot.")
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(
        ["serving_id", "measurement_ref", "source_label", "weighed_grams", "method", "cuisine"]
    )
    seen = set()
    for date, sets in json.loads(raw).items():
        for plate, items in sets.items():
            for ordinal, item in enumerate(items):
                name = item["food_item"]
                if item["weight"] == 0:
                    continue
                grams = positive_grams(str(item["weight"]))
                key = f"iiit-wed/{date}/{plate}/{name}"
                if key in seen:
                    raise ValueError(f"Duplicate published serving identity: {key}")
                seen.add(key)
                record = f"git-blob:{GIT_BLOB}#/{date}/{plate}/{ordinal}"
                writer.writerow([key, record, name, str(grams), "scale", "Indian"])
    return output.getvalue()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--raw", type=Path, help="An existing copy of the original JSON")
    a = p.parse_args()
    if a.raw:
        raw = a.raw.read_bytes()
    else:
        with urlopen(API_URL, timeout=45) as response:
            raw = base64.b64decode(json.load(response)["content"])
    sys.stdout.write(extract(raw))
