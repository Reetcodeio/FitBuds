# fitbuds r6

r6 fixes the bugs and security issues found by a security audit of r5 (run with Cloudflare's security-audit skill; the report ships separately as `security-audit-run-1.zip`) and makes the app easier to use. The peach and coral colours are unchanged.

## Bug fixes

- **Logging a food from a photo suggestion works.** Choosing a food that Apple Vision or package text suggested and pressing Add failed with a server error, because those suggestions have no match score. The diary now saves them (`api/main.py`).
- **The account export includes every water addition** (`water_additions`), not only the daily total (`api/main.py`).
- **Deleting the account also removes the step counts saved on the device.** The delete screen now says so (`mobile/src/TodaySteps.tsx`, `mobile/App.tsx`).
- The video AI's HTTP client is closed after each analysis (`api/cooking.py`).

## Security fixes

- **A cooking-video analysis no longer blocks the rest of the app.** The analysis used to hold the local database's write lock for the whole AI call, so other requests failed after 12 seconds. The account check and spoon sizes now use a short transaction that closes before the AI call (`api/cooking.py`).
- **Video uploads are refused before they're read when the sign-in is missing.** The server used to buffer up to 200 MB of an anonymous request before rejecting it (`api/main.py`).
- **Signed-in limits are per account.** Barcode lookups and photo recognition were limited by network address before sign-in, so anonymous traffic, or many users behind one proxy address, could use up everyone's allowance. They're now limited per account after sign-in (90 lookups and 30 photos a minute). Address-based limits remain only on the two routes that work without signing in (`api/main.py`, `api/packages.py`).
- **A local server caps paid video analyses as a whole** (10 a minute). Local sessions are free to create, so a per-session limit didn't protect the Gemini key when the API is on your Wi-Fi in `--device` mode (`api/cooking.py`).

Regression tests for all of the above are in `tests/test_r6_fixes.py`. Each fails on r5 and passes on r6. All 82 tests pass.

Still to check on your hosted setup (not fixable from the code alone): whether the proxy forwards real client addresses, its maximum request size, and the API's memory limit. See `NEEDS-VALIDATION.md` in the audit.

## Easier to use

- **Today:** "Start your next habit" became **Meal ideas**, and its line says what you'll get ("Dishes that fit the 640 kcal left today", or how to set a goal first). Its button is a black pill like every other main button, replacing the one-off blue. With no goal, the dial says "No goal yet. Set one in More."
- **Water:** the water screen has 250, 330, 500 and 750 ml buttons, the Add button shows the amount ("Add 500 ml to diary"), and an invalid amount gets a clear message. A food photo only asks "Is this drinking water?" when the photo looks like water.
- **Guide:** the Skip button fits on one line. Tips now match the app, such as where the days are and how water photos work. The step counter is announced to screen readers.
- **Keyboard and touch:** a clear 3 px focus ring on the web for keyboard users, which shows on the orange card too. Buttons, cards and tiles shrink slightly when pressed, except with Reduce Motion on. "Add exercise" is now a full 44 pt touch target.
- The web preview in `preview/` was rebuilt from this source.
