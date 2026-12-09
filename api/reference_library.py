"""Search the bundled USDA snapshot, retaining the stable IDs of curated portions."""

import re
from collections import defaultdict
from functools import lru_cache
from unicodedata import normalize

import json

from . import db as store
from .food import CAT, EVERYDAY, KEYS, ROOT, reference


def words(s):
    plain = normalize("NFKD", s.casefold()).encode("ascii", "ignore").decode()
    return tuple(
        w[:-3] + "y"
        if w.endswith("ries")
        else w[:-1]
        if len(w) > 3 and w.endswith("s") and not w.endswith("ss")
        else w
        for w in re.findall(r"[a-z0-9]+", plain)
    )


@lru_cache(maxsize=1)
def snapshot():
    return json.loads((ROOT / "data/usda-sr-legacy.json").read_text())["foods"]


@lru_cache(maxsize=1)
def categories():
    grouped = defaultdict(list)
    for row in snapshot():
        grouped[row["category"]].append(row)
    return {
        k: sorted(grouped[k], key=lambda r: (r["name"], r["fdc_id"])) for k in sorted(grouped)
    }


CURATED = {f["fdc_id"]: CAT[f["id"]] for f in EVERYDAY["foods"]}


def for_browse(row):
    return CURATED.get(row["fdc_id"]) or food("sr-" + str(row["fdc_id"]), row)


@lru_cache(maxsize=1)
def catalog():
    curated = {row["fdc_id"] for row in EVERYDAY["foods"]}
    rows = snapshot()
    records, index = {}, defaultdict(set)
    for r in rows:
        if r["fdc_id"] in curated:
            continue
        key = "sr-" + str(r["fdc_id"])
        tokens = words(r["name"])
        records[key] = (r, tokens)
        for token in set(tokens):
            index[token].add(key)
    return records, index


def food(key, r):
    return reference(
        dict(
            id=key,
            name=r["name"],
            usda_name=r["name"],
            fdc_id=r["fdc_id"],
            hindi="",
            aliases=[],
            group="USDA foods",
            unit="serving",
            portion=100,
            portion_basis="Reference weight of 100 g. Enter the weight you ate.",
            per100=r["per100"],
            diet=None,
            jain=None,
            allergens=None,
            notes="Allergen information is unavailable for this reference food.",
        )
    )


def seed():
    records, _ = catalog()
    with store.transaction() as db:
        known = {r["id"] for r in db.rows("select id from foods where kind='reference'")}
        values = []
        for key in records.keys() - known:
            f = food(key, records[key][0])
            values.append(
                (
                    key,
                    "reference",
                    f["group"],
                    f["name"],
                    f["source"],
                    f["source_id"],
                    f["version"],
                    f["updated_at"],
                    *(f["per100"][n] for n in KEYS),
                    f["portion"],
                    store.dump(f),
                )
            )
        if not values:
            return
        columns = (
            "id",
            "kind",
            "group_name",
            "name",
            "source",
            "source_id",
            "version",
            "updated_at",
            *KEYS,
            "default_portion_g",
            "data",
        )
        mark = "?" if store.LOCAL else "%s"
        sql = f"insert into foods ({','.join(columns)}) values ({','.join([mark] * len(columns))}) on conflict(id) do nothing"
        with_cursor = db.conn.cursor()
        try:
            with_cursor.executemany(sql, values)
        finally:
            with_cursor.close()


def results(query, group, known):
    records, index = catalog()
    synonyms = {
        "aubergine": "eggplant",
        "courgette": "zucchini",
        "capsicum": "peppers",
        "prawn": "shrimp",
        "beetroot": "beets",
        "rocket": "arugula",
        "yoghurt": "yogurt",
    }
    terms = words(" ".join(synonyms.get(w, w) for w in words(query)))
    if group not in (None, "", "USDA foods"):
        return []
    if not terms:
        keys = records.keys() if group else records.keys() & known
    else:
        exact_sets = [index.get(t, set()) for t in terms[:-1]]
        last = terms[-1]
        partial = set(index.get(last, ()))
        if len(last) >= 3:
            for tok, ids in index.items():
                if tok.startswith(last):
                    partial.update(ids)
        keys = partial.intersection(*exact_sets)

    def rank(key):
        tokens = records[key][1]
        return (
            key not in known,
            tokens[: len(terms)] != terms,
            not all(t in tokens for t in terms),
            len(tokens),
            records[key][0]["name"],
            key,
        )

    return [food(k, records[k][0]) for k in sorted(keys, key=rank)[:90]]


if __name__ == "__main__":
    store.initialize()
    seed()
