// Run: node --experimental-strip-types --test mobile/src/ahead.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import { drop, loaded, put, withAhead } from "./ahead.ts";

const ON = "2026-12-22";
const entry = (id: string, kcal: number | null, date = ON) => ({ id, date, nutrients: { kcal, protein: 1.5 } });
const DAY = { entries: [entry("a", 100)], totals: { kcal: 100, protein: 1.5 }, water_ml: 250 };

test("a new entry and its calories show before the server answers", () => {
  const day = withAhead(DAY, ON, put([], entry("b", 52.25)));
  assert.deepEqual(day.entries.map((e) => e.id), ["a", "b"]);
  assert.deepEqual(day.totals, { kcal: 152.25, protein: 3 });
  assert.equal(day.water_ml, 250);
  assert.deepEqual(DAY.totals, { kcal: 100, protein: 1.5 }, "the loaded day is left alone");
});

test("a failed save takes the entry and its calories back off", () => {
  const list = drop(put([], entry("b", 52)), "b");
  assert.equal(withAhead(DAY, ON, list), DAY);
});

test("unknown energy stays unknown, as in the server's totals", () => {
  assert.equal(withAhead(DAY, ON, put([], entry("b", null))).totals.kcal, null);
});

test("an entry for another day doesn't show on this one", () => {
  assert.equal(withAhead(DAY, ON, put([], entry("b", 52, "2026-12-21"))), DAY);
});

test("an entry the loaded day already has is replaced, not counted twice", () => {
  const day = withAhead(DAY, ON, put([], entry("a", 180)));
  assert.equal(day.entries.length, 1);
  assert.equal(day.totals.kcal, 180);
});

test("a load that began before the save finished can't hide the entry; the next one takes over", () => {
  // Load 4 was under way when the save was confirmed. Its answer may not include the entry.
  const list = put(put([], entry("b", 52)), entry("b", 52), 4);
  assert.equal(list.length, 1);
  assert.equal(loaded(list, 4).length, 1);
  assert.deepEqual(loaded(list, 5), []);
});

test("a save still on its way outlasts every load", () => {
  assert.equal(loaded(put([], entry("b", 52)), 99).length, 1);
});
