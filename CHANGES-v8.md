# v8: bug hunt and Apple-style interface

## v8.3: everyday Indian foods, drinks and street food

**100 everyday foods with USDA values (new kind `food`).** Fruits, nuts and seeds, grains and millets, vegetables, dairy and eggs, energy and sports drinks (Red Bull, Monster, Rockstar, Gatorade, Powerade), soft drinks and juices, tea and coffee, and packaged snacks. Each one is listed in `data/everyday-foods.tsv` with its English and Hindi names, common spellings and a USDA SR Legacy FDC ID. `scripts/build_everyday.py` copies the nutrients per 100 g from `data/usda-sr-legacy.json` and takes each serving weight from the same release's `food_portion.csv` (a USDA household measure, a millilitre amount at USDA's own density, or a fixed serving that the row explains). The values are not reviewed recipes, so they show in production without the dietitian gate. The portion screen shows the USDA name, FDC ID and where the serving weight came from.

**28 new recipe drafts.** Healthy home (sprouts chaat, fruit chaat, moong dal chilla, oats upma, oats with milk, vegetable dalia, quinoa pulao, paneer tikka, chicken tikka, tawa fish, egg white bhurji, roasted makhana), breads (jowar and bajra roti), drinks (sattu sharbat, nimbu pani, sweet lassi, cold coffee, haldi doodh), street food (pani puri, bhel puri, vada pav, chole bhature, khaman dhokla, aloo tikki, sev namkeen) and sweets (jalebi, besan ladoo). They are development fixtures like the first 100 and have rows in `data/recipe-review.csv`, so production hides them until review.

**13 new USDA ingredients** for those recipes and for Cook mode: apple, papaya, pomegranate, makhana, moong sprouts, brewed coffee, maida, jowar flour, bajra flour (generic millet flour as a proxy), quinoa, dalia (bulgur as a proxy), murmura and pav (dinner rolls as a proxy). Cook mode recognises their Hindi and common names.

**Allergen, diet and Jain screening is complete for every ingredient key.** Before, the recipe map covered only wheat, milk, egg and fish ingredients; it now also covers ghee, cream, peanut, tree nuts, sesame, mustard, soy and shellfish. No earlier recipe used those ingredients, so no earlier result changes, but the new recipes need it. Lamb, salmon, shrimp and every chicken cut count as non-vegetarian; egg white counts as egg. Mushroom, honey and sprouts are left out of Jain meals. Everyday foods only appear in Log; Ideas still suggests recipes only.

**Packaged brands come from the barcode scanner, not hand-typed data.** Indian brands (for example Sting, Glucon-D, Thums Up, Maaza, Frooti, Bournvita) are not in the catalog. Scanning a pack uses your saved label first, then the Open Food Facts cache. Live Open Food Facts lookup stays off until `OFF_LOOKUP=1` and `OFF_USER_AGENT` are set for the API. Drinks that Open Food Facts lists per 100 ml are still entered from the label once, because the app does not guess grams from millilitres.

**Small fixes.** The welcome photo is dimmed slightly in Dark Mode. Foods without ingredients no longer show an empty "See ingredients" row.

## v8.2: keychain fix for Simulator builds

**Symptom.** "Couldn’t open the diary: Calling the 'getValueWithKeyAsync' function has failed → A required entitlement is not present."

**Cause.** `scripts/ios_simulator.py` built the app with `CODE_SIGNING_ALLOWED=NO`. An unsigned app has no `application-identifier`, so the keychain that `expo-secure-store` uses rejects it (`errSecMissingEntitlement`, -34018).

**Fix.** The script now signs ad hoc (`CODE_SIGN_IDENTITY=-`, "Sign to Run Locally"), the same way Xcode signs Simulator builds, so no developer team is needed. As a safety net, the local development identity (used only when Supabase isn't configured) is kept in memory for the current run if the keychain still can't be reached. Hosted sign-in never falls back: its session stays in the keychain.

## v8.1: launch fix for Xcode 27 (iOS 27 SDK)

**Symptom.** The app was built with Xcode 27.1 and quit as soon as it opened: `EXC_BREAKPOINT` in `_UIApplicationEvaluateRuntimeIssueForNoSceneLifecycleAdoption`.

**Cause.** Apps built with the iOS 27 SDK must use the UIScene life cycle, or UIKit stops them at launch. Expo SDK 55's iOS template creates the window in the app delegate, which no longer satisfies that rule. Nothing in the app's JavaScript or Python code is involved.

**Fix.** `AppDelegate.swift` still prepares React Native. A new `SceneDelegate` in the same file creates the window and passes incoming links to React Native. `Info.plist` declares the scene in `UIApplicationSceneManifest`. The Xcode project file, the CocoaPods setup and the dependencies are unchanged.

**Keep this fix.** Running `npx expo prebuild` would regenerate `ios/` and remove it.

v8 has two parts. First, a bug hunt using the Claude-BugHunter method: two-account replay on every route that owns data, malformed and boundary inputs, business-logic edges, and a read of the mobile code. Second, a complete rebuild of the interface on Apple's Human Interface Guidelines, using only two colors.

## 1. Bug hunt

### Security result

Account B replayed account A's IDs on 14 data-owning routes, using every verb: diary GET, PATCH, DELETE and POST; package labels; cooks; favorites; saved meals (log, rename, delete); and scan feedback. **No cross-account read or write succeeded.** Row ownership and the hosted-mode row-level security hold.

None of the 500 errors below exposed a stack trace or internals; the client only saw `Internal Server Error`. Under BugHunter's 7-question gate they count as reliability defects, not security vulnerabilities. They are fixed anyway.

### Backend fixes (each has a regression test)

| # | Bug | Effect before | Fix |
|---|-----|---------------|-----|
| 1 | `NaN` or `Infinity` in any JSON body | 500 instead of 422. FastAPI's error tried to echo the bad value and could not encode it | New 422 handler returns only location and message (`tests/test_api.py::BugHuntRegressionTest`) |
| 2 | `/v1/progress?date=0001-01-01` | 500 date overflow | Every date input is limited to 1900–2200 |
| 3 | Package label with huge or impossible values | 500 at `1e308`; a kJ figure typed as kcal (2,090 kcal per 100 g) was accepted and inflated totals | Values per 100 g are capped at physical maximums (900 kcal, 100 g of each macro, 40 g sodium), and protein, carbs and fat together must fit the serving |
| 4 | Product name of only spaces | A food with no name was saved | Rejected: "Enter the product name." |
| 5 | Data export when a shared photo is missing | The whole export failed with 500 | Export finishes and marks that scan `photo_unavailable` |
| 6 | Reopening a cooked dish from the diary | "Food unavailable." Cooks are not in the dish list | New `GET /v1/foods/item/{key}`, scoped to the account |
| 7 | Allergy that recipes don't record, such as "coconut" | Ideas went silently empty | Ideas says which allergens it can screen for, and why the list is empty |
| 8 | Video AI returns a list, a string or bad events | 500; `servings: 4.0` was dropped | Clean 502; whole-number floats are accepted |
| 9 | `/v1/cook/sample` in production | Demo data was reachable in production | 404 in production |

Hardening: ingredient search and group search queries are capped at 100 characters, and Ideas reads kitchen sizes once per request instead of once per dish.

### App fixes

| # | Bug | Effect before | Fix |
|---|-----|---------------|-----|
| 10 | Logging a cook on iPhone | The fallback ID (`Date.now() + Math.random()`) is not a UUID, so the server rejected every log where `crypto.randomUUID` is missing | `expo-crypto` UUID, kept for retries so a timeout can't add the cook twice |
| 11 | Double tap in Cook mode | The busy check read stale state, so two saves or logs could go through | Ref-based guard |
| 12 | Barcode camera after a failed lookup | It fired lookups several times a second until rate-limited (429) | Reads one code, then offers Scan again |
| 13 | Changing the dish after a failed save | Stuck on "Scan feedback already recorded" (409) | Feedback is sent once per scan and dish. A 409 or 422 no longer blocks logging |
| 14 | Chai quick-add and saved meals shared one save key | A failed chai add could be reused as the key for a saved meal | Separate keys |
| 15 | App left open past midnight | New entries went to today while the screen still showed yesterday | Reloads when the app returns to the foreground on a new day |
| 16 | Editing targets | Earlier protein, fat and carb edits were silently dropped | Preloaded and kept |
| 17 | Cook totals | Stayed stale until Update totals was tapped, so Save could store different numbers from those shown | Totals refresh after each edit; Save is disabled while a line is invalid |
| 18 | Error messages | "Input should be greater than or equal to 15" with no field name; proxy error pages showed as "Could not reach the API" | "Weight must be at least 15."; an honest status message for non-JSON replies; a real offline message with a Search by name action |
| 19 | Logging a weight with an empty field | Sent 0 and got a confusing error | Checked on the phone first |

## 2. Interface

### Direction

The app is for Indian home cooking. The two colors come from that kitchen:

- **Steel** is the stainless thali and katori. Every neutral in the app (text, separators, backgrounds, surfaces) is this one cool blue-grey hue at different weights.
- **Haldi** (turmeric) is the only accent. It marks calories eaten, the main action and selected items.

There is no third color. Errors appear in an inverted steel banner with an alert symbol and words, so meaning never depends on hue alone. Going over a target uses the same neutral colors (plan v1.2, section 18.4).

**Signature:** the Today screen draws the day as a thali. The ring fills with haldi as calories are eaten, a steel marker shows where the fill has reached, and three katoris on the rim fill with protein, carbs and fat. The rest of the app stays quiet: inset grouped lists, system controls and no decoration.

### Tokens (`mobile/src/theme.ts`)

| Role | Light | Dark | Contrast on surface (light / dark) |
|------|-------|------|------------------------------------|
| ink: text | #111820 | #EEF2F5 | 17.9 / 15.1 |
| ink2: secondary text | #4A5865 | #A9B5C0 | 7.3 / 8.1 |
| ink3: tertiary text | #5F6C78 | #8F9CA8 | 5.4 / 6.1 |
| haldiInk: accent text | #875400 | #F5C04A | 6.4 / 10.1 |
| haldi: fill, primary button | #F2B21B | #F2B21B | ink on haldi 9.5 |
| border: control edges | #7C8995 | #6E7B87 | 3.6 / 3.9 (3:1 needed) |

Increase Contrast moves secondary text one step toward ink. The calorie ring is only 1.5:1 against its track in light mode, so it never carries meaning alone: the steel marker and the numbers in text do.

**Type:** controls and reading text use the system font (SF Pro on iOS), so the app feels native. Anek, designed for Indian scripts, is used for large titles, dish names and the calories-left number, with Anek Devanagari for Hindi names. Sizes follow iOS text styles (body 17, footnote 13, large title 34) and scale with the phone's text-size setting.

### Navigation

There were 6 tabs, and one of them, Scan, was an action. Now there are **Today, Cook, Ideas and Me**, plus a separate round **Log food** tab at the trailing end, in the same position iOS gives its search tab. Log food is a destination with every way to log in one place: photo, library, search, barcode, saved meals and recent foods. Saving a usual meal moved to Today; managing saved meals moved to Me.

### Apple guidelines applied (from the bundled HIG pages)

- `tab-bars.md › Best practices`: "Use a tab bar to support navigation, not to provide actions." Tabs only navigate, there are no more than five, and each has a one-word label.
- `buttons.md`: one prominent (haldi) button per screen, placed in a footer within thumb reach; every button has a pressed state.
- `dark-mode.md`: light and dark appearance follow the system, with no in-app switch (`userInterfaceStyle: automatic`, and the iOS `Info.plist` and splash colorset updated).
- `accessibility.md`: touch targets of at least 44 pt; text reflows at 320 pt width, rows move long values under their titles, and segmented controls become lists when they don't fit; Reduce Motion stops the ring animation.
- `writing.md`: "Adopt capitalization rules … then apply them consistently." Sentence case is used everywhere, matching the plan's voice. Buttons and results use the same words ("Add to lunch" leads to "Added to lunch").
- `motion.md`: one motion only, the thali filling, about 650 ms and skipped with Reduce Motion.

**Deliberately left out:** Liquid Glass and blur. It needs `expo-blur`, a new native module, which would force a new pod install in your Xcode project, so the bars use solid steel surfaces. No native dependencies were added in v8.

## 3. Verification

- Python: 46 unit tests (39 existing + 7 new regression tests), `ruff check` and `ruff format --check` all pass.
- Mobile: `tsc --noEmit` and `eslint` both pass.
- Browser (Expo web export with the local API), all passing:
  - `scripts/browser-smoke.cjs`: sample scan → weighed portion with less oil → edit → reload → hidden numbers → Hindi search.
  - `scripts/browser-onboarding.cjs`: age gate, Jain diet, calibration, chai quick-add, saved meal, group fallback, Ideas, account deletion.
  - `scripts/browser-cook.cjs`: at 320×568 and 412×840, including reopening the logged cook (bug 6).
- A screenshot tour of 21 screens in light and dark mode, with no page errors. The only console line is the expected 404 from an unknown test barcode.

**Not verified here:** a native iOS or Android build, a physical iPhone, Dynamic Type at accessibility sizes (the web preview can't reproduce it), VoiceOver, and the updated Maestro flow (`.maestro/smoke.yaml`).
