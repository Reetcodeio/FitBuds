"""Label rules, the frozen public holdout and the training split stay apart."""

import csv
import io
import json
import random
from collections import Counter
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from ml import build_dataset, label_rules, near_duplicates, unseen_holdout

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/datasets"
CHICKEN, FISH = "/m/09b5t", "/m/0ch_cf"
FRIED_CHICKEN, FRIES, EGG = "/m/01px4b", "/m/02y6n", "/m/033cnk"


def rows(path):
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


@pytest.fixture(scope="module")
def tax():
    return label_rules.taxonomy()


@pytest.fixture(scope="module")
def index_pairs():
    pairs = {}
    for r in rows(DATA / "openimages-food-index.csv"):
        pairs.setdefault(r["image_id"], set()).add((r["class_id"], r["oi_label"]))
    return pairs


# --- label rules -----------------------------------------------------------------------


def test_photos_labelled_only_chicken_or_fish_are_live_animals_not_food():
    assert label_rules.openimages_photo({("chicken-pieces", CHICKEN)}) == (
        set(),
        {"live-chicken"},
    )
    assert label_rules.openimages_photo({("fish", FISH)}) == (set(), {"live-fish"})
    both = {("chicken-pieces", CHICKEN), ("fish", FISH)}
    assert label_rules.openimages_photo(both) == (set(), {"live-chicken", "live-fish"})


def test_eggs_beside_a_chicken_do_not_make_a_meal():
    food, animals = label_rules.openimages_photo({("chicken-pieces", CHICKEN), ("egg", EGG)})
    assert (food, animals) == (set(), {"live-chicken"})


def test_chicken_or_fish_beside_other_food_is_the_dish():
    food, animals = label_rules.openimages_photo({("fish", FISH), ("french-fries", FRIES)})
    assert (food, animals) == ({"fish", "french-fries"}, set())
    fried = {("chicken-pieces", CHICKEN), ("chicken-pieces", FRIED_CHICKEN)}
    assert label_rules.openimages_photo(fried) == ({"chicken-pieces"}, set())
    assert label_rules.openimages_photo({("egg", EGG)}) == ({"egg"}, set())


def test_nutrition5k_labels_need_a_visible_amount(tax):
    skip = label_rules.recipe_only(tax)
    assert {"cooking-oil", "salt", "cumin", "turmeric"} <= skip
    ingredients = [
        {"name": "salt", "grams": 0.3, "class_id": "salt"},
        {"name": "olive oil", "grams": 12.0, "class_id": "cooking-oil"},
        {"name": "cumin", "grams": 6.0, "class_id": "cumin"},
        {"name": "garlic", "grams": 1.0, "class_id": "garlic"},
        {"name": "spinach", "grams": 2.0, "class_id": "spinach"},
        {"name": "baby spinach", "grams": 4.0, "class_id": "spinach"},
        {"name": "rice", "grams": 90.0, "class_id": "plain-rice"},
        {"name": "parsley", "grams": 0.2, "class_id": None},
    ]
    classes = label_rules.nutrition5k_dish(ingredients, skip)
    assert classes == {"spinach", "plain-rice"}
    assert label_rules.heaviest(ingredients, classes) == "plain-rice"
    assert label_rules.oil_grams(ingredients) == 12.0


# --- taxonomy -----------------------------------------------------------------------------


def test_chicken_dishes_and_live_birds_are_distinct_classes(tax):
    for cid in ("live-chicken", "live-fish"):
        assert tax[cid]["category"] == "Not food"
        assert tax[cid]["nutrition_key"] is None
        assert tax[cid]["tags"] == ["live-animal"]
    assert "hen" in tax["live-chicken"]["aliases"]
    dishes = {c for c, v in tax.items() if "chicken-dish" in v["tags"]}
    assert dishes == {
        "chicken-breast",
        "chicken-pieces",
        "chicken-curry",
        "butter-chicken",
        "tandoori-chicken",
    }
    assert all(
        tax[c]["category"] != "Not food" and tax[c]["nutrition_kind"] != "" for c in dishes
    )
    bird_names = set(tax["live-chicken"]["aliases"]) | {tax["live-chicken"]["name"].lower()}
    for c in dishes:
        assert not bird_names & {a.lower() for a in tax[c]["aliases"]}


def test_reporting_tags_are_consistent(tax):
    assert not [c for c, v in tax.items() if {"healthy", "junk"} <= set(v["tags"])]
    assert tax["salad"]["category"] == "Vegetables"
    for c, v in tax.items():
        assert ("indian" in v["tags"]) == (v["category"] == "Indian dishes"), c
        if v["category"] in ("Fruits", "Vegetables"):
            assert "healthy" in v["tags"], c
    assert {"samosa", "pizza", "soft-drink"} <= {
        c for c, v in tax.items() if "junk" in v["tags"]
    }
    assert len({c for c in tax}) == len(tax)


# --- holdout --------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def holdout():
    index_rows, n5k_rows, tax = unseen_holdout.load_sources()
    fresh, counts = unseen_holdout.build(index_rows, n5k_rows, tax)
    return rows(DATA / "holdout-v1.csv"), fresh, counts


def test_frozen_holdout_matches_the_rules_and_shares_nothing_with_training(holdout):
    frozen, fresh, _ = holdout
    selection = rows(DATA / "selection.csv")
    near = DATA / "near-duplicates.csv"
    assert (
        unseen_holdout.problems(frozen, fresh, selection, rows(near) if near.exists() else ())
        == []
    )


def test_holdout_comes_only_from_evaluation_splits(holdout, index_pairs):
    frozen, _, _ = holdout
    for r in frozen:
        if r["source"] == "openimages":
            assert r["split"] in ("validation", "test")
        else:
            assert (r["source"], r["split"]) == ("nutrition5k", "test")
    for r in frozen:
        classes = set(r["class_ids"].split("|"))
        live = {"live-chicken", "live-fish"}
        if r["review"] == "pending":
            assert classes <= live and r["category"] == "Not food"
        else:
            assert not classes & live
            if r["source"] == "openimages":
                food, animals = label_rules.openimages_photo(index_pairs[r["image_ref"]])
                assert classes == food and not animals


def test_holdout_covers_the_slices_we_report(holdout):
    frozen, _, counts = holdout
    scored = [r for r in frozen if r["review"] != "pending"]
    tags = {}
    for r in scored:
        for t in r["tags"].split("|"):
            tags[t] = tags.get(t, 0) + 1
    for slice_name in ("indian", "mixed", "healthy", "junk", "chicken-dish", "weighed"):
        assert tags.get(slice_name, 0) >= 50, slice_name
    pending = [r for r in frozen if r["review"] == "pending"]
    assert {r["class_ids"] for r in pending} == {"live-chicken", "live-fish"}
    assert len(pending) == 61 and counts["baseline_photos_now_live_animal"] == 1
    summary = json.loads((DATA / "holdout-v1.json").read_text())
    assert summary["photos"] == len(frozen) and summary["pending_review"] == len(pending)


def test_holdout_checks_catch_leaks_training_splits_and_near_duplicates():
    frozen = [
        {"source": "openimages", "image_ref": "a1", "split": "test"},
        {"source": "nutrition5k", "image_ref": "dish_1", "split": "train"},
    ]
    selection = [
        {"source": "openimages", "image_ref": "a1"},
        {"source": "openimages", "image_ref": "t9"},
    ]
    near = [{"holdout_ref": "a1", "other_ref": "t9", "other_set": "train", "distance": "3"}]
    found = unseen_holdout.problems(frozen, frozen, selection, near)
    assert len(found) == 3
    assert any("selection.csv" in f for f in found)
    assert any("training split" in f for f in found)
    assert any("near duplicates" in f for f in found)


def test_freeze_never_overwrites(tmp_path):
    out = tmp_path / "holdout.csv"
    out.write_text("frozen")
    with pytest.raises(FileExistsError):
        unseen_holdout.write([], {}, out)


# --- review of the pending photos ----------------------------------------------------------


@pytest.fixture(scope="module")
def review():
    return rows(DATA / "holdout-v1-review.csv")


def test_every_pending_photo_has_one_valid_decision(holdout, review, tax):
    frozen, _, _ = holdout
    assert unseen_holdout.review_problems(frozen, review, tax) == []
    pending = sorted(r["image_ref"] for r in frozen if r["review"] == "pending")
    assert sorted(d["image_ref"] for d in review) == pending
    assert all(d["note"] and d["preliminary"] and d["evidence"] for d in review)
    summary = unseen_holdout.review_summary(frozen, review, tax)
    assert summary["decisions"] == {"exclude": 16, "label": 45}
    assert summary["labelled_as"] == {
        "fish": 3,
        "live-chicken": 20,
        "live-fish": 13,
        "not-food": 9,
    }
    assert (summary["scored_now"], summary["still_pending"], summary["excluded"]) == (
        2245,
        0,
        16,
    )


TURKEY_SOURCES = {
    "e5c370a26bd582d0": ("Turkey", "https://www.flickr.com/photos/gavinmusic/5209786530"),
    "891f2cef05da50f6": (
        "Thanksgiving Turkey",
        "https://www.flickr.com/photos/barelyfitz/1476560/",
    ),
    "3d9a01738500589d": (
        "Roasted pastured turkey",
        "https://www.flickr.com/photos/nourishingcook/8210351914",
    ),
}


def test_each_roast_turkey_cites_its_own_source_title_and_link(review):
    by_ref = {d["image_ref"]: d for d in review}
    assert {ref for ref, d in by_ref.items() if "https://" in d["evidence"]} == set(
        TURKEY_SOURCES
    )
    for ref, (title, link) in TURKEY_SOURCES.items():
        d = by_ref[ref]
        assert (d["decision"], d["class_ids"]) == ("exclude", "")
        assert f"title '{title}'" in d["evidence"] and link in d["evidence"]
        assert d["evidence"].count("title '") == 1 and d["evidence"].count("https://") == 1
        assert "full-size photo" in d["evidence"] and "turkey" in d["note"]


def test_review_keeps_live_animals_apart_from_edible_chicken_and_fish(holdout, review, tax):
    frozen, _, _ = holdout
    for r in unseen_holdout.effective_rows(frozen, review, tax):
        classes = set(r["class_ids"].split("|"))
        not_food = {c for c in classes if tax[c]["category"] == "Not food"}
        assert not not_food or not_food == classes, r["image_ref"]
        assert r["category"] == tax[r["primary_class"]]["category"]
        if r["review"] == "confirmed" and not not_food:
            assert r["source"] == "openimages" and classes == {"fish"}


def test_review_applies_without_touching_the_frozen_rows(holdout, review, tax):
    frozen, _, _ = holdout
    before = [dict(r) for r in frozen]
    effective = unseen_holdout.effective_rows(frozen, review, tax)
    assert frozen == before
    by_ref = {r["image_ref"]: r for r in effective}
    for d in review:
        if d["decision"] == "exclude":
            assert d["image_ref"] not in by_ref
        elif d["decision"] == "pending":
            assert by_ref[d["image_ref"]]["review"] == "pending"
        else:
            r = by_ref[d["image_ref"]]
            assert (r["review"], r["class_ids"]) == ("confirmed", d["class_ids"])
    assert [r for r in effective if r["review"] == ""] == [
        r for r in frozen if r["review"] != "pending"
    ]


def test_review_checks_catch_bad_decisions(tax):
    frozen = [
        {"image_ref": "p1", "review": "pending"},
        {"image_ref": "p2", "review": "pending"},
        {"image_ref": "s1", "review": ""},
    ]

    def d(ref, decision, classes="", evidence="full-size photo"):
        return {
            "image_ref": ref,
            "decision": decision,
            "class_ids": classes,
            "evidence": evidence,
            "note": "x",
        }

    good = [d("p1", "label", "fish"), d("p2", "label", "live-chicken")]
    assert unseen_holdout.review_problems(frozen, good, tax) == []
    cases = [
        ([d("s1", "label", "fish")], "not a pending photo"),
        ([d("zz", "exclude")], "not a pending photo"),
        ([d("p1", "keep")], "unknown decision"),
        ([d("p1", "exclude", "fish")], "takes no classes"),
        ([d("p1", "label")], "needs known classes"),
        ([d("p1", "label", "dragon-meat")], "needs known classes"),
        ([d("p1", "label", "live-chicken|chicken-pieces")], "never share"),
        ([d("p1", "label", "live-fish|fish")], "never share"),
        ([d("p1", "label", "not-food|fish")], "never share"),
        ([d("p1", "exclude"), d("p1", "pending")], "reviewed 2 times"),
        ([d("p1", "exclude", evidence=" ")], "needs evidence"),
    ]
    for decisions, expected in cases:
        found = unseen_holdout.review_problems(frozen, decisions, tax)
        assert len(found) == 1 and expected in found[0], (decisions, found)


def test_plan_counts_follow_the_review(holdout, review, tax):
    frozen, _, _ = holdout
    held, keys = build_dataset.holdout_counts(
        DATA / "holdout-v1.csv", DATA / "holdout-v1-review.csv"
    )
    effective = unseen_holdout.effective_rows(frozen, review, tax)
    assert held == Counter(
        c for r in effective if r["review"] != "pending" for c in r["class_ids"].split("|")
    )
    assert keys == {(r["source"], r["image_ref"]) for r in frozen}
    plan = json.loads((DATA / "plan.json").read_text())
    assert plan["holdout_per_class"] == {c: held.get(c, 0) for c in plan["holdout_per_class"]}


def test_near_duplicate_coverage_is_complete_only_when_everything_was_compared():
    frozen = [{"source": "openimages"}] * 3 + [{"source": "nutrition5k"}] * 2
    run = {
        "run_date": "2026-12-21",
        "recorded_by": "t",
        "openimages_holdout_photos": "3",
        "nutrition5k_holdout_photos": "0",
        "train_photos": "0",
        "max_distance": "6",
        "holdout_pairs": "0",
        "train_pairs": "0",
    }
    lines, complete = unseen_holdout.near_coverage([run], frozen, 10)
    assert not complete and "NOT complete" in lines[-1]
    assert "nutrition5k holdout 0 of 2" in lines[0] and "training 0 of 10" in lines[0]
    assert not unseen_holdout.near_coverage([], frozen, 10)[1]
    no_train = dict(run, nutrition5k_holdout_photos="2")
    assert not unseen_holdout.near_coverage([no_train], frozen, 10)[1]
    assert unseen_holdout.near_coverage([run, dict(no_train, train_photos="10")], frozen, 10)[1]


def test_recorded_runs_and_reports_agree_on_near_duplicate_coverage(holdout):
    frozen, _, _ = holdout
    runs = rows(DATA / "near-duplicate-runs.csv")
    plan = json.loads((DATA / "plan.json").read_text())
    assert plan["near_duplicate_runs"] == len(runs)
    checked = max((int(r["train_photos"]) for r in runs), default=0)
    assert plan["training_photos_checked_for_near_duplicates"] == checked
    _, complete = unseen_holdout.near_coverage(runs, frozen, plan["selected_images"])
    report = (ROOT / "docs/dataset-coverage.md").read_text()
    if checked < plan["selected_images"]:
        assert not complete and "not ruled out yet" in report


# --- training selection ------------------------------------------------------------------


def test_selection_holds_only_training_photos_with_food_labels(index_pairs, tax):
    selection = rows(DATA / "selection.csv")
    keys = unseen_holdout.holdout_keys()
    skip = label_rules.recipe_only(tax)
    for r in selection:
        assert r["split"] == "train", r
        assert (r["source"], r["image_ref"]) not in keys
        classes = set(r["class_ids"].split("|"))
        assert not classes & {"live-chicken", "live-fish", "not-food"}
        if r["source"] == "openimages":
            assert classes == label_rules.openimages_photo(index_pairs[r["image_ref"]])[0]
        if r["source"] == "nutrition5k":
            assert not classes & skip
    plan = json.loads((DATA / "plan.json").read_text())
    assert plan["selected_images"] == len(selection)
    scored = [r for r in rows(DATA / "holdout-v1.csv") if r["review"] != "pending"]
    assert plan["set_aside"]["holdout"] == len(scored)


def test_plan_orders_counts_by_size_then_name_never_by_hash():
    plan = json.loads((DATA / "plan.json").read_text())
    for key in ("per_source", "ingredient_labels_dropped"):
        items = list(plan[key].items())
        assert items == sorted(items, key=lambda kv: (-kv[1], kv[0])), key


def test_training_pool_sets_aside_holdout_other_splits_and_near_duplicates():
    def item(split):
        return {"classes": {"pizza"}, "split": split, "weighed": False, "boxes": False}

    items = {
        ("openimages", "keep"): item("train"),
        ("openimages", "held"): item("test"),
        ("openimages", "val"): item("validation"),
        ("openimages", "dupe"): item("train"),
        ("extra", "nosplit"): item(""),
    }
    pool, aside = build_dataset.training_pool(
        items, {("openimages", "held")}, {"dupe"}, ("train",)
    )
    assert set(pool) == {("openimages", "keep"), ("extra", "nosplit")}
    assert dict(aside) == {
        "holdout": 1,
        "validation_or_test_split": 1,
        "near_duplicate_of_holdout": 1,
    }


def test_household_gaps_skip_recipe_only_classes():
    classes = [
        {"id": "roti", "name": "Roti", "category": "Indian dishes"},
        {"id": "pizza", "name": "Pizza", "category": "Snacks"},
        {"id": "salt", "name": "Salt", "category": "Spices and staples"},
    ]
    gaps = build_dataset.household_gaps(
        classes, {"roti": 30, "pizza": 3000}, {"roti": 3, "pizza": 4}, 150, {"salt"}
    )
    assert gaps == {
        "Indian dishes": [
            {
                "id": "roti",
                "name": "Roti",
                "train": 30,
                "holdout": 3,
                "for": "training and evaluation",
            }
        ],
        "Snacks": [
            {"id": "pizza", "name": "Pizza", "train": 3000, "holdout": 4, "for": "evaluation"}
        ],
    }


# --- near duplicates -----------------------------------------------------------------------


def picture(seed):
    rng = random.Random(seed)
    im = Image.new(
        "RGB", (320, 240), (rng.randrange(256), rng.randrange(256), rng.randrange(256))
    )
    draw = ImageDraw.Draw(im)
    for _ in range(12):
        x, y = rng.randrange(300), rng.randrange(220)
        colour = (rng.randrange(256), rng.randrange(256), rng.randrange(256))
        draw.ellipse(
            (x, y, x + rng.randrange(20, 120), y + rng.randrange(20, 120)), fill=colour
        )
    return im


def reencoded(im, scale, quality):
    small = im.resize((int(im.width * scale), int(im.height * scale)))
    buf = io.BytesIO()
    small.save(buf, "JPEG", quality=quality)
    return Image.open(io.BytesIO(buf.getvalue()))


def test_dhash_matches_resized_copies_but_not_other_photos():
    original = near_duplicates.dhash(picture(1))
    copy = near_duplicates.dhash(reencoded(picture(1), 0.5, 70))
    other = near_duplicates.dhash(picture(2))
    assert near_duplicates.hamming(original, copy) <= near_duplicates.MAX_DISTANCE
    assert near_duplicates.hamming(original, other) > near_duplicates.MAX_DISTANCE


def test_close_pairs_equals_brute_force():
    rng = random.Random(3)
    right = {f"r{i}": rng.getrandbits(64) for i in range(300)}
    left = {}
    for i in range(60):
        base = right[f"r{i}"]
        flips = rng.sample(range(64), rng.randrange(0, 10))
        for bit in flips:
            base ^= 1 << bit
        left[f"l{i}"] = base
    found = near_duplicates.close_pairs(left, right, 6)
    brute = sorted(
        (a, b, near_duplicates.hamming(x, y))
        for a, x in left.items()
        for b, y in right.items()
        if near_duplicates.hamming(x, y) <= 6
    )
    assert found == brute and found


def test_find_reports_holdout_pairs_once_and_folders_hash(tmp_path):
    for name, seed, scale in (("h1", 1, 1.0), ("h2", 1, 0.6), ("h3", 5, 1.0), ("t1", 5, 0.5)):
        folder = tmp_path / ("train" if name.startswith("t") else "holdout")
        folder.mkdir(exist_ok=True)
        reencoded(picture(seed), scale, 85).save(folder / f"{name}.jpg")
    (tmp_path / "holdout.csv").write_text(
        "source,image_ref\nopenimages,h1\nopenimages,h2\nnutrition5k,h3\n"
    )
    (tmp_path / "selection.csv").write_text("source,image_ref\nopenimages,t1\n")
    holdout = near_duplicates.hash_folder(tmp_path / "holdout")
    train = near_duplicates.hash_folder(tmp_path / "train")
    found = near_duplicates.find(holdout, train)
    assert [(r["holdout_ref"], r["other_ref"], r["other_set"]) for r in found] == [
        ("h3", "t1", "train"),
        ("h1", "h2", "holdout"),
    ]
    assert build_dataset.near_duplicate_refs(tmp_path / "missing.csv") == set()
    out = tmp_path / "pairs.csv"
    near_duplicates.main(
        [
            "--holdout",
            str(tmp_path / "holdout"),
            "--train",
            str(tmp_path / "train"),
            "--out",
            str(out),
            "--runs",
            str(tmp_path / "runs.csv"),
            "--holdout-csv",
            str(tmp_path / "holdout.csv"),
            "--selection",
            str(tmp_path / "selection.csv"),
            "--recorded-by",
            "test",
        ]
    )
    assert build_dataset.near_duplicate_refs(out) == {"t1"}
    (run,) = rows(tmp_path / "runs.csv")
    counted = [run[k] for k in near_duplicates.RUN_FIELDS[2:]]
    assert counted == ["2", "1", "1", "6", "1", "1"] and run["recorded_by"] == "test"
