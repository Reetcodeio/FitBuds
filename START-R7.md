# Start FitBuds r7

This edition builds on your FitBuds r6 source. The full ZIP contains the browser app, FastAPI service, iOS workspace, Android Expo source, food database and local visual model. The separately downloadable CSV archive is for analysis or reuse. The app runs directly from its included SQLite index.

## Open your diary

Install Python 3.12. Unzip the project. Run the following in the **FitBuds** folder.

**Windows PowerShell**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m scripts.run_tracker --port 8000
```

**macOS or Linux**

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m scripts.run_tracker --port 8000
```

Open **http://127.0.0.1:8000**. Search, barcode matching, the planner and the included meal-photo model use local files. The initial Python installation needs Internet access. Local mode enables a premium preview. In **More → Meal planner, grocery list and more**, the planner opens under the same diary account. **Add food** supports name, brand, barcode and catalog browsing. For a quick check, enter barcode **01633636543505**, set the portion to **28 g**, then log it. The USDA granola record contributes **140 kcal**.

To keep an existing diary, make a backup of the r6 application directory and database, and open r7 using the same `TRACKER_DB` and `PHOTO_DIR` paths. Keep the original browser origin, port, saved tab session and phone bundle ID. Your local session token identifies the diary. If personal changes exist in the old source, merge them into a separate r7 working copy. The local database adds new tables on startup. Hosted PostgreSQL installations use the SQL migration below.

## Use a phone

For iPhone, run `bash Open-in-Xcode.command --device` on your Mac. Select your signing team, enable the HealthKit capability for the app ID and provisioning profile, and run the development build on a connected iPhone. The app requests read access to steps and active energy. Go to **More → Health connections**, grant permission and sync a date with activity. iOS may return no readable values after permission is declined.

For Android, install Node 22 or a compatible newer version, Android Studio with the Android SDK and a supported JDK. Connect the phone with USB debugging, reach the backend from that device, and run:

```sh
cd mobile
npm ci
npx expo run:android
```

Set `EXPO_PUBLIC_API_URL` to the FitBuds server reachable from the phone before building. Android emulators can normally use `http://10.0.2.2:8000`. A USB developer connection can use `adb reverse tcp:8000 tcp:8000` and `http://127.0.0.1:8000`. For a hosted build use HTTPS. Install or update Health Connect where required, allow Steps and Active calories, then sync a date. The native integrations require the custom FitBuds build. The browser supports Fitbit consent and inspecting imported totals. The app reads the two requested daily measures in the foreground. No reading for a date remains blank.

## Meal photos and diary entries

**More → Premium meal scan** opens the phone camera or image picker. On the phone you can choose device recognition (Apple Vision or Android ML Kit), the included server food model, or configured Google Gemini. Device recognition sends candidate names to your server. With the FitBuds model, the picture goes to your server, which runs the included 85 MiB CPU encoder. In the browser, open **Add food → Premium meal scan**. Select a food match and grams for each visible item, or search manually. Confirming writes ordinary editable diary entries. Recognition alone makes no diary entry. The model has 124 visual food names; catalog records and barcodes can identify many more products than the image model. A generic food name can match several preparations or brands.

Voice entry accepts dictation where the device supports it or typed text. For example, enter “150 g banana and 80 g apple,” choose each match and log both. The calendar and meal selectors, saved foods, barcode scanner, water, exercise and existing cooking tools continue through the same diary.

## Planning, insights and sharing

The meal plan builder covers 1–15 days with small rotating combinations that apply the profile's supported diet and allergen preferences. Add other foods and recipes manually. In the weekly view, review ingredient weights, recipe instructions when available, mark foods prepared, tick groceries, and log a planned food to its meal. **Insights** supports daily calories, grams or macro percentages, meal goals, net carbs and calorie adjustments. Each day can count logged exercise, the selected wearable, or neither. Changing the selected wearable changes which source is shown across dates. **More** includes multi-day copy, meal times, CSV and print, 24-hour read-only sharing, fasting timer, check-ins and membership. A diary share contains the selected day's meal names, food names and gram amounts. Notes stay private.

## Optional external services

Configure only the integrations you use. Keep all service credentials on the backend. The browser build takes its API origin from the page unless overridden. For hosted Supabase identity, rebuild the published web preview with the same public Supabase URL and publishable key as the mobile client.

| Service | Operator setup | User action |
| --- | --- | --- |
| Google Health for Fitbit | Enable Google Health API. Configure Google OAuth consent and restricted-scope approval for the intended audience, and register the exact HTTPS callback `/v1/health-links/fitbit/callback`. Set `FITBIT_CLIENT_ID`, `FITBIT_CLIENT_SECRET`, `FITBIT_REDIRECT_URI` and a Fernet `FITBIT_TOKEN_KEY`. Generate the key locally with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`, and keep it in your secret manager. | Connect and sync a chosen day's steps and active energy. Sending an individual logged food is a separate opt-in for nutrition-write access. Choose the food and local time, then send. Ambiguous deliveries require checking Fitbit before retrying. Local disconnect removes imported totals and the stored token. Google Account settings can revoke the provider grant. Copies already sent to Fitbit are managed there. |
| Optional cloud photos | Set `GEMINI_API_KEY` and `FITBUDS_PHOTO_MODEL` to an available image-capable Gemini model ID. | Choose Google for that photo. The backend resizes and re-encodes the image before transmission. The included CPU model works without those variables. |
| Live USDA/Open Food Facts lookup | Optional `FDC_API_KEY` and `OFF_LOOKUP=1`, with a descriptive `OFF_USER_AGENT` and contact. Public bulk downloads and the offline index need no keys. | Select **Search online**. The configured providers receive the search term. The barcode scanner can look up a missing public product when network lookup is enabled. |
| Grocery partner | Set a valid production `INSTACART_API_KEY`. | Send unchecked groceries to Instacart. The user reviews and checks out on the partner site. |
| Premium membership | A RevenueCat project with entitlement IDs (default `premium` and `plus`), server `REVENUECAT_SECRET`, `REVENUECAT_WEBHOOK_AUTH` and an optional HTTPS `FITBUDS_WEB_CHECKOUT` template containing `{app_user_id}`. Set the webhook endpoint to `/v1/billing/webhook`. | Open More for membership or restore. The local preview works without payment. Native app-store checkout and store receipts require the operator's own store release work. |

Run the hosted API as `api.tracker:app`. Existing r6 installations apply `supabase/migrations/0003_addons.sql` after the original migrations. Fresh installs apply 0001, 0002, 0003, 0004 and 0005 with the Supabase database owner, then use the original server role configuration. Local checkout testing can also grant an existing account a tier with `python -m scripts.access USER_UUID premium --until 2027-01-01`. A hosted production launch needs device testing, service approvals and real account setup. These downloads include source and a working local build.

## Catalog updates and export

The packaged file is `data/catalog-starter.sqlite3`. A complete later build publishes to `var/catalog.sqlite3`; this takes precedence. An explicit `FITBUDS_CATALOG` selects a different index. Keep the raw inputs and output on a volume with several gigabytes free. This command downloads both releases and builds a new, atomically replaced index.

```sh
python -m scripts.food_catalog --fetch-usda --fetch-off
python -m scripts.export_foods FitBuds_Food_Data.zip
```

The USDA URL is versioned. The Open Food Facts URL rolls forward as contributors update the dataset. To reproduce these exact release counts, use the original dated inputs with checksums from `data/catalog-provenance.json`. Pass their paths as `--usda branded.zip --off-tsv world-products.tsv.gz`. Additional rights-cleared newline-delimited JSON records use `--licensed feed.jsonl --source-name "Provider attribution"` alongside the public inputs. Each record accepts `id, name, brand, barcode, serving_g, version, per100`. Per-100-g keys are `kcal, protein, carbs, fat, fiber, sugar, sodium`, with sodium in milligrams. Each rebuild replaces the index with the supplied feeds. The app's dated diary snapshots keep their source and recorded nutrition. The API supports keyset-paginated export at `/v1/catalog/items`.

For the release counts, source data links, license terms and exclusions, read [DATA-SOURCES.md](DATA-SOURCES.md). For verification and remaining parity gaps, see the accompanying build report.
