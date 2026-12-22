# Voice log

This page is about hearing with the phone and reading with plain rules. The optional path with AI is in docs/voice-ai.md.

Say or type an entry such as "add 150 grams of rice to lunch". The app shows the foods, grams and meal it read. Nothing is saved until the person has checked them and tapped **Add**.

## What does what today

| Step | Done by | Where |
|---|---|---|
| Hearing | The phone's own dictation (Apple Speech on iPhone) | `mobile/modules/fitbuds-device` |
| Reading the words | Plain rules. **No AI** | `api/voice_entry.py` |
| Matching a food | The catalog search the rest of the app uses | `choices()` in `api/meal_capture.py` |
| Calories | Food data, worked out when the entry is saved | `save()` in `api/main.py` |

`POST /v1/capture/voice` answers `{"engine": "rules", "meal": …, "items": […]}`. This route never sends the words to an outside company, whatever keys are set, and a test checks that. The screen says "Read by plain rules, not AI" under every result.

## The flow

```
Start listening                tap. iPhone builds with listen() only
  → words appear as heard      onHeard events
  → it stops                   Stop listening, a stop phrase, 30 s with nothing new, or 60 s in all
  → POST /v1/capture/voice     the words → foods, grams, meal. Saves nothing
  → the person checks          transcript can be edited and read again; food, grams and meal can be changed
  → Add to <meal>              POST /v1/capture/log. The only step that saves
```

A browser, Android and older iPhone builds have no `listen()`. They get the typed box, and where there is a microphone module the old 9-second **Dictate meal**.

**Foods are tied to the words they were read from.** Any change to the transcript, by typing or by listening again, removes the proposed foods and the meal read with them. **Find matches** has to run again before anything can be saved. An answer that arrives after an edit is dropped.

## What the rules read

- **Weights become grams:** g, kg, oz and lb, also said as words: "one fifty grams", "two hundred and fifty grams", "half a kilo", "one and a half kilos".
- **Anything else is passed on as said:** "2 cups", "a tablespoon", "2 eggs". The grams field then shows the food's usual portion, and a note says so. The person enters the real grams.
- **The meal:** "to lunch", "in dinner", "for my breakfast", "as snack". "Supper" is dinner. If no meal or two different meals were said, the person chooses.
- **Several foods:** split on "and", "plus", "also", commas and new lines. Ten at most.
- **Stop phrases** at the very end are dropped: "stop listening", "I'm done", "that's all".

## What the rules cannot do

- They do not know food names. "Mac and cheese" becomes two foods, and "seven up" becomes a count of seven.
- They do not fix a misheard word. "Fifteen" heard as "fifty" stays fifty.
- They read English only.

The optional path with AI is meant to do better at these. It has not been measured.

## Owner decisions still open

- The stop word. A bare "off" is not used, because of "turn off the heat".
- The quiet period: `QUIET_SECONDS` in `mobile/src/voiceEntry.ts` is 30. The owner asked for 30 to 60.
- Whether entries are read back aloud.

## Tests

```sh
python -m unittest tests.test_voice_entry        # the rules and the route
cd mobile && node --test src/voiceEntry.test.ts  # the screen's own rules
node scripts/browser-voice.cjs                   # typed walkthrough, against a fresh web export and a local API
```

Listening, the Stop button, the stop phrase and the quiet period run only on an iPhone and have not been tested on one. The Swift changes have not been compiled.
