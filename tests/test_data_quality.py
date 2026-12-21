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
    near = [{"holdout_ref": "a1", "other_ref": "t9", "other_set": "train", "review": "same"}]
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


def record(source, ref, bits=0, md5="a" * 32, md5_from="host"):
    return {
        "source": source,
        "image_ref": ref,
        "bytes": "10",
        "md5": md5,
        "md5_from": md5_from,
        "sha256": "b" * 64,
        "dhash": f"{bits:016x}",
    }


def by_key(*records):
    return {(r["source"], r["image_ref"]): r for r in records}


@pytest.fixture
def small_check(monkeypatch):
    """near_coverage over two holdout photos and two training photos, approved as a list."""
    held = [dict(held_row("h1"), split="test"), dict(held_row("h2", "pasta"), split="cafe2")]
    chosen = [{"source": "openimages", "image_ref": r} for r in ("t1", "t2")]
    approved = unseen_holdout.plan_digest(held, [("openimages", "t1"), ("openimages", "t2")])
    monkeypatch.setattr(unseen_holdout, "PLAN_SHA256", approved)
    monkeypatch.setattr(unseen_holdout, "PLAN_PHOTOS", 4)
    full = by_key(
        record("nutrition5k", "h1"),
        record("nutrition5k", "h2"),
        record("openimages", "t1"),
        record("openimages", "t2", md5_from="file"),
    )

    def run(records=full, pairs=(), selection=chosen, **kw):
        lines, complete = unseen_holdout.near_coverage(records, pairs, held, selection, **kw)
        assert lines[-1].endswith("check: complete") == complete
        return lines, complete

    run.full, run.chosen = full, chosen
    return run


def test_coverage_needs_a_record_of_every_photo_on_the_approved_list(small_check):
    lines, complete = small_check()
    assert complete and "4 of 4 photos accounted for" in lines[2]
    assert "3 match their host's MD5, 1 have no published MD5" in lines[2]
    for key in small_check.full:
        rest = {k: r for k, r in small_check.full.items() if k != key}
        lines, complete = small_check(rest)
        assert not complete and "NOT complete; 1 photos not processed" in lines[-1]
    # The right number of records is not enough: they must be of these photos.
    other = {k: r for k, r in small_check.full.items() if k[1] != "t2"}
    other |= by_key(record("openimages", "t9"))
    assert not small_check(other)[1]
    # A shorter selection cannot make an unfinished check look finished.
    rest = {k: r for k, r in small_check.full.items() if k[1] != "t2"}
    lines, complete = small_check(rest, selection=small_check.chosen[:1])
    assert not complete and "not the approved list" in lines[-1]
    # A copy that plan dropped still counts by its record; a lost photo by its entry.
    assert small_check(selection=small_check.chosen[:1])[1]
    gone = {("openimages", "t2")}
    lines, complete = small_check(rest, selection=small_check.chosen[:1], lost=gone)
    assert complete and "1 of them lost by their host" in lines[2]
    assert not small_check(rest, lost=gone)[1]  # still selected: plan has not run


def test_coverage_is_not_complete_with_a_wrong_checksum_or_another_problem(small_check):
    listed = {"h1": {"md5": "a" * 32}, "h2": {"md5": "a" * 32}}
    assert small_check(listed=listed)[1]
    lines, complete = small_check(listed=listed | {"h2": {"md5": "c" * 32}})
    assert not complete and "1 records differ from the bucket's MD5, e.g. h2" in lines[-1]
    lines, complete = small_check(blocked=True)
    assert not complete and "the problems above" in lines[-1]


def test_only_a_final_answer_from_the_host_counts_as_lost():
    found = [
        {"source": "openimages", "image_ref": s or "blank", "status": s}
        for s in ("404", "410", "undecodable", "403", "503", "")
    ]
    lost = {ref for _, ref in unseen_holdout.lost_photos(found)}
    assert lost == {"404", "410", "undecodable"}


def test_every_pair_that_could_change_something_waits_for_a_person(small_check):
    label = photo_pairs.labels([held_row("h1"), held_row("h3")])
    for verdict in ("confirmed", "look"):
        for which, other in (("train", "t1"), ("holdout", "h3")):
            assert photo_pairs.needs_look(pair("h1", other, which, verdict), label)
        lines, complete = small_check(pairs=[pair("h1", "t1", verdict=verdict)])
        assert not complete and "1 pairs waiting for a review" in lines[-1]
        for answer in ("same", "different"):
            reviewed = pair("h1", "t1", verdict=verdict, review=answer)
            assert small_check(pairs=[reviewed])[1]
    # Two holdout plates with different labels are both scored whatever they look like.
    assert small_check(pairs=[pair("h1", "h2", "holdout", "look")])[1]


def test_records_cut_short_or_malformed_do_not_count(tmp_path):
    path = tmp_path / "records.csv"
    good = [record("openimages", f"t{i}", i) for i in range(3)]
    photo_pairs.write_csv(path, photo_pairs.RECORD_FIELDS, good)
    assert photo_pairs.read_records(path) == by_key(*good)
    whole = path.read_bytes()
    for cut in range(3, len(whole.splitlines()[-1]) + 2):  # a crash can stop anywhere
        path.write_bytes(whole[:-cut])
        assert photo_pairs.read_records(path) == by_key(*good[:2]), cut
    for bad in ({"md5": "A" * 32}, {"sha256": ""}, {"bytes": "x"}, {"md5_from": "me"}):
        photo_pairs.write_csv(path, photo_pairs.RECORD_FIELDS, [good[0] | bad])
        assert photo_pairs.read_records(path) == {}
    path.write_text("source,image_ref,dhash\nopenimages,t1,0000000000000000\n")
    assert photo_pairs.read_records(path) == {}


def test_only_a_person_can_call_a_pair_a_copy():
    pairs = [
        pair("h1", "hash-says-so"),
        pair("h1", "not-a-copy", review="different"),
        pair("h1", "unsure", verdict="look"),
        pair("h1", "seen-same", verdict="look", review="same"),
        pair("h1", "h2", "holdout", review="same"),
    ]
    assert photo_pairs.training_copies(pairs) == {"seen-same"}
    with pytest.raises(ValueError):
        photo_pairs.is_copy(pair("h1", "t", review="maybe"))


def test_repeats_inside_the_holdout_need_the_same_labels():
    label = photo_pairs.labels(
        [held_row("a"), held_row("b"), held_row("c", grams="140.0"), held_row("d")]
    )
    pairs = [
        pair("a", "b", "holdout", review="same"),
        pair("a", "c", "holdout", review="same"),  # one plate, weighed again with more food
        pair("b", "d", "holdout", review="same"),  # b is already out, so d still counts
        pair("a", "d", "holdout"),  # nobody has looked yet
    ]
    assert photo_pairs.repeats(pairs, label) == {"b"}


def test_pairs_file_must_agree_with_the_hashes():
    def problems(*pairs):
        return unseen_holdout.pair_problems(pairs, records, [held_row("h1")])

    records = by_key(
        record("nutrition5k", "h1", 0),
        record("openimages", "t1", 7),
        record("openimages", "t2", 2**40 - 1),
    )
    good = pair("h1", "t1", distance="3")
    assert problems(good) == []
    assert "1 pairs missing" in problems()[0]
    assert "1 extra" in problems(good, pair("h1", "t2", distance="5"))[0]
    assert "disagrees" in problems(dict(good, distance="2"))[0]
    assert unseen_holdout.bad_reviews([good, dict(good, review="same")]) == []
    assert "review must" in unseen_holdout.bad_reviews([dict(good, review="x")])[0]


def test_the_approved_list_is_still_the_one_being_compared():
    sha = "370d9170867a8960c71f45893ac11033b0996c4753de466788de062faf5050a5"
    assert hashlib.sha256((DATA / "holdout-v2.csv").read_bytes()).hexdigest() == sha
    # After the check, copies leave the selection and lost photos are listed; nothing else may.
    held = unseen_holdout.holdout_keys()
    training = {(r["source"], r["image_ref"]) for r in rows(DATA / "selection.csv")}
    training |= set(photo_pairs.read_records(unseen_holdout.NEAR_RECORDS))
    training |= unseen_holdout.lost_photos(photo_pairs.read_csv(unseen_holdout.UNAVAILABLE))
    assert len(held | training) == unseen_holdout.PLAN_PHOTOS
    digest = unseen_holdout.plan_digest(rows(unseen_holdout.HOLDOUT), training - held)
    assert digest == unseen_holdout.PLAN_SHA256


def test_check_says_complete_only_for_the_whole_real_list(tmp_path, photos, capsys):
    """The command itself, on the approved list with made-up hashes."""
    rng = random.Random(11)
    held = unseen_holdout.holdout_keys()
    selection = rows(DATA / "selection.csv")
    names = {"selection": "s.csv", "near-duplicates": "p.csv", "near-records": "r.csv"}
    args = [x for k, v in names.items() for x in (f"--{k}", str(tmp_path / v))]
    # Copies and lost photos already taken out of the selection still count.
    done = set(photo_pairs.read_records(unseen_holdout.NEAR_RECORDS))
    out = done - held - {(r["source"], r["image_ref"]) for r in selection}
    keys = [*sorted(held), *sorted(out)] + [(r["source"], r["image_ref"]) for r in selection]
    records = [
        record(
            source,
            ref,
            rng.getrandbits(64),
            photos[ref]["md5"] if source == "nutrition5k" else "a" * 32,
        )
        for source, ref in keys
    ]
    twin = dict(records[-1], dhash=records[0]["dhash"])
    twins = dict(
        pair(records[0]["image_ref"], twin["image_ref"], distance="0"),
        other_source=twin["source"],
    )

    def check(chosen, found, pairs=()):
        photo_pairs.write_csv(tmp_path / "s.csv", list(selection[0]), chosen)
        photo_pairs.write_csv(tmp_path / "r.csv", photo_pairs.RECORD_FIELDS, found)
        photo_pairs.write_csv(tmp_path / "p.csv", photo_pairs.PAIR_FIELDS, pairs)
        code = unseen_holdout.main(["check", *args])
        out = capsys.readouterr().out
        last = out.splitlines()[-1]
        assert (code == 0) == ("check: complete" in out), out
        return code, last

    assert check(selection, records)[0] == 0
    code, last = check(selection, records[:-1])
    assert code == 2 and "1 photos not processed" in last
    code, last = check(selection[:-1], records[:-1])
    assert code == 2 and "not the approved list" in last
    with_twin = [*records[:-1], twin]
    # A pair the hashes show must be in the file. While photos are still to come it is not a
    # problem yet, only unfinished.
    code, last = check(selection, with_twin)
    assert code == 1 and "the problems above" in last
    code, last = check(selection, [*with_twin[:5], *with_twin[6:]])
    assert code == 2 and last.endswith("NOT complete; 1 photos not processed")
    assert check(selection, with_twin, [dict(twins, review="yes")])[0] == 1
    code, last = check(selection, with_twin, [twins])
    assert code == 2 and "1 pairs waiting for a review" in last
    code, last = check(selection, with_twin, [dict(twins, review="same")])
    assert code == 1 and "the problems above" in last  # a copy is still in training
    assert check(selection[:-1], with_twin, [dict(twins, review="same")])[0] == 0
    assert check(selection, with_twin, [dict(twins, review="different")])[0] == 0


def test_reports_agree_on_near_duplicate_coverage():
    plan = json.loads((DATA / "plan.json").read_text())
    compared = set(photo_pairs.read_records(unseen_holdout.NEAR_RECORDS))
    chosen = {(r["source"], r["image_ref"]) for r in rows(DATA / "selection.csv")}
    checked = plan["training_photos_checked_for_near_duplicates"]
    assert checked == len(chosen & compared)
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
