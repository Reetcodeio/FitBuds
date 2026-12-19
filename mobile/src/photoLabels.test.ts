// Run: node --experimental-strip-types --test mobile/src/photoLabels.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import { isMixedDishLabel } from "./photoLabels.ts";

test("mixed plate labels are flagged", () => {
  assert.equal(isMixedDishLabel("biryani"), true);
  assert.equal(isMixedDishLabel("Vegetable Biryani"), true);
  assert.equal(isMixedDishLabel("chicken curry"), true);
});

test("ordinary single foods are not flagged", () => {
  assert.equal(isMixedDishLabel("rice"), false);
  assert.equal(isMixedDishLabel("ginger"), false);
  assert.equal(isMixedDishLabel("banana"), false);
  assert.equal(isMixedDishLabel("soybean"), false);
});
