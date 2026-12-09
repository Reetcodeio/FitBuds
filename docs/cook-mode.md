# Cook mode: calories from a cooking video

You record yourself cooking. The AI watches the video and lists each ingredient you add, when you add it and how much. The app turns that list into calories, protein, carbs and fat for the whole pot and for each serving.

## How it works

```
Cooking video (camera or gallery)
  → POST /v1/cook/analyze           the video goes to the video AI, then the uploaded copy is deleted
  → ingredient timeline             t, ingredient, amount + unit, grams, evidence (scale / spoken / visual), confidence
  → grams                           USDA household measures for tsp, tbsp, cup and ml; scale and stated grams as given;
                                    the AI's estimate for pieces, pinches and katoris
  → nutrition                       USDA FoodData Central values per 100 g × grams. The AI never outputs calories.
  → review screen                   lines marked "Check" need a look: low confidence, a visual guess for oil or ghee,
                                    an unmatched name, or a cooked-food entry
  → POST /v1/cooks                  saved with the cooked pot weight and servings
  → POST /v1/diary (food cook-…)    log the grams you eat
```

**What the AI decides:** which ingredient, how much and when. **What the app decides:** every nutrition number, from USDA data, so each number can be traced to an ingredient line.

## Turn on the real video AI (Gemini)

1. Create an API key in Google AI Studio.
2. In the terminal that starts the API:

   ```sh
   export GEMINI_API_KEY="your key"
   export GEMINI_MODEL="gemini-3.8-flash"   # optional; any current Gemini model that accepts video
   .venv/bin/python -m uvicorn api.tracker:app --host 127.0.0.1 --port 8000 --no-access-log
   ```

   The Xcode launcher (`bash Open-in-Xcode.command`) inherits these variables if you export them first.
3. Check it: `curl -s -X POST http://127.0.0.1:8000/v1/dev/session` gives a token. Then
   `curl -s -H "Authorization: Bearer TOKEN" -F "video=@my-cook.mp4;type=video/mp4" http://127.0.0.1:8000/v1/cook/analyze`.

Without a key, development falls back to a **fixed sample timeline** (`data/cook-sample.json`). The app labels it "Sample timeline. It was not made from a video." Production refuses to run without a real provider.

The key stays on the server. Never put it in the mobile `.env`.

**Cost and privacy:** each video is uploaded to Google's Files API for analysis and deleted right after. Google bills per request according to its current pricing. Short clips cost less. Tell users their video is sent to a third-party AI service and not stored by the app.

## Recording tips for users (also shown in the app)

- Keep the pan and your hands in the frame.
- Say the amounts out loud: "two tablespoons of ghee". Spoken amounts are much more reliable than visual guesses.
- Keep a kitchen scale's screen visible if you have one. Its reading wins.
- Weigh the finished pot. Without it, per-100 g values use the raw weight, which ignores water boiled off or added.
- Calibrate your own spoons with `PUT /v1/portions/spoons` (`tsp_ml`, `tbsp_ml`). Your spoons then replace the standard 4.93 / 14.79 ml.

## Ingredient data

`data/ingredients.json` now has 90 USDA SR Legacy 2018-04 ingredients, imported from the same official archive as before (SHA-256 `b808172…`): ghee (butter oil, anhydrous), mustard, sunflower, olive, coconut, soybean and peanut oil, **raw** toor, masoor, moong, urad, chana, rajma and rice, meats, nuts, spices and more. `data/ingredient_portions.json` holds USDA household measures (tsp, tbsp, cup, pieces). Rebuild both from the archive:

```sh
python -m scripts.import_usda path/to/FoodData_Central_sr_legacy_food_csv_2018-04.zip
python -m scripts.import_portions path/to/FoodData_Central_sr_legacy_food_csv_2018-04.zip
```

Known gaps: USDA has no paneer (queso fresco proxy), garam masala, jaggery, poha or Indian-size green chilies. IFCT values should replace proxies once their terms are cleared.

## Measure accuracy (do this before trusting any number)

1. Record real cooking sessions. Weigh every ingredient. Write one row per addition in `ml/cooking-sessions.csv`:

   | session_id | video_file | t_seconds | ingredient | grams | cooked_weight_g | notes |
   |---|---|---|---|---|---|---|
   | dal-01 | dal-01.mov | 610 | ghee | 24.1 | 1080 | level tbsp |

   `ingredient` uses the keys from `data/ingredients.json` (or `water`).
2. `python -m ml.video_eval run --sessions ml/cooking-sessions.csv --videos path/to/videos`
3. `python -m ml.video_eval score --sessions ml/cooking-sessions.csv`

The report gives, per session and overall: true vs predicted kcal, absolute % error, share of sessions within ±10% and ±20%, fat-source grams error (oil, ghee, butter), and which ingredients were missed or invented. Start with 30–50 sessions across dishes and kitchens. Keep a fixed set of sessions that never changes, so every new model or prompt is compared on the same ground.

## Current limits

- Real accuracy is **unmeasured** until weighed sessions are recorded and scored.
- Research benchmarks show general video models are weak at reading amounts from video, so the review screen and spoken amounts matter.
- One dish per video. Long videos (30+ minutes) are slow and costly. Trimming idle parts helps.
- The server reads the whole upload into memory (default cap 200 MB). Fine for local development; hosted use needs direct-to-storage uploads.
