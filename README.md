# FitBuds r7

Start with [START-R7.md](START-R7.md) for the browser, iPhone and Android builds, device and provider setup, the included food model, and the 3.35 million-record catalog. [DATA-SOURCES.md](DATA-SOURCES.md) documents the data and its licenses.

## Earlier releases

What changed in r6, including the security fixes: [CHANGES-r6.md](CHANGES-r6.md).

For the current tracker, see [TRACKER-EDITION.md](TRACKER-EDITION.md). To install on a connected iPhone, run `bash Open-in-Xcode.command --device` on your Mac.

**New in v9:** the app now works like MyFitnessPal. The Diary shows Goal − Food + Exercise = Remaining and Breakfast, Lunch, Dinner and Snacks, each with Add food. Search shows calories per serving with one-tap add, plus Quick add, My foods, My meals, copy from yesterday, exercise, water and a Nutrition view. Barcode scan, meal scan, Cook mode and Ideas are add-ons. v9.1 adds a premium look (tick-mark calorie gauge, macro rings, meal cards) and a full-screen scanner with scan animations. v9.2 re-themes the whole app after one reference, Jelly's "Mobile Calorie Tracker App": coral on white and near-white grey, a peach wash on Today, black pill buttons and the Inter font. See [CHANGES-v9.md](CHANGES-v9.md).

**v8:** a full interface rebuild on Apple's design principles in two colors (steel and haldi), with light and dark appearance, plus fixes for 19 bugs found in a security and reliability pass. See [CHANGES-v8.md](CHANGES-v8.md).

**New: Cook mode.** List what went into the pot and the app totals it and each serving. Recording yourself cooking is built but has no video AI yet: a local test server shows a labelled demo instead. See [docs/cook-mode.md](docs/cook-mode.md). The 80,000–100,000 photo training dataset plan is in [docs/dataset.md](docs/dataset.md).

**Building on iPhone or Simulator?** Start with [XCODE-START.md](XCODE-START.md). The Xcode workspace and Mac launcher are included.

A local-first development setup for a native Expo app and a FastAPI nutrition service. Search foods from around the world, confirm the dish and portion, and reopen a saved diary entry. The Mac-hosted development API uses Apple Vision to suggest foods from photos and read package text. The attributed sample photo has a separate demonstration path. Water and portion sizes require confirmation. All 149 recipe drafts are visibly marked for review. 100 everyday foods (fruit, nuts, energy drinks, juices, packaged snacks) use USDA values directly.

## Try the working product in a browser

Install Python 3.12. Extract the ZIP, open a terminal in the folder containing this README, and run the following. The included browser preview is an export of the same Expo app. It runs on your computer and needs no account, API key, Node installation or model download.

**macOS or Linux**

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m scripts.run_tracker --port 8000
```

**Windows PowerShell**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m scripts.run_tracker --port 8000
```

Open **http://127.0.0.1:8000** in the same computer’s browser. Keep the terminal open. Press Ctrl+C to stop. The first package installation needs internet. Subsequent local demo runs use the installed packages and bundled data.

1. Today opens your personal local diary. Tap **Log food** for search and **Scan barcode** for a package.
2. In **Diary**, select the plus beside a meal, search for a food and log a serving. Tap the entry to adjust its weight.
3. In **Today**, log steps, exercise or water. Choose **Set goal** to calculate a daily target.
4. Use **Browse food library** for all USDA food groups. Search finds recipes such as avocado toast, sushi bowls and kachori.
5. Open **More → Meal planner, grocery list and more** for the planner, insights, activity, export and sharing.

Local browser sessions are tab-scoped by default. On your personal computer you can turn on **Remember this diary in this browser** in More. On iPhone the client uses the existing secure storage mechanism.

## Run the Expo source on iOS or Android

Install Node 22 LTS or a compatible newer version, npm, and Python 3.12. The mobile lockfile pins Expo SDK 55, React Native 0.83.10 and React 19.2. Use a matching development build or compatible Expo Go version. Local native builds use the iOS toolchain on macOS or the Android SDK and a configured device/emulator.

**Terminal 1**, from the repository root with the Python environment activated:

```sh
python -m scripts.seed
python -m uvicorn api.tracker:app --host 127.0.0.1 --port 8000 --no-access-log
```

**Terminal 2**, from the repository root:

```sh
cd mobile
cp .env.example .env
npm ci
npm start
```

PowerShell can use `Copy-Item .env.example .env`. Press **i** for a configured iOS simulator or **a** for Android. For a native development build use `npm run ios` or `npm run android`. For source-based browser development use `npm run web`. Run either the API service or the bundled preview on port 8000, one at a time.

| Where the app runs | API address and setup |
|---|---|
| Browser or iOS simulator on the same Mac | Keep `EXPO_PUBLIC_API_URL=http://127.0.0.1:8000`. |
| Android emulator or USB-attached Android phone | Run `adb reverse tcp:8000 tcp:8000` and use the same loopback address. |
| Physical iPhone or a phone connecting over Wi-Fi | For a private, trusted development LAN, start Uvicorn with `--host 0.0.0.0` and set the mobile API address to `http://YOUR_COMPUTER_LAN_IP:8000`. Restart Metro after changing the address. Use the device’s development client or a private HTTPS endpoint if its network security settings require TLS. |
| Hosted credentials | Use HTTPS, disable development sessions and follow `docs/hosted.md`. Never put a database password or service-role key in the mobile environment. |

The service creates `var/tracker.sqlite3` on first run. Health is at `/health` and the interactive contract is at `/docs`. A local `POST /v1/dev/session` returns a bearer token. Keep it private and authorize the interactive docs with an Authorization header. `APP_NAME` defaults to **AI Calorie Tracker**.

## Verify and maintain

```sh
python -m pip install -r requirements-dev.txt
python -m unittest discover -v
python -m ruff check api ml scripts tests
cd mobile
npm ci
npm run typecheck
npm run lint
npx expo install --check
npx expo export --platform all --output-dir dist
```

To run the fitbuds browser regression, start the preview with a disposable local database, install Playwright and its Chromium browser, and run the script from the project root.

```sh
npm install --prefix .smoke playwright
.smoke/node_modules/.bin/playwright install chromium
NODE_PATH="$PWD/.smoke/node_modules" SMOKE_URL=http://127.0.0.1:8000 node scripts/browser-tracker.cjs
```

The earlier browser scripts and Maestro flow exercise the previous interface.

For a locally installed native build and connected device, run `maestro test .maestro/smoke.yaml` from the root. The flow opens Today, steps, food search and the barcode controls without saving a diary entry. Physical camera recognition requires an iPhone check.

| Folder | Contents |
|---|---|
| `mobile/` | Expo app, fonts via pinned dependencies, account client, onboarding, diary and camera/gallery/barcode interfaces |
| `api/` | Request validation, nutrition and targets, recognition, feedback, protected diary and account services |
| `supabase/migrations/` | Repeatable PostgreSQL schema, RLS, pgvector and private bucket |
| `data/` | 112 traceable USDA ingredients, 7,793 USDA reference foods, 149 original development recipe drafts and review register, separate Open Food Facts cache sample |
| `ml/` | Photo-drive forms, dataset preparation and consent checks, training notebook, class map, ONNX fixture, evaluation and release registry |
| `docs/` | Verification results, data sources, privacy and consent, model operations, beta and store checklist |
| `preview/` | Compiled Expo browser edition used in the local demonstration |

See **docs/verification.md** for the evidence and remaining release dependencies.

## Complete r7 snapshot

The [r7-fixed-20261202 release](../../releases/tag/r7-fixed-20261202) contains
the original source ZIP. Use that ZIP for the complete bundle, including
`data/catalog-starter.sqlite3` and `Food-Exports/expanded-foods-01.csv`
through `expanded-foods-04.csv`. If you already cloned the repository,
copy those five files from the archive's `FitBuds/` directory into the same
relative paths in your clone.
