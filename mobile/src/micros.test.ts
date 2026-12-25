// Run: node --experimental-strip-types --test mobile/src/micros.test.ts
import assert from "node:assert/strict";
import { test } from "node:test";
import { listedTotal, microAmount, microSources, microText, type MicroItem } from "./micros.ts";

const iron: MicroItem = {
  id: "iron", name: "Iron", unit: "mg", amount: 3.417, complete: true, daily: 19, percent: 18,
  from: [{ name: "Roti", amount: 2.41 }, { name: "Dal tadka", amount: 1.007 }],
};

test("amounts keep small daily needs readable", () => {
  assert.equal(microAmount(2.2), "2.2");
  assert.equal(microAmount(1.8), "1.8");
  assert.equal(microAmount(0.913), "0.91");
  assert.equal(microAmount(51.735), "51.7");
  assert.equal(microAmount(2346.978), "2,347");
  assert.equal(microAmount(0.004), "under 0.01");
  assert.equal(microAmount(0), "0");
});
test("a minimum says so, and nothing listed is not zero", () => {
  assert.equal(microText(iron), "3.4 of 19 mg");
  assert.equal(microText({ ...iron, complete: false }), "at least 3.4 of 19 mg");
  assert.equal(microText({ ...iron, amount: 0, complete: false }), "Not listed");
  assert.equal(microText({ ...iron, amount: 0 }), "0 of 19 mg");
  assert.equal(microText({ ...iron, daily: null, percent: null }), "3.4 mg");
});
test("sources name the foods and any gap", () => {
  assert.equal(microSources(iron), "Mostly from Roti (2.4 mg), Dal tadka (1 mg).");
  assert.match(microSources({ ...iron, from: [], complete: false }), /^Some foods don’t list it/);
});
test("a quick add never counts as zero fibre", () => {
  const e = (fiber: number | null, source = "search") => ({ source, nutrients: { fiber } });
  assert.equal(listedTotal([e(4), e(null), e(0, "quick"), e(2.5)], "fiber"), 6.5);
  assert.equal(listedTotal([e(0, "quick")], "fiber"), null);
});
