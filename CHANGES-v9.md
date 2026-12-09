# v9: a MyFitnessPal-style diary

## v9.2: one theme, taken from the reference

v9.1 borrowed the reference's layout but kept the old steel-and-haldi colors and the Anek display font. v9.2 takes one reference whole: Jelly's "Mobile Calorie Tracker App" (https://dribbble.com/shots/26807483-Mobile-Calorie-Tracker-App). Its colors were sampled from the shot's images. No artwork, photo or brand was copied. Nothing in v9.2 needs a new native module, CocoaPods or a server change.

- **Colors** (all in `mobile/src/theme.ts`, light and dark):
  - Coral `#F8633E` is the only accent. It fills the gauge, the + button, check marks and the chosen chip.
  - Pages are near-white grey `#F4F4F4`, cards are white, and text is near-black `#111111` with grey `#5F5F64` for secondary text.
  - A peach wash (`#FCC9B9` fading into the page) sits behind the top of Today and the status bar.
  - Coral is never used for text on white (3.1:1). Coral links use `#B23A17` (6.0:1). Text on a coral fill is either black (6.2:1) or white on the deeper `#CF4420` (4.7:1).
  - Dark mode uses a warm near-black `#0E0D0C`, cards `#1C1A19` and a brighter coral `#FF7A52`.
- **Fonts**:
  - The whole app uses **Inter** (regular, medium, semibold and bold), as the reference does. The TTF files are vendored in `mobile/assets/fonts/` from Inter 4.001, so nothing has to be installed.
  - Inter is under the SIL Open Font License (`docs/licenses/Inter-OFL.txt`, https://github.com/rsms/inter).
  - Numbers use regular and medium weights, and bold is rare. `Txt` picks the Inter file that matches each weight, so no platform fakes bold.
  - Anek Devanagari still sets the Hindi names.
- **Design**:
  - Primary buttons are black pills.
  - Labels such as "Daily calorie goal", Carbs, Protein and Fat sit in thin outlined pills.
  - Shadows are softer and warmer.
  - The tab bar is white, with the active tab in black, a coral dot under it, and the coral + in the middle.
- **Today**:
  - The date pill and a row of white day tiles sit on the peach wash.
  - The gauge has longer ticks that warm from pale peach to coral as you eat, grey beyond that, with a thin coral arc inside. A 🔥 sits above the calories-left number.
  - The MyFitnessPal sum (Goal − Food + Exercise) is one quiet row under the gauge.
  - The macro cards have a thin ring around 🍚 / 🍗 / 🧈. The number is in regular weight, with "of N g" in grey.
  - Meal cards follow the reference. Each has the meal name, its foods, a coral **Add food** link and emoji macro chips. A peach tile on the right shows the meal (🍳 🍛 🍲 🥟) and its calories in a dark pill.
  - The Scan a meal card is now white with a coral lens badge.
  - The emoji are decoration: screen readers read the labels around them.
- **Scanner**:
  - Thin white corner brackets and a coral scan line.
  - The **Log [dish]** pill is white with a coral check.
  - The chosen dish chip is coral and the others are white.
- **Accessibility fix**: the + on each meal card used to be a button inside another button, which VoiceOver can't reach on iOS. The meal name and the Add food link are now separate buttons.
- **Checks**:
  - All four browser scripts pass, along with the 62 tests, TypeScript, ESLint and the iOS Hermes bundle (Inter included).
  - Screenshots were checked at 320 pt and 393 pt, in light and dark. On narrow phones the gauge number shrinks so it stays inside the arc.

## v9.1: premium look and a real scanner

The visual direction follows three Dribbble shots the owner chose: "Mobile Calorie Tracker App" by Jelly, "AI Food Calorie Tracker App Redesign" by Mohammad Ali, and "App Store Screenshots Design – Calorie Tracker App" by Helal Hossain. They were read for their patterns only: no artwork, photos or brand was copied, and the app keeps its own steel-and-haldi colors. Nothing in v9.1 needs a new native module, CocoaPods or a server change.

- **Today**:
  - A date pill and a white hero card with a week strip (a dot marks days with food).
  - A semicircle **gauge of tick marks** that fills as you eat, the calories left in large type, and Food and Exercise tiles.
  - Three macro cards with a ring around a carbs, protein or fat glyph.
  - A dark **Scan a meal** card, then Search food, Barcode and Quick add.
  - **Meal cards** (Breakfast, Lunch, Dinner, Snacks), each with its foods, macro chips, calories and a + button.
  - Exercise, Water and Weight cards.
- **Scanner** (new, full screen, the tab bar hides):
  - A live camera inside the app instead of the system camera, with a back button, a light (torch) toggle, a status pill and a viewfinder.
  - The viewfinder has breathing corner brackets, a framing grid and a scan line that sweeps up and down.
  - Switch between **Food** and **Barcode**. Food takes a photo with the shutter; Barcode reads the code live or lets you type the digits.
  - After a photo, the pill steps through *Finding the dish… Estimating the portion… Checking nutrition…*.
  - The matching dishes then appear as chips under the viewfinder, each with its calories and match score. A white **Log [dish] ✓** pill confirms the chosen one.
  - Library, Retake and the development sample are one tap away.
  - With Reduce Motion on, the animations stop and there's no wait.
- **Add food**: a pill-shaped search bar with a barcode button, Scan meal / Barcode / Quick add tiles, and food-group chips instead of a list.
- **Throughout**:
  - Larger corner radii and a soft shadow under white cards in light mode.
  - The + button sits in the middle of the tab bar.
- **Checks**:
  - All four browser scripts were updated and pass, with the scanner included.
  - The 62 tests, TypeScript, ESLint and the iOS Hermes bundle all pass.
  - The scanner was checked at 320 pt and 393 pt, in light and dark.

v9 rebuilds logging around the way MyFitnessPal works. Its diary shows your goal, the food you ate and the exercise you did, and the calories remaining. MyFitnessPal defines its target as net calories: food minus exercise. Every meal has **Add food**. The amount is a **serving size** times a **number of servings**. **Quick add** logs calories without choosing a food. Scanning is an extra on top of that. In v9, the photo and barcode scanners, Cook mode and Ideas are add-ons around the same diary.

## Tabs

**Today** · **Diary** · **Progress** · **More**, plus the **+** button.

- **Today** is the dashboard: the thali ring, Goal − Food + Exercise = Remaining, Log food, and one tile each for Barcode scan, Meal scan and Quick add. Below those: each meal's calories, exercise, water and the latest weight.
- **Diary**: step through the days with ‹ ›, see the remaining line, then Breakfast, Lunch, Dinner and Snacks.
  - Every meal is always listed with **Add food**, plus a ··· menu with Quick add, Copy from yesterday and Save as a meal.
  - Below the meals: Exercise (Add exercise), Water (a 250 ml glass at a time) and **Nutrition**.
  - Tap any entry to change its amount, or remove it.
- **+** opens a sheet: Log food, Barcode scan, Meal scan, Quick add, Exercise, Water, Weight, Record my cooking.
- **Progress**: weight, and the last seven days. Tap a day to open it in the Diary.
- **More**:
  - Add-ons: Record my cooking and Meal ideas.
  - My lists: My foods and Saved meals.
  - Goals: diet and calorie goal, katori and roti sizes.
  - Allergies, chai, privacy and your data.

## Add food

- **Searching.** The search box comes first. Each result shows its serving and calories, for example "1 katori, 150 g · 208 kcal". The **+** on a row logs one serving at once; the screen stays open so you can add more.
- **Before you search.** The list shows History: foods you've logged and your favorites.
- **The three tabs:**
  - **All**: search results, and food groups to browse.
  - **My meals**: meals you saved, one tap to add.
  - **My foods**: **Create a food** with a name, brand, serving size, grams per serving and label values, plus the package labels you entered.
- **Under the search box:** Barcode scan, Meal scan and Quick add.
- **Food screen.** Choose a **serving size** (the food's own unit, a ladle for dishes, or grams), then the **number of servings**. There are buttons for ½, 1, 1½ and 2.
  - The screen shows the grams and the calories, with carbs, fat and protein as a share of the energy.
  - Oil, chai milk and sugar, ingredients and the USDA source are on the same screen.
- **Quick add.** Calories and optional protein, carbs and fat. If you leave calories blank and enter macros, the calories are calculated from them (4 kcal/g for protein and carbs, 9 kcal/g for fat). Quick adds can be edited or removed like any entry.

## Back end

All new writes are idempotent on a client ID and scoped to the account. They live in the new file `api/logbook.py`, and each has tests in `tests/test_logbook.py`.

| Route | What it does |
|---|---|
| `POST /v1/diary/quick`, `PUT /v1/diary/quick/{id}` | Quick add and edit it. Stored as a private one-serving food; it never shows up in search. |
| `POST /v1/diary/copy` | Copy one meal from one day to another. |
| `POST /v1/foods/mine`, `GET /v1/foods/mine`, `DELETE /v1/foods/mine/{id}` | My foods. Removing a food hides it but keeps old entries reopenable. |
| `POST /v1/exercise`, `DELETE /v1/exercise/{id}` | Exercise: name, minutes, calories burned. |
| `PUT /v1/water` | Water for a day, in ml. |
| `GET /v1/diary` | Now also returns `exercise`, `exercise_kcal` and `water_ml`. |
| `GET /v1/foods/search` | Now also returns `serving_kcal`, the calories in the default serving. |

- **Entry order.** Entries now keep the order they were logged in. Before, they came back sorted by their random ID.
- **New tables.** `exercise_entries` and `water_logs`, in `api/schema.sql` and the generated Supabase migration. Account export includes them, and account deletion removes them.
- **Migration script fix.** `scripts/migration.py` had dropped the `cooks` table's row-level security policy. The checked-in migration had it, but regenerating would have removed it. That is fixed.

## Fixes found on the way

- **Tabs could ignore a tap while data was loading.** A tap during a refresh did nothing. Tabs now switch at once and reload behind the screen. An older, slower reply can no longer overwrite a newer day.
- **Test count.** Two test files imported the shared test class into their own namespace, so its tests ran twice. v8.3's "69 tests" included those duplicates. Each test now runs once: **62 tests**, 7 of them new for v9.
- **Xcode 27.** It has no Simulator.app. The launcher now opens Device Hub after the build.

## Verified

- Python: 62 tests and ruff.
- App: TypeScript and ESLint.
- Web export and four browser scripts:
  - `browser-smoke`: meal scan → weighed portion → edit → reload → hidden numbers → Hindi search.
  - `browser-onboarding`: setup → chai → save a meal and add it again → group fallback → Ideas → delete account.
  - `browser-cook`: Cook mode at 320 pt and 412 pt.
  - `browser-diary` (new): one-tap add, 1½ servings, quick add and editing it, Create a food, exercise raising the remaining calories, water, removing an entry, Nutrition, copy from yesterday. Run at 320 pt and 412 pt.
- Screenshots in light and dark.

Sources for the MyFitnessPal behaviour:
- [How does MyFitnessPal calculate my initial goals?](https://support.myfitnesspal.com/hc/en-us/articles/360032625391-How-does-MyFitnessPal-calculate-my-initial-goals)
- [What is Quick Add?](https://support.myfitnesspal.com/hc/en-us/articles/360032621971-What-is-Quick-Add)
- [How do I add a food to my food diary?](https://support.myfitnesspal.com/hc/en-us/articles/360032274592-How-do-I-add-a-food-to-my-food-diary)
- [How do I add an item to My Foods?](https://support.myfitnesspal.com/hc/en-us/articles/360032623471-How-do-I-add-an-item-to-My-Foods)
