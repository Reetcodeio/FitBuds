import assert from "node:assert/strict";
import test from "node:test";
import { amountNote, CHANGED, credit, firstChoice, heard, matchesWords, mealFrom, QUIET_SECONDS, toSave } from "./voiceEntry.ts";

const MEALS = ["breakfast", "lunch", "dinner", "snacks"];

test("a stop phrase at the end stops the listening and is not part of the entry", () => {
  for (const said of ["stop listening", "Stop listening.", "I'm done", "I’m done", "i am done", "that's all", "that is all!"]) {
    assert.deepEqual(heard("150 g rice to lunch, " + said), { text: "150 g rice to lunch", stop: true }, said);
  }
  assert.deepEqual(heard("stop listening"), { text: "", stop: true });
});

test("cooking talk does not stop it", () => {
  for (const said of [
    "turn off the heat",
    "150 g rice off",
    "stop listening to me and add 150 g rice",
    "I'm done with the rice now 150 g",
    "that's all purpose flour 100 g",
  ]) {
    assert.deepEqual(heard(said), { text: said, stop: false }, said);
  }
});

test("what was heard is tidied, and nothing heard is empty", () => {
  assert.deepEqual(heard("  150 g\n rice  "), { text: "150 g rice", stop: false });
  assert.deepEqual(heard(""), { text: "", stop: false });
  assert.deepEqual(heard(undefined as unknown as string), { text: "", stop: false });
});

test("the quiet period is within what the owner asked for", () => {
  assert.ok(QUIET_SECONDS >= 30 && QUIET_SECONDS <= 60);
});

test("proposals hold only for the exact words they were read from", () => {
  const from = "150 g rice to lunch";
  assert.ok(matchesWords(from, from));
  for (const shown of ["15 g rice to lunch", "150 g rice to dinner", from + " ", "", "150 g rice"])
    assert.ok(!matchesWords(from, shown), shown);
  assert.ok(!matchesWords("", "rice"));
  assert.match(CHANGED, /Find matches again/);
});

test("foods from a photo do not depend on the words", () => {
  assert.ok(matchesWords(null, "anything"));
  assert.ok(matchesWords(undefined, ""));
});

test("a meal that was said is chosen, and anything else leaves the choice alone", () => {
  assert.equal(mealFrom("dinner", MEALS, "lunch"), "dinner");
  for (const found of [null, undefined, "", "brunch"]) assert.equal(mealFrom(found, MEALS, "lunch"), "lunch");
});

test("rules are never called AI", () => {
  for (const text of [credit("phone", "rules"), credit("typed", "rules"), credit("phone"), credit("typed")]) {
    assert.match(text, /plain rules, not AI/);
    assert.match(text, /Check each food/);
  }
  assert.match(credit("phone", "rules"), /^Heard by your phone’s dictation\./);
  assert.doesNotMatch(credit("typed", "rules"), /Heard by/);
});

test("a named reader is named, and still checked", () => {
  const text = credit("phone", "some-model");
  assert.match(text, /Read by some-model\./);
  assert.doesNotMatch(text, /not AI/);
  assert.match(text, /Check each food/);
});

test("an AI is called one, and said to be fallible", () => {
  const text = credit("ai", "Claude Haiku 5.5", true, "ElevenLabs Scribe v3");
  assert.match(text, /^Written down by ElevenLabs Scribe v3\. Read by Claude Haiku 5\.5, an AI that can be wrong\. Check each food/);
});

test("a food is chosen beforehand only when the AI had no doubt and the choice is on screen", () => {
  const options = [{ id: "rice", name: "Rice", source: "s", default_g: 100 }];
  const item = { label: "rice", options, grams: 150, suggested: "rice", sure: true };
  assert.equal(firstChoice(item), "rice");
  for (const over of [{ sure: false }, { sure: undefined }, { grams: null }, { suggested: null }, { suggested: "other" }])
    assert.equal(firstChoice({ ...item, ...over }), "", JSON.stringify(over));
});

test("a usual portion never passes for what was said", () => {
  assert.equal(amountNote({ grams: 150 }), null);
  assert.match(amountNote({ grams: null, said: "2 cups" })!, /^You said 2 cups, which isn’t a weight\. The grams shown are this food’s usual portion/);
  assert.match(amountNote({})!, /^No weight was found\. The grams shown are this food’s usual portion/);
});

const row = (selected: string, weight: string, key = "k-" + selected) => ({ key, selected, weight });

test("only chosen foods with sensible grams can be saved", () => {
  assert.deepEqual(toSave([row("banana", "150"), row("", "80")], "2026-12-22", "lunch", "search"), {
    entries: [{ id: "k-banana", date: "2026-12-22", meal: "lunch", food_id: "banana", grams: 150, source: "search" }],
  });
  assert.equal(toSave([], "2026-12-22", "lunch", "search").error, "Choose a match for at least one food.");
  assert.equal(toSave([row("", "150")], "2026-12-22", "lunch", "search").error, "Choose a match for at least one food.");
  for (const grams of ["", "0", "-5", "5001", "lots"]) {
    assert.match(toSave([row("banana", "150"), row("apple", grams)], "2026-12-22", "lunch", "search").error!, /between 1 and 5000/, grams);
  }
});
