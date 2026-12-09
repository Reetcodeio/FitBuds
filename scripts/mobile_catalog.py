import json

from api.food import CAT, ROOT

keys = [
    "id",
    "name",
    "hindi",
    "aliases",
    "group",
    "unit",
    "portion",
    "oil",
    "review",
    "kind",
    "source",
    "version",
    "classifier",
    "notes",
]
# Only USDA reference foods carry these.
optional = ["usda_name", "fdc_id", "portion_basis"]
if __name__ == "__main__":
    (ROOT / "mobile/assets/catalog.json").write_text(
        json.dumps(
            [
                {k: f[k] for k in keys} | {k: f[k] for k in optional if k in f}
                for f in CAT.values()
            ],
            ensure_ascii=False,
            indent=2,
        )
        + "\n"
    )
