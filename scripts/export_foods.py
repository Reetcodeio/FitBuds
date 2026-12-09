"""Create spreadsheet-sized CSVs containing every public catalog record and its provenance."""

import argparse
import csv
import io
import json
import os
from contextlib import closing
from pathlib import Path
import tempfile
import zipfile
from api import catalog_store, reference_library
from api.food import KEYS, ROOT

HEADER = [
    "id",
    "name",
    "brand",
    "gtin14",
    "source",
    "source_id",
    "source_version",
    "default_grams",
    "kcal_per_100g",
    "protein_g_per_100g",
    "carbs_g_per_100g",
    "fat_g_per_100g",
    "fiber_g_per_100g",
    "sugars_g_per_100g",
    "sodium_mg_per_100g",
    "basis",
]
PART_SIZE = 750000


def safe(row):
    return [
        "'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")) else v
        for v in row
    ]


def export(dest):
    dest = Path(dest).resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)
    with (
        tempfile.TemporaryDirectory(dir=dest.parent) as temp,
        closing(catalog_store.connection()) as conn,
    ):
        filename = Path(temp) / "food-data.zip"
        with zipfile.ZipFile(
            filename, "w", zipfile.ZIP_DEFLATED, compresslevel=5, allowZip64=True
        ) as archive:

            def stream(name):
                return io.TextIOWrapper(
                    archive.open(name, "w", force_zip64=True), encoding="utf-8-sig", newline=""
                )

            rows = conn.execute("select id,source,name,brand,data from products order by rowid")
            count = 0
            part = 0
            while True:
                first = rows.fetchone()
                if first is None:
                    break
                part += 1
                with stream(f"expanded-foods-{part:02d}.csv") as out:
                    writer = csv.writer(out)
                    writer.writerow(HEADER)
                    current = first
                    for i in range(PART_SIZE):
                        if current is None:
                            break
                        key, source, name, brand, blob = current
                        sid, version, code, grams, values, basis = json.loads(blob)
                        writer.writerow(
                            safe(
                                [
                                    key,
                                    name,
                                    brand,
                                    code,
                                    source,
                                    sid,
                                    version,
                                    grams,
                                    *values,
                                    basis or "Product label",
                                ]
                            )
                        )
                        count += 1
                        if i + 1 < PART_SIZE:
                            current = rows.fetchone()
            with stream("usda-sr-reference.csv") as out:
                writer = csv.writer(out)
                writer.writerow(HEADER)
                for row in reference_library.snapshot():
                    f = reference_library.for_browse(row)
                    writer.writerow(
                        safe(
                            [
                                f["id"],
                                row["name"],
                                "",
                                "",
                                f["source"],
                                row["fdc_id"],
                                f["version"],
                                f["portion"],
                                *[row["per100"].get(k) for k in KEYS],
                                "USDA reference",
                            ]
                        )
                    )
            manifest = json.loads(conn.execute("select data from manifest").fetchone()[0])
            if count != manifest["indexed"]:
                raise ValueError("Exported row count differs from catalog manifest")
            archive.writestr(
                "manifest.json",
                json.dumps(
                    {
                        **manifest,
                        "csv_rows": count,
                        "sr_reference_rows": len(reference_library.snapshot()),
                    },
                    indent=2,
                ),
            )
            archive.write(ROOT / "DATA-SOURCES.md", "DATA-SOURCES.md")
        os.replace(filename, dest)
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output")
    print(f"{export(parser.parse_args().output):,} expanded records exported.")
