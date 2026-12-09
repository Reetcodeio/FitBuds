# fitbuds for iPhone and web

For the r7 update, use [START-R7.md](START-R7.md). The earlier notes below describe r6.

## Update an existing Mac project to r6

Use the accompanying `fitbuds-r6-source.patch` for an existing r5 checkout with a personal diary or local code changes. Review the diff and run `git apply --check /path/to/fitbuds-r6-source.patch` from that checkout. A successful check makes no changes. Apply the reviewed patch there with `git apply /path/to/fitbuds-r6-source.patch`. If a hunk conflicts, review that file’s local changes and merge the relevant lines manually. The patch covers source, tests and these notes. The complete r6 ZIP also includes the rebuilt web preview for a fresh checkout.

Keep using the same Mac project directory, diary database, iPhone installation and bundle ID. Do not unpack the complete archive on top of your working project. The update requires no edits to signing, environment files, device storage or the native Xcode project.

## Run on your connected iPhone

From the existing project, use the existing CocoaPods path and device launcher. If the old API or Metro is running, check the process and working directory that own each listening port before restarting your fitbuds processes.

```sh
PATH="/Users/reet/Documents/Codex/2026-11-29/i-am-building-this-i-want/work/fitbuds-bin:$PATH" bash Open-in-Xcode.command --device
```

The launcher installs the Python scanner dependencies, opens `mobile/ios/AICalorieTracker.xcworkspace`, and serves the API and Metro. Use the shared **fitbuds** scheme and your connected iPhone with its existing signing settings. Press Command-R and leave the launcher running. The bundle identifier is `dev.aicalorietracker.mobile`.

## Run on your computer

From the project folder, use Python 3.12 and the existing virtual environment.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m scripts.run_tracker --port 8001
```

Open the preview on the same loopback origin, port and browser as your previous local session. For a source-patch update, the web preview can be rebuilt using the existing Expo web export workflow, or the r6 ZIP’s `preview/` can be copied into the checkout after reviewing any local preview changes.

## One home and a first-visit guide

Today opens the peach daily diary. There is one tab bar with Today, Diary, the center +, Progress and More. The six-page guide covers meals, food photos, barcodes, water, activity, progress and settings. A new diary records the first visit before the guide appears. Skip, Finish and closing the app halfway through all lead to Today on the next launch. An existing r4 diary opens Today directly. More → User guide reopens the tour on request.

The diary uses a tab session on the web. On a personal computer, opt in to **More → Remember this diary in this browser** to reopen it after closing a tab on the same loopback origin. Steps use the previous account-and-date storage key on this device. An API export covers server data. Device-local steps live separately.

## Food and barcode coverage

The library contains all 7,793 records in the bundled USDA SR Legacy snapshot, including the curated USDA foods with their original serving sizes. Browse all 25 groups or search by name. Additional dishes use ingredient-based estimates. Food safety and allergen details for a USDA reference or packaged product may be unknown. The app distinguishes missing nutrient values from measured zero.

In Food mode, the Mac-hosted API uses Apple Vision image classification and text recognition for camera and library photos. Confirm a food and check its portion. A plain drinking-water label opens millilitre entry. A glass or bottle may offer water as a choice. For an uncertain meal, use the suggested search or enter the food name. A photo alone cannot establish a drink’s ingredients or volume. On other local hosts, Tesseract, when installed, can read printed food labels. Visual recognition on a hosted deployment uses its configured model.

In Barcode mode, center the entire retail barcode in the camera frame, choose a barcode photo, or enter its digits. The diary looks up matching private labels and cached products, then Open Food Facts when online lookups are enabled. Missing products can be entered from the package. UPC-A, zero-prefixed EAN-13 and padded GTIN variants resolve to the same saved label. Explicit `OFF_LOOKUP=0` keeps lookups local.

## Hosted release

Use `api.tracker:app` as the ASGI entry point. Follow `docs/hosted.md` for Supabase, PostgreSQL, identity, SSL and private storage. After migrations, run `python -m scripts.seed` and `python -m api.reference_library` using the maintenance connection. Each seed is safe to repeat. Build the hosted web or native client with its HTTPS API URL and the Supabase public settings. The bundled web preview is configured for the local API. Production mode excludes unreviewed recipes. Photo recognition requires separately validated model weights. The bundled sample classifier is separate from the local Mac photo recognizer.

The r5 browser walkthrough used a temporary diary and exercised first launch, skip, completion, reopening, peach navigation, saved steps, barcode-photo lookup and food and water label photos. For device testing, open the physical camera, try a real package and a meal, and cancel the portion or water screen. The included Maestro smoke flow opens controls without clearing app data.
