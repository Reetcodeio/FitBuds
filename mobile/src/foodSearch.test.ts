// Run: node --experimental-strip-types --test mobile/src/foodSearch.test.ts
import { mock, test } from "node:test";
import assert from "node:assert/strict";
import { afterPause, matching, PAUSE_MS, searchIssue, splitPackaged } from "./foodSearch.ts";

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

test("typed results keep home foods above bundled catalog foods", () => {
  const foods = [
    { id: "ext-1", group: "Expanded catalog" },
    { id: "idli", group: "Dishes" },
    { id: "sr-rice", group: "USDA foods" },
  ];
  const sections = splitPackaged(foods);
  assert.deepEqual(sections.local.map((f) => f.id), ["idli", "sr-rice"]);
  assert.deepEqual(sections.packaged.map((f) => f.id), ["ext-1"]);
});

test("a failed search passes on its reason, and says which kind of failure it was", async () => {
  const reason = Error("down");
  const seen: unknown[] = [];
  afterPause(async () => { throw reason; }, assert.fail, (e) => seen.push(e), 0);
  await new Promise((r) => setTimeout(r, 10));
  assert.deepEqual(seen, [reason]);

  const texts = [searchIssue(0), searchIssue(0, true), searchIssue(429), searchIssue(401), searchIssue(500)];
  assert.equal(new Set(texts).size, 5);
  // Only a lost connection blames the connection, and none claims the food doesn't exist.
  assert.deepEqual(texts.map((t) => /connection/.test(t)), [true, false, false, false, false]);
  for (const t of texts) assert.doesNotMatch(t, /no match|not found|nothing/i);
});
