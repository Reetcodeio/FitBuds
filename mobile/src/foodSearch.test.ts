// Run: node --experimental-strip-types --test mobile/src/foodSearch.test.ts
import { mock, test } from "node:test";
import assert from "node:assert/strict";
import { afterPause, matching, PAUSE_MS } from "./foodSearch.ts";

test("typing a word at a normal pace asks the server once, for the whole word", async () => {
  mock.timers.enable({ apis: ["setTimeout"] });
  try {
    const asked: string[] = [];
    const found: string[] = [];
    let cancel = () => {};
    for (let i = 1; i <= "chicken".length; i++) {
      const q = "chicken".slice(0, i);
      cancel();
      cancel = afterPause(async () => { asked.push(q); return q; }, (v) => found.push(v), assert.fail);
      mock.timers.tick(260);
    }
    assert.deepEqual(asked, []);
    mock.timers.tick(PAUSE_MS);
    await Promise.resolve().then(() => undefined);
    assert.deepEqual(asked, ["chicken"]);
    assert.deepEqual(found, ["chicken"]);
  } finally {
    mock.timers.reset();
  }
});

test("an answer or a failure for a search since replaced is ignored", async () => {
  for (const ask of [async () => "old", async () => { throw Error("offline"); }]) {
    const seen: unknown[] = [];
    const cancel = afterPause(async () => { cancel(); return ask(); }, (v) => seen.push(v), () => seen.push("failed"), 0);
    await new Promise((r) => setTimeout(r, 10));
    assert.deepEqual(seen, []);
  }
});

test("foods on this phone match by name, Hindi name or alias, within the group", () => {
  const foods = [
    { name: "Roti", hindi: "रोटी", aliases: ["chapati"], group: "Breads" },
    { name: "Cheese pizza", hindi: "", group: "Meals" },
  ];
  const names = (q: string, group = "") => matching(foods, q, group).map((f) => f.name);
  assert.deepEqual(names("  CHE "), ["Cheese pizza"]);
  assert.deepEqual(names("chapati"), ["Roti"]);
  assert.deepEqual(names("रोटी"), ["Roti"]);
  assert.deepEqual(names("", "Breads"), ["Roti"]);
  assert.deepEqual(names("roti", "Meals"), []);
});
