# Cook mode: calories from a cooking video

You record yourself cooking. The AI watches the video and lists each ingredient you add, when you add it and how much. The app turns that list into calories, protein, carbs and fat for the whole pot and for each serving.

## How it works

```
Up to 6 clips (camera or gallery)   stop while it simmers, record the next step as another clip
  → GET /v1/cook/status             may this person send a video now, and what is left today
  → PUT /v1/cook/consent            once, after reading who receives the video
  → POST /v1/cook/analyze?id=…      repeat the "video" field once per clip, in order
  → ingredient timeline             clip, t, ingredient, amount + unit, grams, evidence (scale / label / spoken / visual), confidence
  → grams                           USDA household measures for tsp, tbsp, cup, katori and ml; scale, pack and stated
                                    grams as given; the AI's estimate for pieces and pinches
  → at most two questions           only for an amount that could change the total by 40 kcal or more, never for one
                                    that was said, shown on a pack or read off a scale
  → nutrition                       USDA FoodData Central values per 100 g × grams. The AI never outputs calories.
  → review screen                   lines marked "Check" need a look: low confidence, a visual guess for oil or ghee,
                                    an unmatched name, or a cooked-food entry
  → POST /v1/cooks                  saved with the cooked pot weight and servings
  → POST /v1/diary (food cook-…)    log all, half or a quarter of the pot, or type grams
```

**What the AI decides:** which ingredient, how much and when. **What the app decides:** every nutrition number, from USDA data, so each number can be traced to an ingredient line.

## The video AI is off

No company has been chosen yet, so **the server never sends a video to one, whatever its settings say**. `video_ai.available()` in `api/video_ai.py` is the only switch. Setting `GEMINI_API_KEY` or `VIDEO_AI_PROVIDER=gemini` does not turn it on: the photo add-on uses the same Google key, and having it is not a decision about video.

| Where | What happens |
|---|---|
| A local test server | A **demo** stands in for the AI: the same made-up dal every time (`data/cook-sample.json`), whatever is filmed. |
| Any server with a database URL, in every `APP_ENV` | `/v1/cook/analyze` answers 503 and the app hides recording. Listing ingredients by hand, saving and logging a cook all work. Real accounts never see the demo. |

`GET /v1/profile` returns `cook_video` and `cook_demo`, which tell the app which of the two it is talking to.

**The demo must never pass for recognition.** The server marks it (`"demo": true`) and puts "demo" in the dish name, every ingredient and every question, so the label is there whatever shows it. The app adds a black DEMO box to every screen of the flow and changes the buttons. A saved demo is always named "DEMO · …", also after renaming, and the diary shows "Demo, not your cooking". The scoring script refuses it, so it can't produce an accuracy figure.

**Adding a provider.** The top of `api/video_ai.py` lists what the class needs. `prompt` and `schema` (plain JSON Schema) come from `api/cooking.py`; the class only carries them to its service. `api/video_ai_gemini.py` is one, moved from `api/cooking.py`. It takes one clip per cook and has no `ceiling()`, so it can't run.

### Why paid analysis stays off

The limit below counts what a provider **says an analysis can cost at most**. It has been tested with a made-up provider only, so it can't yet promise that a real bill stays under $1 a day:

- No provider is chosen, so there is no proven most-it-can-cost to hold back. Prices also change: Gemini's double on 1 January 2027.
- Neither company offers a daily stop to catch a mistake. Google's project cap is monthly, marked experimental, and stops about 10 minutes late (https://ai.google.dev/gemini-api/docs/billing). Hugging Face stops paid services when a prepaid balance reaches $0, if automatic recharge is off (https://huggingface.co/docs/hub/billing).
- The photo add-on uses the same Google key. Its spending is outside this limit.

Before changing `video_ai.available()`: score real, weighed clips; write `ceiling()` and compare it with real bills; give video a key and project of its own; set the company's own cap or a small prepaid balance as a second stop; check `delete()` against the real service.

## Limits, consent and clean-up

All of it is in `api/cook_guard.py` and in the database, so a restart resets nothing.

| Rule | Beta default | Setting |
|---|---|---|
| Analyses per account per day | 3 | `COOK_DAILY_ANALYSES` |
| Minutes of video per account per day | 10 | `COOK_DAILY_MINUTES` |
| Money for the whole app per day | $1 | `COOK_DAILY_BUDGET_USD`; 0 switches video off |
| Age | 18 and over. No age given means no video | none |

- A day runs from midnight to midnight in India.
- A setting that makes no sense counts as 0, so a typing mistake stops video instead of removing the limit. A bill that makes no sense, such as a negative one, counts as unknown.
- **Length** comes from the file's own index, not from the phone (`api/video_length.py`). Files that can't be measured are refused. That includes WebM and MP4 files recorded in fragments.
- **Money** is held before the provider is asked, at the most the analysis can cost, and settled when the bill is known. If nobody knows what was charged, the whole hold stays. Requests that arrive together can't overspend: each hold is one database statement that only succeeds under the limit.
- **An analysis counts** unless the provider surely did no work: it could not be reached, or it answered "too busy".
- **Consent** names the company and its rules. A new company or a new version of the text asks everyone again. It is separate from sharing photos. Withdrawing blocks uploads and deletes waiting lists; it does not give the day's analyses back.
- **Retries.** The phone sends one ID per set of clips. The same ID returns the first answer, or 409 while it is being worked out. `GET /v1/cook/analyses/{id}` tells a phone that lost the connection how it ended. The list is kept until the cook is saved, or for a day; after that it is deleted the next time the account opens Cook.
- **Copies at the provider** are written to `cook_uploads` before they can exist and removed only once the company confirms. What can't be deleted at once is tried again at server start and every ten minutes while the server is awake. The table holds no account.
- **Copies on the server** are temporary files without a name. They end with the request, also if the server crashes.
- **Copies on the phone** are deleted when the cook is saved, the clip is removed, the person signs out, deletes the account or withdraws consent, and otherwise after a day, the next time the app or Cook opens.

**Deploying:** apply `supabase/migrations/0004_cook_video.sql` first. Without it, saving a cook, the account export and the Cook status fail. Nothing else uses the new tables. Old app versions can still save and log cooks, but not send a video.

**Trying one on your own clips.** The scoring script loads a provider by name on your computer, with your key. It does not touch the server. See "Measure accuracy" below.

## Recording tips for users (also shown in the app)

- Keep the pan and your hands in the frame.
- Say the amounts out loud: "two tablespoons of ghee". Spoken amounts are much more reliable than visual guesses.
- Keep a kitchen scale's screen visible if you have one. Its reading wins.
- Weigh the finished pot. Without it, per-100 g values use the raw weight, which ignores water boiled off or added.
- Set your own oil spoon, teaspoon and cup in Kitchen sizes (`PUT /v1/portions/spoons`: `tsp_ml`, `tbsp_ml`, `cup_ml`). They replace the standard 4.93 / 14.79 / 236.59 ml. A spoken katori uses your katori size.
- Show the pack: “500 grams, using half” counts as 250 g.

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

   A cook filmed in several clips: `dal-01a.mov;dal-01b.mov`, in order.

   `ingredient` uses the keys from `data/ingredients.json` (or `water`).
2. `python -m ml.video_eval run --provider NAME --sessions ml/cooking-sessions.csv --videos path/to/videos`
3. `python -m ml.video_eval score --sessions ml/cooking-sessions.csv`

The report gives, per session and overall: true vs predicted kcal, absolute % error, share of sessions within ±10% and ±20%, fat-source grams error (oil, ghee, butter), and which ingredients were missed or invented. Start with 30–50 sessions across dishes and kitchens. Keep a fixed set of sessions that never changes, so every new model or prompt is compared on the same ground.

## Current limits

- Real accuracy is **unmeasured** until weighed sessions are recorded and scored.
- Research benchmarks show general video models are weak at reading amounts from video, so the review screen and spoken amounts matter.
- One dish per cook, and at most ten minutes of video.
- All clips of a cook together may be 200 MB. They are streamed through disk, not held in memory.
