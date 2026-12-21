# The fitness-tracker image dataset (80,000–100,000 photos)

This dataset teaches the app's own model to recognize what is in a photo or video frame: dishes, every visible ingredient, drinks, snacks and packaged food. It complements the video AI (Gemini), which can already name any ingredient. Nutrition never comes from the images. It comes from USDA data in the app.

## What "every ingredient" means here

There are three layers, from fastest to broadest:

1. **Own model, 179 classes** (`data/fitness_taxonomy.json`): Indian dishes, protein foods, grains, fruits, vegetables, legumes, nuts, dairy and fats, spices, drinks, snacks and fast food, plus "not food". Each class links to a USDA ingredient or a recipe in the app. It is trained on this dataset.
2. **Open-vocabulary video AI**: Gemini can name ingredients outside the 179 classes. The app matches them to the 90-ingredient core list first.
3. **Full USDA fallback**: if a name is still unmatched, the app searches all 7,793 USDA SR Legacy foods (`data/usda-sr-legacy.json`) and marks the line "Check". Example: "broccoli" → *Broccoli, raw*.

No model detects literally everything. Anything it can't identify is flagged for the user rather than guessed silently.

## Sources and rights (checked 30 November 2026)

| Source | What it adds | Rights | Status in the plan |
|---|---|---|---|
| Open Images V7 | 71,267 food photos with human-verified labels; 62,677 of them have bounding boxes (180,708 boxes in total) | Annotations CC BY 4.0, images CC BY 2.0. Attribution per image | Used |
| Nutrition5k | 3,377 overhead dish photos with every ingredient weighed (3,490 published; 1,516 more dishes have side-angle video at most) | CC BY 4.0, commercial use allowed | Used |
| MyFoodRepo-273 | 24,119 photos, 39,325 segmented items, 273 classes | CC BY 4.0 | Add after downloading from AIcrowd |
| Household drive / app photos | Indian home food, weighed servings, cooking videos | Yours by agreement | Main source for Indian dishes |
| Open Food Facts | Packaged products | CC BY-SA: share-alike | Legal review first |
| FoodSeg103, IndianFoodNet-30, Food-101 | Ingredient masks, Indian dishes, dishes | Unclear or research-only | Research prototype only |
| Khana | Indian dishes | Scraped from delivery menus, no licence | Excluded |

The counts above come from the indexes in `data/datasets/`, built from the official files. This is a development assessment, not legal advice.

## Where it stands

- **Commercial-cleared photos indexed now: 74,644** (71,267 Open Images + 3,377 Nutrition5k).
- **Balanced training plan (at most 3,000 photos per class, training splits only, after the label rules in `ml/label_rules.py`): 44,981.** See `docs/dataset-coverage.md` for every class and `docs/holdout.md` for the frozen test set that training never sees.
- **Adding MyFoodRepo (24,119 photos) brings the total into the 80,000–100,000 range.** The exact count depends on how many of its classes map to the taxonomy.
- **65 of 179 food classes have at least 150 training photos.** The gaps are mostly Indian dishes (46 classes: dal, roti, dosa, idli, biryani, paneer dishes…), Indian spices, protein shakes and bars, chai and ghee. Open Images lists many Indian dishes as classes but has almost no human-verified photos of them. These gaps are the household photo drive's shot list.

## Build it on the Mac

```sh
# Optional: rebuild the indexes from the official files (~5 GB streamed, a few minutes)
python -m ml.taxonomy_seed
python -m ml.sources.openimages_food index
python -m ml.sources.nutrition5k overhead          # which dishes have an overhead photo
python -m ml.sources.nutrition5k index

# Choose images: balanced, commercial-cleared only
python -m ml.build_dataset plan                    # --per-class 100000 uses every cleared photo

# Download (about 6–9 GB at 768 px) and write per-image attribution
python -m ml.sources.openimages_food download --out var/datasets/openimages
python -m ml.sources.openimages_food attribution --out var/datasets/openimages
python -m ml.sources.nutrition5k download --out var/datasets/nutrition5k      # 1.3 GB

# MyFoodRepo: download the official release from AIcrowd, then
python -m ml.sources.coco_ingest --source myfoodrepo --license "CC BY 4.0" \
    --annotations ~/Downloads/myfoodrepo/annotations.json --images ~/Downloads/myfoodrepo/images
python -m ml.build_dataset plan                    # re-plan with MyFoodRepo included
```

Check `data/datasets/myfoodrepo-unmapped.csv` and add aliases to `ml/taxonomy_seed.py` for useful categories, then rerun the taxonomy and plan steps.

Keep `attribution.csv` with the images. Open Images requires credit for every photo you use. Never mix research-only sources into a model you ship: `plan` uses only commercial-cleared sources unless you pass `--rights`.

## The weighed-servings audit is separate

`ml/servings.py` still counts 0 of the 80,000 **scale-weighed Indian servings with matching photos** that the original plan needs to train portion estimates. A recognition dataset doesn't satisfy that requirement. The closest public data is Nutrition5k (3,377 weighed dishes with an overhead photo, US cafeterias). For Indian portions, use weighed household meals and weighed cook-mode sessions (`ml/cooking-sessions.csv`).
