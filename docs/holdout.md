# Public holdout: the test set training never sees

`data/datasets/holdout-v2.csv` is the current version. Use it to compare models before training is
approved. A version is frozen: its photos and rows never change, and different photos mean a new
file. Each has a summary at freeze time beside it (`.json`). Decisions on the photos that were
frozen as "review pending" live in `data/datasets/holdout-v1-review.csv`, which serves both
versions; `ml.unseen_holdout.effective_rows` applies them.

```sh
python -m ml.unseen_holdout check   # both versions' IDs, the review ledger, and what was compared
```

## Why there is a v2

186 of the 680 Nutrition5k dishes in v1 have no overhead photo anywhere in the dataset. The index
took the official `rgb_*_ids.txt` splits for a list of photos; they list the dishes with
side-angle *videos*. The dataset's own files say so: its README offers overhead images "when
available", and `dish_ids/README` says depth, from the same overhead camera, covers a subset of the
dishes. Checked against the bucket's listing on 21 December 2026:

| Dishes | Total | With `imagery/realsense_overhead/<dish>/rgb.png` | Without |
|---|---:|---:|---:|
| All | 5,006 | 3,490 | 1,516 |
| `rgb_test` split | 709 | 507 | 202 |
| `rgb_train` split | 4,059 | 2,755 | 1,304 |
| Cafe 2, in no split | 238 | 228 | 10 |
| Holdout v1 | 680 | 494 | **186** |
| Training selection until then | 3,896 | 2,679 | **1,217** |

No dish before `dish_1556572657` has an overhead photo; that accounts for 157 of the 186 and 1,042
of the 1,217. The `depth_*_ids.txt` splits are close but not exact: three training dishes in them
(`dish_1557862384`, `dish_1558109511`, `dish_1558109714`) have no photo either. So
`data/datasets/nutrition5k-overhead.csv` lists the 3,490 photos themselves, with the size and MD5
the bucket publishes, and everything that needs a photo goes by that list.
`python -m ml.sources.nutrition5k overhead --check` compares it with the bucket.

**v2 is v1 with two changes; every other row is identical.**

- Out: the 186 dishes without a photo. v1 can never be scored or compared in full; it stays in the
  repo exactly as it was frozen, and `check` still verifies it.
- In: all 204 Cafe 2 dishes that have an overhead photo and a visible class. Cafe 2 is a second
  cafeteria, photographed from the same overhead view. It is in no official split and was never used for
  training. Nobody picked among its dishes. Its published dish totals say 0 kcal, so kcal is the sum
  of the published kcal of each ingredient.

Frames from the side-angle videos could have kept the 186 dishes, but they show another view (30° and
60°, not overhead), need video decoding, and are about 20 MB per camera and dish.

The Open Images photos did not change, so the plate-model baseline carries over. Scores on Nutrition5k
photos from v1 and v2 are not comparable. Three classes fall under the 10 photos needed to measure
them: tofu (17 to 8), oatmeal (17 to 7) and orange (23 to 9).

## What is in v2

| Part | Photos | Comes from | Labels | Measures |
|---|---:|---|---|---|
| Open Images | 1,520 | validation and test splits | `ml/label_rules.py` | international, healthy and junk food, mixed photos |
| Nutrition5k, Cafe 1 | 494 | test split | ingredients of at least 5 g, no oil or spices | mixed meals, chicken dishes, weighed portions, oil |
| Nutrition5k, Cafe 2 | 204 | no official split | the same | the same, in a cafeteria training never saw |
| Live-animal review | 61 | Open Images validation and test | reviewed at full size, see below | not-food answers, plus 3 fish dishes |

The Open Images part is the plate-model baseline sample (seed 7, at most 25 photos per class).
One baseline photo, labelled only Chicken and Egg, moved to the review group (it is a newly
hatched chick in an incubator); the labels of the other 1,520 are unchanged.

After review, 2,263 photos are scored and 16 are excluded; none is pending. Scored slices,
from the class tags in `data/fitness_taxonomy.json`: healthy 1,457, mixed 888, weighed 698, junk
339, international dishes 314, Indian 121, chicken dishes 87 and live animals 33; 42 photos are
not food. 97 of the 179 food classes have at least 10 photos, the least that can be measured.
A photo whose classes are all in the "Not food" category is scored as "no food expected".

## Rules that keep it unseen

1. `ml.build_dataset plan` trains on `train` splits only. Every other Open Images and
   Nutrition5k photo is set aside: 2,218 holdout photos and 11,227 more that can serve as a
   validation set later.
2. Every holdout photo is excluded from `selection.csv` by source and ID, whatever its split or
   review decision. Excluded and pending photos stay out of training too.
3. Copies of holdout photos are excluded once a run has compared the photos (next section).
4. `ml.unseen_holdout check` fails if a frozen file no longer matches the rules or indexes, if
   a holdout photo is in `selection.csv` or comes from a training split, if a confirmed copy is
   still in training, if the pairs file disagrees with the hashes, if a photo in v2 or the
   selection does not exist, or if the review ledger is invalid: a decision on a photo
   that was not pending, a photo decided twice, a decision without evidence, an unknown class,
   or a live animal or not-food class on the same photo as a food class.

## Near duplicates

They need the photos, so they cannot be found from the indexes alone. On a machine that can reach
both hosts, with 20 GB free:

```sh
python -m ml.sources.nutrition5k overhead --check   # the photo list still matches the bucket
python -m ml.fetch_photos plan                      # 47,260 photos
python -m ml.fetch_photos estimate --workers 32     # exact size; lists anything unavailable
python -m ml.fetch_photos fetch --workers 16        # rerun until it says "all there"
python -m ml.fetch_photos verify --workers 8
python -m ml.near_duplicates --workers 8 --recorded-by "<who, where>" \
    --holdout var/near-dup/holdout/openimages var/near-dup/holdout/nutrition5k \
    --train var/near-dup/train/openimages var/near-dup/train/nutrition5k
python -m ml.build_dataset plan       # drops training copies
python -m ml.unseen_holdout check     # must end "cross-set near-duplicate check: complete"
```

- **A pair** is two photos within 6 of 64 hash bits. A finer 256-bit hash confirms it within 40
  bits; otherwise it is marked `look`. Open `var/near-dup/pairs.html` and write `same` or `different`
  in the `review` column of `data/datasets/near-duplicates.csv`; a review overrides the hash and
  survives a rerun.
- **With training:** the training photo is dropped. The holdout never changes.
- **Inside the holdout:** a repeat is scored once only when both photos carry the same classes and
  grams. Nutrition5k scans a plate again after every added item, so most of its look-alikes are
  different weighed meals and stay scored.
- **A lost training photo** (404) goes through `python -m ml.fetch_photos record-unavailable`, then
  `plan`. A lost holdout photo means a new version: stop and report it.
- `check` counts coverage photo by photo from `data/datasets/near-duplicate-hashes.csv`, so it says
  "complete" only when every holdout photo and every selected training photo was hashed and no pair
  is waiting for a look.

**Checked so far (one run, Codex on the Mac, 21 December 2026):** the 1,581 Open Images holdout
photos were compared with each other and no pair was within 6 bits. That run had no training photos
and no Nutrition5k photos, and kept no hashes. So near duplicates between the holdout and the training
photos are **not ruled out**: the cross-set check is not done, and `check` says so.

## Live animals, chicken dishes and hens

- `live-chicken` (hen, rooster, chick, live poultry) and `live-fish` are not-food classes. They
  are separate from the chicken dishes (`chicken-breast`, `chicken-pieces`, `chicken-curry`,
  `butter-chicken`, `tandoori-chicken`) and from `fish`. No photo has both kinds of class.
- An Open Images photo whose only food label is Chicken or Fish teaches and tests no food
  class. Index-wide, that removes 1,735 Chicken and 7,392 Fish photos (one has both labels).
  With another food label beside it, the photo is a meal; eggs beside a chicken are not.
- Single-label photos still in training that deserve the same look (not removed by rule):
  Pumpkin 1,751, Egg 890, Shrimp 498, Water bottle 340, Prawn 83.

### Review of the 61 pending photos (2026-12-20)

Every photo was opened at full size; the contact-sheet assessments in the ledger's
`preliminary` column were treated as a first pass only. A class was given only when the photo
shows it. The `evidence` column says what each decision rests on.

| Decision | Photos | Rule |
|---|---:|---|
| `live-chicken` | 20 | a live chicken, hen, rooster or chick is the subject |
| `live-fish` | 13 | live fish in water: aquarium, pond, sea (rays are fish) |
| `not-food` | 9 | other live birds (turkeys, pheasant, a wild junglefowl), animals that are not fish (whale, nautilus, sea snail), camels with chickens only in the background |
| `fish` | 3 | fish cooking on a grill, smoked split fish, raw salmon cut into cubes |
| exclude | 16 | raw or dried whole animals in bulk (crate, market tub, pile, counter, basket), fish held by anglers or lying where caught, a specimen photo: edible or not, neither "food" nor "no food" is a fair expected answer. Also 3 whole roast turkeys: there is no turkey class |

The photos alone could not settle three whole roast birds. Their titles in the official Open
Images test metadata (looked up by image ID on 21 December 2026) name a turkey, and there is no
turkey class, so all three are excluded. Each ledger row cites its own title and source page:

| Image ID | Source title | Source page |
|---|---|---|
| `e5c370a26bd582d0` | Turkey | https://www.flickr.com/photos/gavinmusic/5209786530 (now needs a Flickr sign-in) |
| `891f2cef05da50f6` | Thanksgiving Turkey | https://www.flickr.com/photos/barelyfitz/1476560/ |
| `3d9a01738500589d` | Roasted pastured turkey | https://www.flickr.com/photos/nourishingcook/8210351914 |

The second and third Flickr pages show the same photo and title as the holdout copy.

## What it cannot measure yet

- Indian dishes: the Indian slice is mostly plain rice (88) and momos (19); there is no dal,
  sabzi, curry, idli or dosa. These need rights-cleared household photos.
- Raw ingredients and turkey: whole raw chicken or fish, as bought, and roast turkey are
  excluded rather than scored; if the app should log them, they need their own classes and
  photos.
- Packaged products and Indian portions: no public photos with barcodes or weighed Indian
  servings. The household drive (`docs/photo-drive.md`) has to supply them.
- `docs/dataset-coverage.md` lists, by category, every class that still needs household photos
  for training or for evaluation.
