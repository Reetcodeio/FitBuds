# Household photo drive · proposed protocol

Recruitment and compensation have not started. Plan for 20–30 consenting adult-led households across North, South, East and West India for 3–4 weeks. Record camera variety, lighting and regional names without collecting addresses or GPS. Aim for 150–300 close-ups per new dish, then identify gaps in the 39 non-Food-101 classes. Include safe household-object photos with an explicit non-food label. The five Food-101 dish names still need cleared photos for production.

**Instructions for the household.** Before serving, photograph the whole plate once. Then photograph each bowl or item separately, filling the frame without cropping off the dish. Use normal kitchen light and a normal phone angle. Exclude people, reflections showing faces, paperwork, address labels and private surroundings. Skip any photograph you are unsure about. For a weighed meal, tare the empty vessel, weigh the food, and record the recipe, ingredient weights including oil, and total cooked yield. Record edible grams for each item. Food weight alone cannot establish actual energy.

**Label each photograph.** The blank form is `ml/collection.csv`. Use a pseudonymous household and contributor ID, the closest class ID from `ml/labels.json`, dish group, region, home/outside flag, crop type (`closeup` or `whole_plate`), rights reference, meal ID and optional weighed fields. For native shared scans, `contributor_id` is the private account UUID and `scan_id` is the scan UUID. Keep this form with restricted access. A reviewer checks the image, identity of the food, rights and quality before marking it cleared. Keep whole plates separately for future work. Exclude them from the classifier split.

**Before training.** Reserve 4–5 entire households and 50–100 weighed meals for the fixed evaluation set, and separate calibration households. Assign every remaining household to training. Keep related accounts from the same kitchen together. Freeze assignments before tuning. Missing required classes block training/evaluation. Near duplicates and very low-detail frames are filtered. Human review handles uncertain crops, motion blur, faces, and mistaken labels. Capped contributor weights and correction weighting apply only to permitted examples.

## Contributor consent draft for legal review

Program name: AI Calorie Tracker household food-photo study. Operator and contact: **to be completed before recruitment**. Compensation or benefit: **agree and disclose before collection**.

I confirm that I am an adult, that I took the submitted photographs or have permission to provide them, and that they show food or the agreed non-food examples without identifiable people. I choose to contribute the images and the associated dish, recipe and measurement labels for the purposes I select below.

- [ ] Private classifier development and evaluation using my submitted images and labels.
- [ ] Use of trained models in a publicly distributed or commercial app, subject to the final reviewed agreement.
- [ ] Retention of whole-plate photos for separately described future work.

I understand that researchers will use a pseudonymous household identifier and may work with authorized private hosting or training providers identified in the final notice. Selected reviewers may inspect the photographs. The grant, territory, duration, compensation, processors, retention period and applicable rights must be filled in and reviewed before collection. Product marketing or public display of my images requires separate permission.

I can decline optional uses or contact the operator using my contributor reference to withdraw. The operator will remove identifiable source images from active collections and exclude them from later training. Backups follow their disclosed expiry and restoration controls. Existing aggregate measurements and trained model weights can retain effects of prior training. The operator must describe any applicable retraining or remediation obligations in the final agreement.

Contributor reference, consent version, date, signature and reviewer: ____________________

This draft has not been approved for signature. Signed agreements and contact details belong outside the training repository.

## The 80,000-serving dataset

The target is 80,000 distinct, independently weighed servings of Indian food with at least one corresponding eligible photo each. The total includes the training, calibration and holdout splits. Keep the original measurement and a stable serving ID through resizes, crops, camera angles and repeat exports. Two separately weighed rotis may have identical gram values. One roti photographed five times contributes one serving.

For each weighing, enter a row in the private copy of `ml/scale-log.csv`. Use a source-prefixed serving ID and a unique measurement reference pointing to the specific original scale entry for the serving. Record the publisher’s original dish label, net edible grams, method `scale`, and cuisine `Indian`. For direct collection, tare the empty vessel first. In the photo collection form, carry the same `serving_id`, `measurement_ref`, `source_label` and `weighed_grams`. A reviewer checks these against the original photo, named dish and scale record. If working with an existing public dataset, retain the source’s archive/version and original plate, item and camera identifiers. Verify reuse rights and assign each kitchen or collection site to one split. Reviewed public batches use `source=licensed_collection`; preserve the permission evidence in `rights_ref`. Integrate the measured records into the scale log alongside the manifest.

Run `python -m ml.servings private-data/manifest.csv private-data/scale-log.csv private-data/images` after preparing the manifest. The audit checks image files, SHA-256, positive finite grams, exact linkage to the independent scale ledger, review status, rights and split consistency. It reports the serving count by split and food. Add `--require-target` for a failing exit status below 80,000. The model training entry point requires the target and rechecks shared-scan consent. Human source review establishes whether a scale was actually used.

### Public data acquired

`ml/sources/iiit-wed-weights.csv` contains 3,278 positive, published measurements across 41 source dish names from IIIT Hyderabad. The source JSON contains 3,279 date/set/item records, including one zero. The index preserves the dish label and grams and identifies the original JSON entry. It can be regenerated with `python -m ml.sources.iiit_wed > iiit-wed-weights.csv`. The importer checks the pinned Git blob and SHA-256 digest. These measurements are a staging index. At delivery, zero images have been matched and admitted into the classifier. The dataset paper reports 1,394 images of 267 plates, while the public annotation file contains 282 date/set groups. A source-image join is needed to identify the represented measurements. In the authors’ protocol each plated food component was weighed individually to the nearest gram. Their archive download returned HTTP 503 from this environment. The authors’ code repository names the MIT license, but the separate dataset reuse terms could not be verified.

Source links: [Arora, Arun & Jawahar, ICVGIP 2025](https://adityaarun1.github.io/assets/files/icvgip25/thali/Thali_ICVGIP2025_main.pdf) · [Published annotations](https://github.com/yasharora102/Indian_Thali_ICVGIP2025/blob/main/weight_estimation/all_food_data.json) · [Authors’ archive instructions](https://github.com/yasharora102/Indian_Thali_ICVGIP2025/blob/main/weight_estimation/README.md) · [Dataset license question](https://github.com/yasharora102/Indian_Thali_ICVGIP2025/issues/2)

Khana’s 131,000+ web images carry food-class labels. Its publisher limits reuse to noncommercial research or education. The photos have no published scale readings linked to those servings. FoodLens also labels Indian restaurant dishes for classification. Neither collection added to the measured count. Weight estimates from recipes, package sizes, AI predictions and generated image variants are excluded. [Khana](https://khana.omkarprabhu.in/) · [FoodLens](https://research.google/pubs/foodlens-fine-grained-and-multi-label-classification-ofindian-food-images/)
