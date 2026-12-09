# Recognition, training and release controls

The local development fixture recognizes only the bundled demonstration image and has explicit sample branches for good match, group fallback, uncertain and non-food. Arbitrary gallery photos go to search if no model is loaded. The fixture uses fixed rankings and a deterministic test vector. Its confidence scores have no statistical interpretation. The supplied tiny `ml/fixture/model.onnx` verifies the runtime contract and is rejected as a serving artifact. No production model exists in this delivery.

Use `ml/train.ipynb` in a private GPU environment or the following CLI from the project root. Install the pinned training dependencies in a separate Python 3.12 environment. The run has a fixed random seed, explicit household assignments and exact image hashes. Record GPU, driver and torch/CUDA versions for each experiment. Numerical results can vary across hardware. The notebook can start from fresh weights or use explicitly supplied, rights-cleared EfficientNetV2-S weights.

```sh
python -m pip install -r ml/requirements.txt
python -m ml.prepare private-data/collection.csv private-data/household-plan.json private-data/images private-data/manifest.csv
python -m ml.holdout private-data/manifest.csv private-data/holdout-v1.json
python -m ml.train --images private-data/images --manifest private-data/manifest.csv --plan private-data/household-plan.json --holdout private-data/holdout-v1.json --version candidate-v1 --output artifacts/candidate-v1
```

The trainer expects a reviewed scale ledger next to the manifest at `scale-log.csv`, or accepts `--scale-log PATH`. It counts distinct, weighed Indian servings across all dataset splits before allocating a GPU. See [the measurement protocol and public-source inventory](photo-drive.md#the-80000-serving-dataset).

The holdout freezer refuses an existing output. Preserve and reference the original in future runs. Keep a separate calibration split for temperature fitting. The training runner checks the complete holdout hash/label list, file digests, class coverage and household split, supports weighted class balancing, AdamW, cosine decay and mixed precision on GPU. A full run exports a checkpoint, ONNX graph, class/food map, fitted temperature, artifact checksum and evaluation JSON. The named `embedding` output is the normalized 128-dimensional extractor used by personal memory. The model outputs no nutrient values.

For shared scans, export from a consented source using `python -m ml.export_shared private-data/collection.csv private-data/images` in an authorized private worker. The exporter verifies the live share flag, matching chosen label and immutable scan identity, and removes listed withdrawn items. Reconcile the complete source inventory, including deleted rows, before each run. Preparation and training recheck live eligibility and photo hashes. Never use fixtures or unlicensed research data in a production candidate. Keep in-app shared images inside the private environment that can verify consent. Avoid putting production secrets into third-party notebooks.

## Evaluation status

| Metric on unseen households | Target | Measured product result |
|---|---|---|
| Top-1 / top-3 | ≥75% / ≥90% | Awaiting cleared images and trained candidate |
| Group accuracy | ≥95% | Awaiting household holdout |
| ECE | ≤0.05 | Awaiting independent calibration and holdout |
| Non-food rejection | ≥90% | Awaiting labelled non-food examples |
| End-to-end upload to suggestions | p95 ≤1.5 s, network and server specified | Unmeasured |
| Calorie error | Report MAE and signed bias for default, calibrated and user-adjusted portions | Awaiting weighed portions, recipe composition and cooked yields |
| Tap Scan to visible saved entry | Under 15 s on real phones | Unmeasured |

The evaluator reports class-level accuracy and ordered misclassification pairs. Examine yellow dal/sambar/kadhi, palak paneer/saag and chole/rajma separately. `scripts/measure_scan.py` times the actual HTTP request, matches the model version and adds test conditions, sample count, and weighed-meal results to the candidate report. Run it with `--help` for its six paths/options. Use a disposable evaluation account and a short-lived token in `TEST_ACCESS_TOKEN`. Synthetic gate tests measure release logic only.

## Retraining and rollback

All schedules and promotions are disabled. For a consent-current weekly beta head update, use the full training command with the live `--checkpoint`, `--kind head --cpu --epochs 3` and a new version/output directory. For a full GPU retrain every 1–2 months, rebuild the manifest and use `--kind full`. Collect candidate long-tail dishes and consider adding a class around 150 cleared confirmed examples, after updating the immutable version’s mapping and holdout tests.

`python -m ml.registry artifacts/registry.json evaluate VERSION --report artifacts/VERSION/evaluation-complete.json` records both failed and qualified candidates. Failure reasons include a weaker top-1 score, changed holdout, missing measured latency and any class regression exceeding two percentage points. Operator-controlled transitions require `ALLOW_MODEL_CHANGES=1` and an explicit version. Shadow precedes a stable deterministic 10% cohort, then live. Rollback restores the prior live version. The registry uses a file lock and atomic replacement on a single POSIX host. Immutable per-version artifact directories and a consistent registry snapshot must be distributed to all serving workers before a multi-host rollout.

In an intended integration environment, set `MODEL_DIR` to the artifact directory and `RECOGNIZER=onnx`. When using the registry, set `MODEL_DIR` to the parent of the version directories and `MODEL_REGISTRY` to the registry path. Production requires a separately approved release artifact. The gate CLI does not mark an artifact approved or start a schedule. Shadow logs agreement only. Record real per-dish corrections, failures and release sign-off in the beta evaluation report. No model was promoted.
