"""Build and atomically publish one SQLite full-text index from public or licensed foods."""

import argparse
import csv
import sys
import io
import re
from collections import Counter
from contextlib import ExitStack
from datetime import datetime, timezone
import gzip
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import urllib.request

from api import catalog_store as cat
from api.db import dump
from scripts.usda_feed import rows as usda_zip

OFF_TSV = "https://static.openfoodfacts.org/data/en.openfoodfacts.org.products.csv.gz"


def lines(filename):
    opener = gzip.open if str(filename).endswith(".gz") else open
    with opener(filename, "rt", encoding="utf-8") as f:
        for lineno, line in enumerate(f, 1):
            if line.strip():
                try:
                    yield json.loads(line)
                except ValueError as exc:
                    raise ValueError(f"{filename}, line {lineno}: invalid JSON") from exc


def off_tsv(filename):
    csv.field_size_limit(64 * 1024 * 1024)
    if filename == "-":
        stream = io.TextIOWrapper(gzip.GzipFile(fileobj=sys.stdin.buffer), encoding="utf-8-sig")
    else:
        opener = gzip.open if str(filename).endswith(".gz") else open
        stream = opener(filename, "rt", encoding="utf-8-sig")
    with stream as f:
        rows = csv.reader(f, delimiter="\t")
        headers = next(rows)
        wanted = {
            "code",
            "product_name",
            "product_name_en",
            "brands",
            "product_quantity_unit",
            "quantity",
            "serving_size",
            "serving_quantity",
            "serving_quantity_unit",
            "nutrition_data_per",
            "last_modified_t",
        }
        nutrients = {
            "energy-kcal_100g",
            "energy-kj_100g",
            "proteins_100g",
            "carbohydrates_100g",
            "fat_100g",
            "fiber_100g",
            "sugars_100g",
            "sodium_100g",
        }
        selected = [(i, field) for i, field in enumerate(headers) if field in wanted]
        values = [(i, field) for i, field in enumerate(headers) if field in nutrients]
        for row in rows:
            if len(row) != len(headers):
                continue
            r = {field: row[i] for i, field in selected}
            r["nutriments"] = {field: row[i] for i, field in values}
            if not r.get("serving_quantity_unit"):
                match = re.fullmatch(
                    r"\s*(\d+(?:[.,]\d+)?)\s*g\s*", r.get("serving_size") or "", re.I
                )
                if match:
                    r["serving_quantity"] = match.group(1).replace(",", ".")
                    r["serving_quantity_unit"] = "g"
            yield r


def measured_plates():
    with (cat.ROOT / "data/datasets/nutrition5k-dishes.csv").open() as file:
        for r in csv.DictReader(file):
            weight = cat.number(r["total_mass_g"])
            energy = cat.number(r["total_kcal"])
            if not weight or energy is None:
                continue
            totals = Counter()
            for item in json.loads(r["ingredients"]):
                totals[item["name"]] += cat.number(item["grams"]) or 0
            names = [name for name, _ in totals.most_common(3)]
            f = cat.normalize(
                "Plate with " + ", ".join(names),
                "Nutrition5k",
                None,
                "Google Research · Nutrition5k (CC BY 4.0)",
                r["dish_id"],
                {"kcal": energy * 100 / weight},
                weight,
                "Nutrition5k 2021",
            )
            if f:
                f["basis"] = "Measured research plate"
                f["notes"] = (
                    "Observed cafeteria dish. Search name derived from the heaviest recorded ingredients. Energy and mass come from the source."
                )
                yield f


def build(dest, inputs, licensed_source="", include_plates=False):
    dest = Path(dest).resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)
    counter = Counter()
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".food-build-") as tmp:
        stage = Path(tmp) / "catalog.sqlite3"
        with ExitStack() as stack:
            db = sqlite3.connect(stage)
            stack.callback(db.close)
            db.executescript("""
                pragma journal_mode=OFF;
                create table products (id text not null unique, source text not null, name text not null, brand text not null, data text not null);
                create table manifest (data text not null);
            """)
            if include_plates:
                for f in measured_plates():
                    db.execute(
                        "insert into products values (?,?,?,?,?)",
                        (f["id"], f["source"], f["name"], f["brand"], cat.pack(f)),
                    )
                    counter["read"] += 1
            for kind, filename in inputs:
                if kind == "off-tsv":
                    rows = off_tsv(filename)
                elif kind == "usda" and str(filename).lower().endswith(".zip"):
                    rows = usda_zip(filename)
                else:
                    rows = lines(filename)
                for row in rows:
                    counter["read"] += 1
                    if counter["read"] % 250000 == 0:
                        print(
                            f"{kind}: {counter['read']:,} source rows processed",
                            file=sys.stderr,
                            flush=True,
                        )
                    if kind in ("off", "off-tsv"):
                        f = cat.from_off(row)
                    elif kind == "usda":
                        f = cat.from_fdc(row)
                    else:
                        if not licensed_source:
                            raise ValueError("Supply the attribution with --source-name.")
                        f = cat.normalize(
                            row.get("name"),
                            row.get("brand"),
                            row.get("barcode"),
                            licensed_source,
                            row.get("id"),
                            row.get("per100") or {},
                            row.get("serving_g"),
                            row.get("version"),
                        )
                    if not f:
                        counter["skipped"] += 1
                        continue
                    before = db.total_changes
                    db.execute(
                        "insert into products values (?,?,?,?,?) on conflict(id) do nothing",
                        (f["id"], f["source"], f["name"], f["brand"], cat.pack(f)),
                    )
                    if db.total_changes == before:
                        counter["duplicates"] += 1
                    if counter["read"] % 25000 == 0:
                        db.commit()
            db.executescript("""
                create virtual table names using fts5(name, brand, content='products', content_rowid='rowid', tokenize='unicode61 remove_diacritics 2');
                insert into names(names) values('rebuild');
                insert into names(names) values('optimize');
            """)
            sources = dict(db.execute("select source,count(*) from products group by source"))
            result = dict(
                indexed=sum(sources.values()),
                sources=sources,
                read=counter["read"],
                skipped=counter["skipped"],
                duplicates=counter["duplicates"],
                built=datetime.now(timezone.utc).isoformat(),
            )
            if not result["indexed"]:
                raise ValueError("No usable food records. The existing index was preserved.")
            db.execute("insert into manifest values (?)", (dump(result),))
            db.commit()
            if db.execute("pragma quick_check").fetchone()[0] != "ok":
                raise ValueError("Index verification failed.")
        os.replace(stage, dest)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--off", action="append", default=[], metavar="JSONL[.gz]")
    p.add_argument(
        "--off-tsv",
        action="append",
        default=[],
        metavar="TSV[.gz]",
        help="OFF tab-separated public export; use - for a gzip stream on stdin",
    )
    p.add_argument("--usda", action="append", default=[], metavar="JSONL[.gz]")
    p.add_argument("--licensed", action="append", default=[], metavar="JSONL[.gz]")
    p.add_argument("--source-name", default="")
    p.add_argument(
        "--fetch-usda",
        action="store_true",
        help="Download the USDA branded JSON ZIP from October 2026",
    )
    p.add_argument(
        "--fetch-off",
        action="store_true",
        help="Download the complete public Open Food Facts export before importing",
    )
    p.add_argument(
        "--starter-only",
        action="store_true",
        help="Build the bundled research reference index without downloads",
    )
    p.add_argument("--output", default=str(os.getenv("FITBUDS_CATALOG") or cat.DEFAULT_PATH))
    args = p.parse_args()
    inputs = [(kind, f) for kind in ("off", "usda", "licensed") for f in getattr(args, kind)]
    inputs += [("off-tsv", f) for f in args.off_tsv]
    with tempfile.TemporaryDirectory() as tmp:
        downloads = []
        if args.fetch_usda:
            downloads.append(
                (
                    "usda",
                    "usda-branded.zip",
                    "https://fdc.nal.usda.gov/fdc-datasets/FoodData_Central_branded_food_json_2026-10-29.zip",
                )
            )
        if args.fetch_off:
            downloads.append(("off-tsv", "openfoodfacts.tsv.gz", OFF_TSV))
        for kind, name, url in downloads:
            target = Path(tmp) / name
            print("Downloading " + name, flush=True)
            request = urllib.request.Request(
                url, headers={"User-Agent": "FitBuds/7 catalog import"}
            )
            with urllib.request.urlopen(request, timeout=120) as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst, length=1024 * 1024)
            inputs.append((kind, target))
        if not inputs and not args.starter_only:
            p.error("Provide a feed or use --fetch-off.")
        print(
            json.dumps(
                build(args.output, inputs, args.source_name, include_plates=True), indent=2
            )
        )


if __name__ == "__main__":
    main()
