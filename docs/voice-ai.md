# Voice log with AI

Optional. ElevenLabs Scribe v3 writes down a recorded clip, and Claude Haiku 5.5 points at the foods, amounts and meal in the words. A person checks the result, and only their tap on **Add** saves it. Plain rules (docs/voice-log.md) stay as a separate choice.

**Off by default, and never called with a real key so far.** Everything here was tested with stand-ins.

## Data flow

| Step | Who sees what | Diary |
|---|---|---|
| `recordClip()` on the phone | 16 kHz WAV in the app's temporary folder | – |
| `POST /v1/voice/transcribe?id=` | The clip goes phone → FitBuds server → **ElevenLabs**. Words come back | No access |
| The person reads and corrects the words | Phone only | – |
| `POST /v1/voice/interpret` | The words and at most 40 catalog food names go to **Anthropic** | No access |
| The person checks foods, grams and meal | Phone only | – |
| `POST /v1/capture/log` with `review` | FitBuds server | **The only save** |

Calories are worked out in `main.save()` from food data. The AI is never asked for grams or calories, and an answer containing them is refused.

## What the AI may say

Haiku quotes; the server decides (`check()` in `api/voice_ai.py`).

- **Food:** its words must be in the entry, or the food is dropped and the person is told.
- **Amount:** it quotes the person's words. The server checks the quote, refuses part of a longer number ("fifty grams" in "two hundred and fifty grams"), refuses to use one amount for two foods, and works out the grams itself. Cups, counts and ranges stay as said, for the person to turn into grams.
- **Match:** a number in the list it was given. Any other number is no suggestion.
- **Meal:** only one the diary has, and only if the person said its name.
- **Doubt:** anything left out makes the item "Not certain". Only an item with no doubt is chosen beforehand, and it can still be changed.

A refusal, a cut-off answer, extra fields or the wrong types are errors, not results. The server never repeats a call, and the app never switches to plain rules by itself.

## A save matches what was reviewed

The app drops proposals when the words change, when a new recording starts, and when an answer arrives late. The server checks again: the save carries the proposal's ID and the exact words, and only foods that were offered are accepted. Repeating a save after a lost connection adds nothing.

## Limits and money

| Setting | Default | Meaning |
|---|---|---|
| `VOICE_AI` | empty | Only `on` switches it on, and only with both keys |
| `ELEVENLABS_API_KEY`, `ANTHROPIC_API_KEY` | empty | Server only |
| `VOICE_DAILY_CLIPS` | 60 | Each account |
| `VOICE_DAILY_MINUTES` | 15 | Each account |
| `VOICE_DAILY_READS` | 90 | Each account |
| `VOICE_DAILY_BUDGET_USD` | 1 | The whole app. 0, or a value that makes no sense, allows nothing |

A clip is at most 60 seconds, measured by the server from the samples. Days run midnight to midnight in India.

- The most a call can cost is held **before** it is made. A reading is settled at its billed tokens. A clip keeps its hold, because the answer doesn't say what it cost: at least 20 seconds' worth, since no minimum charge is published.
- With 8-second clips the day's counter therefore runs ahead of the real bill. $1 is about 800 clips with their readings.
- The same ID gets the first answer again and pays nothing. A failed call can be sent again by the person, and counts again.
- A call is given back only when the company surely did no work: no connection, or turned away.
- This money limit is separate from cooking video's. Set each company's own spending cap as a second stop. **The prices are written in the code. If a company raises them, change `USD_HOUR`, `USD_IN` or `USD_OUT` first.**

## Where things are kept

| What | Where | Until |
|---|---|---|
| The clip | Phone, temporary folder | Its words arrive, it is discarded, a new recording starts, or Voice log closes. A crash leftover goes at the next start |
| The clip | FitBuds server, memory or an unnamed temporary file | The request ends |
| Words and proposals | `voice_requests` | The entry is added, consent is withdrawn, or a day passes. Cleared hourly while the server is awake |
| Counts | `voice_days` | The account is deleted |
| Sound and words | ElevenLabs | **Unresolved.** It keeps data by default. Its zero-retention mode is for enterprise customers. The server asks once for each transcript to be deleted. Whether that removes the sound isn't documented |
| Words | Anthropic | Its privacy center says deleted within 30 days, with exceptions: using a feature that stores data, a separate agreement, enforcing its usage policy, and the law |

Logs hold the company and the kind of failure. Never words, sound, IDs or keys.

## Who may use it

Adults who agreed on a screen naming both companies. ElevenLabs' terms bar anyone under 18. Age is what the person entered. A new `NOTICE["version"]` asks everyone again. The wording needs a legal review for India before launch.

## Confirmed and unresolved

Confirmed in the companies' own documentation on 22 December 2026: `scribe_v3` and its request fields, $0.20 an hour; `claude-haiku-5-5`, $0.10 and $0.50 per million tokens, fixed answer format, thinking switched off.

Unresolved until a small test with real keys:
- ElevenLabs: how long it keeps sound; whether a short clip has a minimum charge; whether the answer includes `transcription_id` on every plan.
- Accuracy of either model on FitBuds entries, in a kitchen or anywhere.
- How long an entry takes from Stop to proposal.

## Deploying

Apply `supabase/migrations/0005_voice_ai.sql` after 0004 and **before** the server that uses it: the account export reads its tables. It can be applied with `VOICE_AI` empty.

## Trying it on an iPhone without paying

`python -m scripts.voice_stand_in WEB_EXPORT_DIR 8000 0.0.0.0` answers for both companies with fixed, labelled results, whatever is said. Build the app with `EXPO_PUBLIC_API_URL=http://YOUR_COMPUTER_LAN_IP:8000`. The local API has no sign-in, so use a private, trusted network and stop it afterwards.

## Tests

```sh
python -m unittest tests.test_voice_ai
cd mobile && node --test src/voiceAi.test.ts
python -m scripts.voice_stand_in WEB_EXPORT_DIR 8000 & node scripts/browser-voice-ai.cjs
TEST_DATABASE_URL=… python -m scripts.test_postgres_voice    # a disposable local PostgreSQL
```
