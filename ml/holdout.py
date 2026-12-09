"""Freeze the final household IDs and exact evaluation sample hashes once."""

import csv
import json
import sys


def records(rows):
    return sorted(
        (r["household_id"], r["sha256"], r["label"]) for r in rows if r["split"] == "holdout"
    )


def verify(rows, frozen):
    with open(frozen) as f:
        prior = json.load(f)
    if prior != [list(x) for x in records(rows)]:
        raise ValueError(
            "Fixed holdout changed. Resolve duplicates or create a separately versioned evaluation."
        )


if __name__ == "__main__":
    from api.food import LABELS

    with open(sys.argv[1]) as f:
        items = records(csv.DictReader(f))
    if {v[2] for v in items} != set(LABELS):
        raise ValueError("Holdout requires all classes")
    with open(sys.argv[2], "x") as f:
        json.dump(items, f, indent=2)
