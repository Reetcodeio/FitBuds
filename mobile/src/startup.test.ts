// Run: node --experimental-strip-types --test mobile/src/startup.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import { loadToday, restLoader, type Rest } from "./startup.ts";

/* A stand-in API: it records each request and answers only when the test says so. */
function fakeApi() {
  const calls: { path: string; answer: (value: unknown) => void; fail: (e: Error) => void }[] = [];
  const get = <T>(path: string) =>
    new Promise<T>((answer, fail) => {
      calls.push({ path, answer: answer as (value: unknown) => void, fail });
    });
  return { get, calls, paths: () => calls.map((c) => c.path) };
}

function loader() {
  const api = fakeApi();
  const applied: Rest[] = [];
  return { api, applied, rest: restLoader(api.get, (r) => applied.push(r)) };
}

const MEAL = { id: "m1", name: "Dal and rice" };
const DAL = { id: "dal", name: "Dal" } as never;

test("Today asks only for the profile, the day's diary and the weight log", async () => {
  const api = fakeApi();
  const today = loadToday(api.get, "2026-12-20");
  assert.deepEqual(api.paths(), ["/profile", "/diary?date=2026-12-20", "/weights"]);
  api.calls[0].answer({ onboarded: true });
  api.calls[1].answer({ entries: [] });
  api.calls[2].answer([{ date: "2026-12-20", weight_kg: 80 }]);
  assert.deepEqual(await today, [
    { onboarded: true },
    { entries: [] },
    [{ date: "2026-12-20", weight_kg: 80 }],
  ]);
  assert.equal(api.calls.length, 3, "saved meals and the food list don't hold Today up");
});

test("a load already running is joined, not asked for again", async () => {
  const { api, applied, rest } = loader();
  const launch = rest.ensure();
  assert.equal(rest.ensure(), launch, "a screen opened during launch waits for the same load");
  assert.deepEqual(api.paths(), ["/saved-meals", "/foods/search"]);
  api.calls[0].answer([MEAL]);
  api.calls[1].answer([DAL]);
  await launch;
  assert.deepEqual(applied, [{ saved: [MEAL], foods: [DAL] }]);
});

test("after a change, an older answer arriving late doesn't replace the newer one", async () => {
  const { api, applied, rest } = loader();
  const before = rest.ensure();
  const after = rest.reload();
  assert.equal(api.calls.length, 4);
  api.calls[2].answer([MEAL, { id: "m2", name: "Just saved" }]);
  api.calls[3].answer([DAL]);
  await after;
  api.calls[0].answer([MEAL]);
  api.calls[1].answer([DAL]);
  await before;
  assert.deepEqual(applied, [{ saved: [MEAL, { id: "m2", name: "Just saved" }], foods: [DAL] }]);
});

test("signing out keeps a running load from filling the next account", async () => {
  const { api, applied, rest } = loader();
  const previous = rest.ensure();
  rest.cancel();
  api.calls[0].answer([MEAL]);
  api.calls[1].answer([DAL]);
  await previous;
  assert.deepEqual(applied, []);
  rest.ensure();
  assert.equal(api.calls.length, 4, "the next account's launch asks again");
});

test("one failed list still applies the other, and asking again retries", async () => {
  const { api, applied, rest } = loader();
  const launch = rest.ensure();
  api.calls[0].fail(new Error("You’re offline"));
  api.calls[1].answer([DAL]);
  await assert.rejects(launch, /offline/);
  assert.deepEqual(applied, [{ foods: [DAL] }]);
  const retry = rest.ensure();
  assert.deepEqual(api.paths().slice(2), ["/saved-meals", "/foods/search"]);
  api.calls[2].answer([MEAL]);
  api.calls[3].answer([DAL]);
  await retry;
  assert.deepEqual(applied.at(-1), { saved: [MEAL], foods: [DAL] });
});
