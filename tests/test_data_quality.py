"""Label rules, the frozen public holdout and the training split stay apart."""

import csv
import hashlib
import io
import json
import random
from collections import Counter
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from ml import build_dataset, label_rules, near_duplicates, photo_pairs, unseen_holdout
from ml.sources import nutrition5k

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
def built():
    sources = unseen_holdout.load_sources()
    return {v: unseen_holdout.build_version(v, *sources) for v in unseen_holdout.VERSIONS}


@pytest.fixture(scope="module", params=unseen_holdout.VERSIONS)
def holdout(request, built):
    fresh, counts = built[request.param]
    return rows(DATA / f"holdout-{request.param}.csv"), fresh, counts


@pytest.fixture(scope="module")
def photos():
    return nutrition5k.overhead_photos()


def test_holdout_v1_is_still_the_file_that_was_frozen():
    frozen = {
        "holdout-v1.csv": "aedbf7b13f2b4d206c95864e3ec2a6a73c3d49723fed7b93a8b3ffc927d0473a",
        "holdout-v1.json": "eb24fe3d44eb2ffc86ff1550e0dcea7b6014fb0c830e3f502cc9108691ecdc82",
        "holdout-v1-review.csv": (
            "237a594b4636456221d62f2e812480d9b32dac683bfcad537007669485e84b83"
        ),
    }
    for name, sha in frozen.items():
        assert hashlib.sha256((DATA / name).read_bytes()).hexdigest() == sha, name


def test_holdout_v2_is_v1_without_the_missing_photos_plus_cafe_2(photos, tax):
    v1 = {r["image_ref"]: r for r in rows(DATA / "holdout-v1.csv")}
    v2 = {r["image_ref"]: r for r in rows(DATA / "holdout-v2.csv")}
    gone, new = v1.keys() - v2.keys(), v2.keys() - v1.keys()
    assert gone == set(unseen_holdout.without_photo(v1.values(), photos)) and len(gone) == 186
    assert unseen_holdout.without_photo(v2.values(), photos) == []
    assert all(v1[k] == v2[k] for k in v1.keys() & v2.keys())
    # Every Cafe 2 dish with a photo and a visible class, so nobody picked among them.
    skip = label_rules.recipe_only(tax)
    cafe2 = {
        r["dish_id"]
        for r in rows(DATA / "nutrition5k-dishes.csv")
        if r["cafe"] == "cafe2"
        and r["dish_id"] in photos
        and label_rules.nutrition5k_dish(json.loads(r["ingredients"]), skip)
    }
    assert new == cafe2 and len(new) == 204
    assert {v2[k]["split"] for k in new} == {"cafe2"}
    assert all(float(v2[k]["kcal"]) > 0 and float(v2[k]["grams"]) > 0 for k in new)


def test_frozen_holdout_matches_the_rules_and_shares_nothing_with_training(holdout):
    frozen, fresh, _ = holdout
    selection, pairs = (
        rows(DATA / "selection.csv"),
        photo_pairs.read_csv(unseen_holdout.NEAR_PAIRS),
    )
    assert unseen_holdout.problems(frozen, fresh, selection, pairs) == []


def test_holdout_comes_only_from_evaluation_splits(holdout, index_pairs):
    frozen, _, _ = holdout
    for r in frozen:
        if r["source"] == "openimages":
            assert r["split"] in ("validation", "test")
        else:
            assert r["source"] == "nutrition5k" and r["split"] in ("test", "cafe2")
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
    frozen, fresh, counts = holdout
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
    version = "v2" if any(r["split"] == "cafe2" for r in frozen) else "v1"
    summary = json.loads((DATA / f"holdout-{version}.json").read_text())
    assert summary["version"] == version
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
    near = [
        {"holdout_ref": "a1", "other_ref": "t9", "other_set": "train", "verdict": "confirmed"}
    ]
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
    assert (summary["still_pending"], summary["excluded"]) == (0, 16)
    assert summary["scored_now"] == len(frozen) - 16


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


def test_plan_counts_follow_the_review(review, tax):
    frozen = rows(unseen_holdout.HOLDOUT)
    pairs = photo_pairs.read_csv(unseen_holdout.NEAR_PAIRS)
    held, keys = build_dataset.holdout_counts(
        unseen_holdout.HOLDOUT, unseen_holdout.REVIEW, pairs
    )
    effective = unseen_holdout.effective_rows(frozen, review, tax)
    skip = photo_pairs.repeats(pairs, photo_pairs.labels(effective))
    assert held == Counter(
        c
        for r in effective
        if r["review"] != "pending" and r["image_ref"] not in skip
        for c in r["class_ids"].split("|")
    )
    assert keys == {(r["source"], r["image_ref"]) for r in frozen}
    plan = json.loads((DATA / "plan.json").read_text())
    assert plan["holdout"] == unseen_holdout.HOLDOUT.name
    assert plan["holdout_per_class"] == {c: held.get(c, 0) for c in plan["holdout_per_class"]}


# --- what has been compared ----------------------------------------------------------------


def pair(a, b, which="train", verdict="confirmed", review="", distance=0):
    return {
        "holdout_ref": a,
        "other_ref": b,
        "other_set": which,
        "other_source": "nutrition5k",
        "distance": distance,
        "distance_256": 0,
        "verdict": verdict,
        "review": review,
    }


def held_row(ref, classes="pizza", grams="100.0"):
    return {
        "source": "nutrition5k",
        "image_ref": ref,
        "class_ids": classes,
        "grams": grams,
    }


def test_coverage_is_complete_only_when_every_photo_is_hashed_and_no_pair_waits():
    held = [held_row("h1"), held_row("h2", "pasta")]
    chosen = [{"source": "openimages", "image_ref": "t1"}]
    hashes = [
        {"source": s, "image_ref": r, "dhash": "0" * 16}
        for s, r in (("nutrition5k", "h1"), ("nutrition5k", "h2"), ("openimages", "t1"))
    ]

    def coverage(hash_rows, pairs=()):
        return unseen_holdout.near_coverage(hash_rows, pairs, held, chosen)

    assert coverage(hashes)[1] and coverage(hashes)[0][-1].endswith("check: complete")
    for i in range(3):
        lines, complete = coverage(hashes[:i] + hashes[i + 1 :])
        assert not complete and "NOT complete; 1 photos not hashed" in lines[-1]
    # The right number of hashes is not enough: they must be of these photos.
    other = [*hashes[:2], {"source": "openimages", "image_ref": "t9", "dhash": "0" * 16}]
    assert not coverage(other)[1]
    assert not coverage(hashes, [pair("h1", "t1", verdict="look")])[1]
    assert coverage(hashes, [pair("h1", "t1", verdict="look", review="different")])[1]
    # Two holdout plates with different labels are both scored whatever they look like.
    assert coverage(hashes, [pair("h1", "h2", "holdout", "look")])[1]


def test_a_review_overrides_the_hash_and_only_real_copies_leave_training():
    pairs = [
        pair("h1", "copy"),
        pair("h1", "not-a-copy", review="different"),
        pair("h1", "unsure", verdict="look"),
        pair("h1", "seen-same", verdict="look", review="same"),
        pair("h1", "h2", "holdout"),
    ]
    assert photo_pairs.training_copies(pairs) == {"copy", "seen-same"}
    with pytest.raises(ValueError):
        photo_pairs.is_copy(pair("h1", "t", review="maybe"))


def test_repeats_inside_the_holdout_need_the_same_labels():
    label = photo_pairs.labels(
        [held_row("a"), held_row("b"), held_row("c", grams="140.0"), held_row("d")]
    )
    pairs = [
        pair("a", "b", "holdout"),
        pair("a", "c", "holdout"),  # the same plate, weighed again with more food
        pair("b", "d", "holdout"),  # b is already left out, so d still counts
    ]
    assert photo_pairs.repeats(pairs, label) == {"b"}


def test_pairs_file_must_agree_with_the_hashes():
    held = [held_row("h1")]
    hashes = [
        {"source": "nutrition5k", "image_ref": "h1", "dhash": f"{0:016x}"},
        {"source": "openimages", "image_ref": "t1", "dhash": f"{7:016x}"},
        {"source": "openimages", "image_ref": "t2", "dhash": f"{2**40 - 1:016x}"},
    ]
    good = pair("h1", "t1", distance="3")
    assert unseen_holdout.pair_problems([good], hashes, held) == []
    assert "1 pairs missing" in unseen_holdout.pair_problems([], hashes, held)[0]
    extra = [good, pair("h1", "t2", distance="5")]
    assert "1 extra" in unseen_holdout.pair_problems(extra, hashes, held)[0]
    assert (
        "disagrees" in unseen_holdout.pair_problems([dict(good, distance="2")], hashes, held)[0]
    )
    assert (
        "review must" in unseen_holdout.pair_problems([dict(good, review="x")], hashes, held)[0]
    )


def test_reports_agree_on_near_duplicate_coverage():
    plan = json.loads((DATA / "plan.json").read_text())
    hashed = {
        (r["source"], r["image_ref"]) for r in photo_pairs.read_csv(unseen_holdout.NEAR_HASHES)
    }
    chosen = {(r["source"], r["image_ref"]) for r in rows(DATA / "selection.csv")}
    checked = plan["training_photos_checked_for_near_duplicates"]
    assert checked == len(chosen & hashed)
    report = (ROOT / "docs/dataset-coverage.md").read_text()
    assert ("not ruled out yet" in report) == (checked < plan["selected_images"])


# --- training selection ------------------------------------------------------------------


def test_selection_holds_only_training_photos_with_food_labels(index_pairs, tax, photos):
    selection = rows(DATA / "selection.csv")
    keys = unseen_holdout.holdout_keys()
    keys |= unseen_holdout.holdout_keys(DATA / "holdout-v1.csv")
    skip = label_rules.recipe_only(tax)
    for r in selection:
        assert r["split"] == "train", r
        assert (r["source"], r["image_ref"]) not in keys
        classes = set(r["class_ids"].split("|"))
        assert not classes & {"live-chicken", "live-fish", "not-food"}
        if r["source"] == "openimages":
            assert classes == label_rules.openimages_photo(index_pairs[r["image_ref"]])[0]
        if r["source"] == "nutrition5k":
            assert not classes & skip and r["image_ref"] in photos
    plan = json.loads((DATA / "plan.json").read_text())
    assert plan["selected_images"] == len(selection)
    scored = [r for r in rows(unseen_holdout.HOLDOUT) if r["review"] != "pending"]
    assert plan["set_aside"]["holdout"] == len(scored)
    assert plan["set_aside"]["nutrition5k_without_overhead_photo"] == 1217


def test_plan_orders_counts_by_size_then_name_never_by_hash():
    plan = json.loads((DATA / "plan.json").read_text())
    for key in ("per_source", "ingredient_labels_dropped"):
        items = list(plan[key].items())
        assert items == sorted(items, key=lambda kv: (-kv[1], kv[0])), key


def test_training_pool_sets_aside_the_holdout_and_other_splits():
    def item(split):
        return {"classes": {"pizza"}, "split": split, "weighed": False, "boxes": False}

    items = {
        ("openimages", "keep"): item("train"),
        ("openimages", "held"): item("test"),
        ("openimages", "val"): item("validation"),
        ("extra", "nosplit"): item(""),
    }
    pool, aside = build_dataset.training_pool(items, {("openimages", "held")}, ("train",))
    assert set(pool) == {("openimages", "keep"), ("extra", "nosplit")}
    assert dict(aside) == {"holdout": 1, "validation_or_test_split": 1}


def test_copies_lost_photos_and_missing_photos_are_only_ever_taken_out():
    keep, copy, lost, video = (("nutrition5k", x) for x in ("keep", "copy", "lost", "video"))
    chosen = {keep, copy, lost, video}
    left, why = build_dataset.leave_out(
        chosen, {"copy", "video", "elsewhere"}, {lost, copy, ("openimages", "x")}, {video}
    )
    assert left == {keep}
    assert why == {
        "nutrition5k_without_overhead_photo": 1,
        "near_duplicate_of_holdout": 1,
        "lost_by_host": 1,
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


def test_run_writes_hashes_pairs_and_sheet_and_keeps_reviews(tmp_path):
    for name, seed, scale in (("h1", 1, 1.0), ("h2", 1, 0.6), ("h3", 5, 1.0), ("t1", 5, 0.5)):
        folder = tmp_path / ("train" if name.startswith("t") else "holdout")
        folder.mkdir(exist_ok=True)
        reencoded(picture(seed), scale, 85).save(folder / f"{name}.jpg")
    # Left over from an older selection: not listed, so not compared.
    reencoded(picture(1), 0.5, 85).save(tmp_path / "train/old.jpg")
    (tmp_path / "holdout.csv").write_text(
        "source,image_ref,class_ids,grams\n"
        "openimages,h1,pizza,\nopenimages,h2,pizza,\nnutrition5k,h3,pasta,90.0\n"
    )
    (tmp_path / "selection.csv").write_text("source,image_ref\nopenimages,t1\n")
    names = ("holdout", "train", "out", "hashes", "runs", "sheet", "holdout-csv", "selection")
    files = {
        "out": "pairs.csv",
        "hashes": "hashes.csv",
        "runs": "runs.csv",
        "sheet": "sheet/pairs.html",
        "holdout-csv": "holdout.csv",
        "selection": "selection.csv",
    }
    args = [x for n in names for x in (f"--{n}", str(tmp_path / files.get(n, n)))]
    near_duplicates.main([*args, "--recorded-by", "test"])
    found = rows(tmp_path / "pairs.csv")
    assert list(found[0]) == photo_pairs.PAIR_FIELDS
    assert [
        (p["holdout_ref"], p["other_ref"], p["other_set"], p["verdict"]) for p in found
    ] == [
        ("h3", "t1", "train", "confirmed"),
        ("h1", "h2", "holdout", "confirmed"),
    ]
    hashes = rows(tmp_path / "hashes.csv")
    assert [h["image_ref"] for h in hashes] == ["h1", "h2", "h3", "t1"]
    frozen, chosen = rows(tmp_path / "holdout.csv"), rows(tmp_path / "selection.csv")
    assert unseen_holdout.pair_problems(found, hashes, frozen) == []
    lines, complete = unseen_holdout.near_coverage(hashes, found, frozen, chosen)
    assert complete and "1 training photos are copies, openimages 1" in lines[2]
    assert "1 repeats scored once" in lines[2]
    (run,) = rows(tmp_path / "runs.csv")
    counted = [run[k] for k in near_duplicates.RUN_FIELDS[2:]]
    assert counted == ["2", "1", "1", "6", "1", "1"] and run["recorded_by"] == "test"
    sheet = (tmp_path / "sheet/pairs.html").read_text()
    assert sheet.count("<figure>") == 2 and 'src="../train/t1.jpg"' in sheet
    # A person says otherwise; running again must not lose that.
    assert build_dataset.near_duplicate_refs(tmp_path / "pairs.csv") == {"t1"}
    found[0]["review"] = "different"
    near_duplicates.write_csv(tmp_path / "pairs.csv", photo_pairs.PAIR_FIELDS, found)
    near_duplicates.main([*args, "--workers", "2"])
    assert rows(tmp_path / "pairs.csv") == found and rows(tmp_path / "hashes.csv") == hashes
    assert build_dataset.near_duplicate_refs(tmp_path / "pairs.csv") == set()
    assert build_dataset.near_duplicate_refs(tmp_path / "missing.csv") == set()
