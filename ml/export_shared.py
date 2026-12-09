"""Materialize only reviewed, currently consented images into a private training workspace."""

import csv
import os
import sys
from pathlib import Path

from ml.eligibility import shared_record


def export(form, directory):
    root = Path(directory).resolve()
    with open(form) as f:
        rows = list(csv.DictReader(f))
    for row in rows:
        if row["source"] != "shared_scan":
            continue
        path = (root / row["path"]).resolve()
        if not path.is_relative_to(root):
            raise ValueError("Invalid path")
        if (
            row["cleared"] != "yes"
            or row["consent_active"] != "yes"
            or row["reviewed"] != "yes"
            or not row["rights_ref"]
        ):
            path.unlink(missing_ok=True)
            continue
        try:
            blob = shared_record(row)
        except ValueError:
            path.unlink(missing_ok=True)
            continue
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        path.write_bytes(blob)
        os.chmod(path, 0o600)


if __name__ == "__main__":
    export(*sys.argv[1:])
