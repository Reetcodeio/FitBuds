import assert from "node:assert/strict";
import { register } from "node:module";
import test from "node:test";
import type { VoiceStatus } from "./voiceAi.ts";

register("data:text/javascript," + encodeURIComponent(
  `export const resolve = (n, c, next) => next(n === "./voiceEntry" ? "./voiceEntry.ts" : n, c);`));
const { CANCELLED, EDITED, NOTHING, offersAi, voiceFlow } = await import("./voiceAi.ts");
const { CHANGED } = await import("./voiceEntry.ts");

/* A phone and a server whose answers the test gives when it wants to. */
function setup(words = "") {
  const calls: { what: string; id: string; done: (v: any) => void; fail: (e: Error) => void }[] = [];
  const later = (what: string, id: string) => new Promise<any>((done, fail) => calls.push({ what, id, done, fail }));
  const phone = { words, deleted: 0, ids: 0 };
  const flow = voiceFlow({
    newId: () => "id-" + ++phone.ids,
    words: () => phone.words,
    transcribe: (_uri, id) => later("hear", id),
    interpret: (id) => later("read", id),
    deleteClips: () => void phone.deleted++,
  });
  return { calls, phone, flow };
}
const ANSWER = { engine: "x", meal: "lunch", items: [] };

test("a clip becomes words, and is then deleted from the phone", async () => {
  const { calls, phone, flow } = setup();
  flow.recorded("file:///a.wav");
  const got = flow.hear();
  calls[0].done({ text: " 150 grams of rice, stop listening ", engine: "s" });
  assert.deepEqual(await got, { text: "150 grams of rice", engine: "s" });
  assert.deepEqual([flow.waiting(), phone.deleted], [false, 1]);
  await assert.rejects(flow.hear(), /Record an entry first/);
});

test("words typed while a clip is being written down are not overwritten", async () => {
  const { calls, phone, flow } = setup();
  flow.recorded("a");
  const got = flow.hear();
  phone.words = "80 g apple";
  calls[0].done({ text: "150 g rice", engine: "s" });
  await assert.rejects(got, { message: EDITED });
  // The clip is still there, and sending it again is the same request, not a second one.
  const again = flow.hear();
  assert.equal(calls[1].id, calls[0].id);
  calls[1].done({ text: "150 g rice", engine: "s" });
  assert.equal((await again).text, "150 g rice");
});

test("a lost connection keeps the clip and its ID; a new recording gets a new one", async () => {
  const { calls, flow, phone } = setup();
  flow.recorded("a");
  const got = flow.hear();
  calls[0].fail(Error("offline"));
  await assert.rejects(got, /offline/);
  assert.deepEqual([flow.waiting(), phone.deleted], [true, 0]);
  void flow.hear().catch(() => undefined);
  flow.recorded("b");
  void flow.hear().catch(() => undefined);
  assert.deepEqual(calls.map((c) => c.id), ["id-1", "id-1", "id-2"]);
});

test("a clip with no words says so and isn't sent again", async () => {
  const { calls, flow } = setup();
  flow.recorded("a");
  const got = flow.hear();
  calls[0].done({ text: " ", engine: "s" });
  await assert.rejects(got, { message: NOTHING });
  assert.equal(flow.waiting(), false);
});

test("an answer for words that have changed is refused, even if they changed back and forth late", async () => {
  const { calls, phone, flow } = setup("150 g rice");
  const got = flow.read("150 g rice");
  phone.words = "15 g rice";
  calls[0].done(ANSWER);
  await assert.rejects(got, { message: CHANGED });
});

test("a proposal carries the exact words it was read from", async () => {
  const { calls, flow } = setup("150 g rice ");
  const got = flow.read("150 g rice ");
  calls[0].done(ANSWER);
  assert.deepEqual((await got).review, { id: "id-1", text: "150 g rice " });
});

test("the same words are the same request, and other words are not", async () => {
  const { calls, flow } = setup();
  for (const text of ["a", "a", "b", "a", "a "]) void flow.read(text).catch(() => undefined);
  assert.deepEqual(calls.map((c) => c.id), ["id-1", "id-1", "id-2", "id-1", "id-3"]);
});

test("cancelling frees the screen at once, and the late answer goes nowhere", async () => {
  const { calls, phone, flow } = setup("a");
  const got = flow.read("a");
  flow.cancel();
  await assert.rejects(got, { message: CANCELLED });
  const next = flow.read("b");
  phone.words = "b";
  calls[0].done({ ...ANSWER, meal: "dinner" });
  calls[1].done(ANSWER);
  assert.equal((await next).meal, "lunch");
  flow.cancel(); // Nothing is running: nothing happens.
});

test("an old call that ends doesn't take away the new call's cancel", async () => {
  const { calls, flow } = setup("a");
  const first = flow.read("a");
  flow.cancel();
  await assert.rejects(first);
  const second = flow.read("b");
  calls[0].done(ANSWER);
  await new Promise((r) => setTimeout(r));
  flow.cancel();
  await assert.rejects(second, { message: CANCELLED });
});

test("AI is offered only where the server names the companies and the person isn't a minor", () => {
  const s = (over: Partial<VoiceStatus>): VoiceStatus => ({
    available: true, reason: null, message: null, left: null, clip_seconds: 60,
    notice: { version: "v", companies: [], phone: "", server: "" }, ...over,
  });
  assert.ok(offersAi(s({})) && offersAi(s({ reason: "consent" })) && offersAi(s({ reason: "limit" })));
  assert.ok(!offersAi(null) && !offersAi(s({ notice: null, reason: "off" })) && !offersAi(s({ reason: "age" })));
});
