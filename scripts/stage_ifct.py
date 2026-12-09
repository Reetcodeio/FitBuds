"""Stage a licensed, normalized IFCT extract for human review without publishing it."""

import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
from api.food import KEYS, flags


def stage(source, clearance, out):
    evidence = json.loads(Path(clearance).read_text())
    digest = hashlib.sha256(Path(source).read_bytes()).hexdigest()
    if not (
        evidence.get("dataset") == "IFCT"
        and evidence.get("allowed_use") == "production nutrition catalog"
        and evidence.get("approved_by")
        and evidence.get("agreement_ref")
        and evidence.get("sha256") == digest
    ):
        raise ValueError("Matching rights clearance is required.")
    rows = []
    with open(source) as f:
        for r in csv.DictReader(f):
            if r["basis"] != "100 g" or not all(
                r[k] for k in ("source_id", "version", "updated_at", "name")
            ):
                raise ValueError("Missing provenance or basis.")
            v = {k: float(r[k]) if r.get(k, "").strip() else None for k in KEYS}
            if any(x is not None and (not math.isfinite(x) or x < 0) for x in v.values()):
                raise ValueError("Invalid nutrient.")
            rows.append(
                {
                    "kind": "ingredient",
                    "source": "IFCT",
                    "source_id": r["source_id"],
                    "name": r["name"],
                    "version": r["version"],
                    "updated_at": r["updated_at"],
                    "per100": v,
                    "flags": flags(v),
                    "review": "awaiting review",
                    "rights_ref": evidence["agreement_ref"],
                }
            )
    with open(out, "x") as f:
        json.dump(rows, f, indent=2)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("source", "clearance", "out"):
        p.add_argument(k)
    stage(**vars(p.parse_args()))
