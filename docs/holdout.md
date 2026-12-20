# Public holdout v1: the test set training never sees

`data/datasets/holdout-v1.csv` is frozen: its photos and rows never change. Use it to compare
models before training is approved. Its summary at freeze time is `data/datasets/holdout-v1.json`.
Decisions on the photos that were frozen as "review pending" live in
`data/datasets/holdout-v1-review.csv`; `ml.unseen_holdout.effective_rows` applies them. Different
photos mean a new file (`holdout-v2.csv`), never an edit.

```sh
python -m ml.unseen_holdout check   # IDs, review ledger, and what near-duplicate runs covered
```

## What is in it

| Part | Photos | Comes from | Labels | Measures |
|---|---:|---|---|---|
| Open Images | 1,520 | validation and test splits | `ml/label_rules.py` | international, healthy and junk food, mixed photos |
| Nutrition5k | 680 | test split | ingredients of at least 5 g, no oil or spices | mixed meals, chicken dishes, weighed portions, oil |
| Live-animal review | 61 | Open Images validation and test | reviewed at full size, see below | not-food answers, plus 3 fish dishes |

The Open Images part is the plate-model baseline sample (seed 7, at most 25 photos per class).
One baseline photo, labelled only Chicken and Egg, moved to the review group (it is a newly
hatched chick in an incubator); the labels of the other 1,520 are unchanged, so the baseline
results carry over.

After review, 2,245 photos are scored and 16 are excluded; none is pending. Scored slices,
from the class tags in `data/fitness_taxonomy.json`: healthy 1,487, mixed 868, weighed 680, junk
328, international dishes 309, Indian 117, chicken dishes 92 and live animals 33; 42 photos are
not food. 100 of the 179 food classes have at least 10 photos, the least that can be measured.
A photo whose classes are all in the "Not food" category is scored as "no food expected".

## Rules that keep it unseen

1. `ml.build_dataset plan` trains on `train` splits only. Every other Open Images and
   Nutrition5k photo is set aside: 2,200 holdout photos and 11,227 more that can serve as a
   validation set later.
2. Every holdout photo is excluded from `selection.csv` by source and ID, whatever its split or
   review decision. Excluded and pending photos stay out of training too.
3. Near duplicates are excluded once a run has compared the photos (next section).
4. `ml.unseen_holdout check` fails if the frozen file no longer matches the rules or indexes, if
   a holdout photo is in `selection.csv` or comes from a training split, if a listed near
   duplicate is still in training, or if the review ledger is invalid: a decision on a photo
   that was not pending, a photo decided twice, a decision without evidence, an unknown class,
   or a live animal or not-food class on the same photo as a food class.

## Near duplicates

They need the photos, so they cannot be found from the indexes alone. On a machine with the
holdout and training photos:

```sh
python -m ml.near_duplicates --holdout var/plate-baseline/images var/datasets/nutrition5k/holdout \
    --train var/datasets/openimages/images var/datasets/nutrition5k/train \
    --out data/datasets/near-duplicates.csv --recorded-by "<who, where>"
python -m ml.build_dataset plan       # drops training photos paired with a holdout photo
python -m ml.unseen_holdout check
```

Each run appends to `data/datasets/near-duplicate-runs.csv` how many holdout photos (per source)
and selected training photos it hashed. Pairs inside the holdout are listed with `other_set` =
`holdout`; score only the first photo of each pair.

**Checked so far (one run, Codex on the Mac, 21 December 2026):** the 1,581 downloaded Open
Images holdout photos (all 1,520 scored ones and the 61 review photos) were compared with each
other and no pair was within 6 bits. That run had no training photos and none of the 680
Nutrition5k holdout photos. So near duplicates between the holdout and the training photos,
and any involving Nutrition5k photos, are **not ruled out**: the cross-set check is not done.
`check` says so until one run has hashed every holdout photo and every selected training photo.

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
