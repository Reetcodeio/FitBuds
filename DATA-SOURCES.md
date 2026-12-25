# FitBuds r7 food data

The expanded catalog contains **3,350,085 packaged-food records** and **5,002 measured research plates**. The older FitBuds food library supplies **7,793 USDA SR Legacy references** separately. Different packages, formulations, and measured plates may describe similar foods.

| Source retained after import | Records | Valid GTINs |
| --- | ---: | ---: |
| Open Food Facts contributors | 2,962,536 | 2,851,662 |
| USDA FoodData Central branded foods | 387,549 | 377,480 |
| Google Research Nutrition5k plates | 5,002 | 0 |
| Expanded index | 3,355,087 | 3,229,142 |

## Data and permissions

Contains information from **Open Food Facts**, available under the **Open Database License 1.0**. The combined searchable database and its tabular export are offered under ODbL 1.0. Individual Open Food Facts contents are made available under the Database Contents License. Credit the contributors and retain these notices when redistributing. Public source data, data definitions, and the complete import implementation are available at the links below and in `scripts/food_catalog.py`, `scripts/usda_feed.py`, and `api/catalog_store.py`. This release uses the December 1, 2026 worldwide tab-separated snapshot. No Open Food Facts product images are included.

- [Open Food Facts data](https://world.openfoodfacts.org/data)
- [Worldwide raw export with all published columns](https://static.openfoodfacts.org/data/en.openfoodfacts.org.products.csv.gz)
- [Open Food Facts attribution and licensing](https://openfoodfacts.github.io/openfoodfacts-server/api/tutorials/license-be-on-the-legal-side/)
- [Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/)
- [Database Contents License 1.0](https://opendatacommons.org/licenses/dbcl/1-0/)

**USDA FoodData Central**. Credit the U.S. Department of Agriculture, Agricultural Research Service. FoodData Central data are in the public domain under CC0. New branded foods come from the October 29, 2026 full branded release. The original FitBuds source also includes its earlier SR Legacy snapshot.

- [USDA download list](https://fdc.nal.usda.gov/download-datasets/)
- [Full branded JSON with underlying nutrient fields](https://fdc.nal.usda.gov/fdc-datasets/FoodData_Central_branded_food_json_2026-10-29.zip)
- [USDA licensing and attribution](https://fdc.nal.usda.gov/api-guide/)

**Nutrition5k**. Google Research and Quin Thames, Arjun Karpur, Wade Norris, Fangting Xia, Liviu Panait, Tobias Weyand, and Jack Sim. *Nutrition5k: Towards Automatic Nutritional Understanding of Generic Food*, CVPR 2021, pp. 8903–8911. Supplied under CC BY 4.0. FitBuds derives display names from the three heaviest recorded ingredients, calculates energy per 100 g from measured totals, and preserves each source dish ID. Four rows from the supplied 5,006 plates exceeded the import's energy threshold. Plate energy is available. Other nutrient columns are unknown in this project extract.

- [Nutrition5k data and paper](https://github.com/google-research-datasets/Nutrition5k)
- [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

## How to read the files

The app includes `data/catalog-starter.sqlite3`. It is a complete indexed copy of the expanded catalog. The table `products` carries stable ID, source, name, brand and compact payload. The payload contains source ID, source version, canonical barcode, default portion grams, seven per-100-g nutrient values, and optional research-plate basis. The nutrient order is energy (kcal), protein, carbohydrate, fat, fiber and sugars (g), then sodium (mg). `names` is a SQLite FTS5 index. `manifest` contains the import receipt. An empty API nutrient, SQL-derived null or empty CSV cell means unknown. Zero is a measured or source-reported zero. When a usable serving weight is missing, the app offers 100 g as the editable starting portion.

The separate CSV download splits the expanded index into files below spreadsheet row limits. Import GTIN and source ID columns as **text** to retain leading zeros. The SR Legacy file has its own rows and identifiers. CSV text with a spreadsheet formula prefix receives a leading apostrophe. Original text is preserved in SQLite. Diary entries, research image labels, and private user foods are outside these counts.

The import read 5,381,444 rows across its three inputs. It skipped 1,736,820 rows and merged 289,537 duplicate stable IDs. It requires a name, source identifier and usable energy. It excludes identifiable volume-based records from the gram diary, omits implausible energy/macronutrient values and never assumes 1 ml equals 1 g. Product numbers with a valid GTIN check digit canonicalize to 14 digits. A source-scoped ID preserves records without a usable GTIN. The first accepted match wins, with USDA branded records processed before Open Food Facts in this release. Duplicate package sizes and versions with different GTINs can still be distinct records. Public label data can contain errors.

## Meal recognition

The local photo encoder is OpenAI CLIP ViT-B/32, distributed under MIT. The quantized ONNX conversion comes from Xenova, revision `6b7c523703ae26e39be4b03774966f8571c7f523`. The MIT notice is included in `ml/plate-model/LICENSE.txt`. The vision weights match upstream SHA-256 `583fd1110a514667812fee7d684952aaf82a99b959760c8d7dca7e0ab9839299`. FitBuds generated fixed text embeddings for 124 visual foods and 14 background descriptions. The image encoder runs on the FitBuds server without a model download. The app obtains nutrition values from the selected catalog record and portion. No MyFitnessPal data, model weights or account records are included.

- [OpenAI CLIP](https://github.com/openai/CLIP)
- [Pinned ONNX conversion](https://huggingface.co/Xenova/clip-vit-base-patch32/tree/6b7c523703ae26e39be4b03774966f8571c7f523)

## Vitamins and minerals

- `data/micronutrients.json` holds 19 vitamins, minerals and fats for the same 7,793 USDA SR Legacy
  foods, plus cooking losses from the USDA Table of Nutrient Retention Factors, Release 6 (2007).
  Both are US government works in the public domain. Rebuild it with
  `scripts/import_micronutrients.py`.
- `data/cooking-retention.tsv` says which USDA food and which cooking loss each ingredient uses.
  Rice, white flour and milk use USDA's unfortified versions for vitamins and minerals only.
  Calories and macros are unchanged.
- Daily needs: ICMR-NIN, Recommended Dietary Allowances 2020. Saturated fat and cholesterol limits:
  US FDA Daily Values.
