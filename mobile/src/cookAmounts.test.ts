// Run: node --experimental-strip-types --test mobile/src/cookAmounts.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import { ateGrams, firstAmount, toCheck, when } from "./cookAmounts.ts";

test("all, half or a quarter of the pot, with no scale", () => {
  assert.equal(ateGrams(1100, 1), 1100);
  assert.equal(ateGrams(1100, 0.5), 550);
  assert.equal(ateGrams(705.5, 0.25), 176.4);
});

test("a cook with servings starts at one serving, otherwise at the whole pot", () => {
  assert.equal(firstAmount({ servings: 4, portion: 275, yield_g: 1100 }), "275");
  assert.equal(firstAmount({ servings: null, portion: 100, yield_g: 706.4 }), "706.4");
});

test("the time names its clip only when there are several", () => {
  assert.equal(when({ t: 75, clip: null }, 1), "1:15");
  assert.equal(when({ t: 59.8, clip: 1 }, 1), "1:00");
  assert.equal(when({ t: 12, clip: 2 }, 3), "Clip 2, 0:12");
  assert.equal(when({ t: null, clip: 2 }, 3), "Clip 2");
  assert.equal(when({ t: null, clip: null }, 1), "");
});

test("a line stops needing a look once it is answered, unless its ingredient is unknown", () => {
  const line = { needs_review: true };
  const rows = [
    { key: "0", ingredient: "oil", line },
    { key: "1", ingredient: "chicken", line, sure: true },
    { key: "2", ingredient: null, line, sure: true },
    { key: "3", ingredient: "salt", line: { needs_review: false } },
    { key: "4", ingredient: "egg" },
  ];
  assert.deepEqual(rows.filter(toCheck).map((r) => r.key), ["0", "2"]);
});
