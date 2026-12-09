# Data and nutrition

The catalog contains the 44 named classifier dishes plus non-food in the model map, three long-tail sabzis, and another 53 original development recipes. Section 4’s Food-101 grouping describes provenance. Its five dishes belong to culinary groups in search. No Food-101 photographs or weights were imported. Each draft has ingredients, assumed retained oil, assumed finished yield, original preparation notes and a row in `data/recipe-review.csv`. Nutrition review, kitchen yield measurements and formal allergy checks are outstanding for all 149 recipe drafts, including the 49 in `data/recipes-everyday.tsv`.

**Everyday foods.** `data/everyday-foods.json` holds 100 foods eaten as bought (fruit, nuts, drinks, packaged snacks), built by `python -m scripts.build_everyday sr-legacy.zip` from `data/everyday-foods.tsv`. Nutrients per 100 g are copied unchanged from SR Legacy by FDC ID. The serving weight is a USDA household measure from `food_portion.csv` (`usda:`), millilitres converted at the density of USDA's own fl oz or cup measure (`ml:`), or a fixed serving explained in the row's note (`g:`). The script fails if a measure is missing or if a food lists egg but is marked vegetarian. Diet, Jain and allergen fields for packaged items describe the generic USDA food; brands vary, so the app says to check the label or scan the barcode. A second file, `data/recipes-everyday.tsv`, adds 28 recipe drafts with the same review rules as the first 100.

The bundled USDA records were extracted from the April 2018 SR Legacy release. `data/ingredients.json` preserves federal IDs, names, published dates, units, missing fields, release version, and archive SHA-256. Local keys describe the ingredient used. Paneer uses fresh queso fresco as a provisional proxy, poha uses cooked rice for rehydrated flakes and tinda uses bottle gourd. Fermented batter and bread formulas are approximations. The user sees development status and can inspect recipe ingredients. Before release, substitute appropriate measured equivalents and record the signed review and new version.

```sh
curl -fL https://fdc.nal.usda.gov/fdc-datasets/FoodData_Central_sr_legacy_food_csv_2018-04.zip -o sr-legacy.zip
python -m scripts.import_usda sr-legacy.zip
python -m scripts.mobile_catalog
python -m scripts.seed
```

The initial seed is idempotent. Existing database rows are protected by `ON CONFLICT DO NOTHING`. Catalog revisions need an explicit versioned data migration. Copying an edited TSV over a running database does not update its current rows. Never rewrite historical diary snapshots. The checked-in mobile fallback contains public development names and portion defaults only.

For a cooked batch, sum each ingredient’s nutrient amount, divide by the finished weight, and multiply by 100. For a logged serving multiply the resulting per-100-g values by grams/100. Less or more oil adjusts retained oil or butter by −50% or +50% and adjusts finished yield by that same weight delta. Other water gain/loss is represented in the assumed finished yield. Chai substitutes brewed tea for omitted milk/sugar to keep cup weight fixed. A weighed portion improves the weight measurement. Recipe composition still varies.

Unknown nutrient values propagate as null in recipe calculations, diary totals and food labels. Sodium is in mg and macros in grams. Label entry accepts grams, ounces or millilitres with measured density at the API. It never assumes a liquid weighs one gram per millilitre. The app asks for gram weight. Label calories that differ from 4P + 4C + 9F by more than the larger of 20 kcal or 20% are flagged. This heuristic can raise legitimate cases, including fibre. Logged values retain more precision than display values.

The isolated packaged-product cache contains one fetched Open Food Facts example, code 3017620422003. Data is attributed to Open Food Facts contributors under ODbL. The app prefers private user-entered labels, then cached OFF products. Live refresh is opt-in via `OFF_LOOKUP=1` and a valid `OFF_USER_AGENT` with application/version and a monitored contact. The TTL is 30 days, with stale fallback on provider failure. Preserve source attribution, licensing notices and applicable database share-alike duties for redistributions. Private user labels are excluded from the public cache. Check the actual package.

IFCT data and research datasets are excluded. The IFCT staging tool reads a normalized extract and matching rights evidence including archive digest, approving reviewer and agreement reference. Run `python -m scripts.stage_ifct extract.csv clearance.json private-staged.json` only after rights review. Staging does not publish to the catalog.

**Sources and attribution**

- USDA FoodData Central, SR Legacy. https://fdc.nal.usda.gov/download-datasets/ and https://fdc.nal.usda.gov/api-guide/
- Open Food Facts contributors. https://world.openfoodfacts.org/product/3017620422003 and https://world.openfoodfacts.org/data and https://opendatacommons.org/licenses/odbl/1-0/
- Sample photo, “Tadka Daal (Indian lentil curry)” by rovingI, CC BY 2.0. The original JPEG is included. Server resizes and strips metadata for tests. This demonstration image is excluded from training. https://commons.wikimedia.org/wiki/File:Tadka_Daal_(Indian_lentil_curry).jpg and https://creativecommons.org/licenses/by/2.0/
- Anek Latin and Anek Devanagari distributed through the Expo Google Fonts packages. The SIL OFL notices accompany the preview in `docs/licenses/`.
- Safe cooking temperatures for poultry and fish. https://www.foodsafety.gov/food-safety-charts/safe-minimum-internal-temperatures
