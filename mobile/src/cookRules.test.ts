import assert from "node:assert/strict";
import test from "node:test";
import { allowance, fresh, KEEP_MS, leftover, outcome, room, spell, tooLong, words, type VideoStatus } from "./cookRules.ts";

const NOW = 1_800_000_000_000;
const status = (over: Partial<VideoStatus> = {}): VideoStatus => ({
  available: true, reason: null, message: null, notice: null, demo: false,
  left: { analyses: 3, seconds: 600 }, limits: { analyses: 3, seconds: 600 }, ...over,
});
const clip = (seconds: number | null, at?: number) => ({ uri: "file:///c/ImagePicker/a.mov", seconds, at });

test("a clip is kept for a day, and one with no date is not kept", () => {
  const kept = fresh([clip(5, NOW - KEEP_MS + 1), clip(6, NOW - KEEP_MS - 1), clip(7)], NOW);
  assert.deepEqual(kept.map((c) => c.seconds), [5]);
});
test("a clip dated in the future, after the clock was changed, is not kept for ever", () => {
  assert.equal(fresh([clip(5, NOW + 2 * KEEP_MS)], NOW).length, 0);
});

test("old videos nobody lists are deleted; listed ones, new ones and photos are not", () => {
  const old = NOW - KEEP_MS - 1;
  const files = [
    { name: "gone.mov", changed: old },
    { name: "listed.MOV", changed: old },
    { name: "new.mp4", changed: NOW - 1000 },
    { name: "photo.jpg", changed: old },
    { name: "undated.mp4", changed: null },
  ];
  const listed = ["file:///old/container/ImagePicker/listed.MOV"];
  assert.deepEqual(leftover(files, listed, NOW), ["gone.mov", "undated.mp4"]);
  assert.deepEqual(leftover(files, listed, null), ["gone.mov", "new.mp4", "undated.mp4"]);
});

test("every label of the made-up list says it is a demo or that no AI looks, and no real one does", () => {
  const read = (w: ReturnType<typeof words>) => Object.values(w).map((v) => (typeof v === "string" ? v : v("lunch")));
  for (const text of read(words(true))) assert.match(text, /demo|no AI/i);
  for (const text of read(words(false))) assert.doesNotMatch(text, /demo|no AI/i);
});

test("lengths read naturally", () => {
  assert.deepEqual([600, 100, 45, 0].map(spell), ["10 min", "1 min 40 s", "45 s", "0 s"]);
  assert.equal(allowance(status()), "3 cooking videos and 10 min left today.");
  assert.equal(allowance(status({ left: { analyses: 1, seconds: 100 } })), "1 cooking video and 1 min 40 s left today.");
});

test("filming stops at what one cook may have", () => {
  assert.equal(room([], status(), 600), 600);
  assert.equal(room([clip(400), clip(null)], status(), 600), 200);
  assert.equal(room([clip(700)], status(), 600), 0);
  assert.equal(room([], status({ limits: { analyses: 3, seconds: 1200 } }), 600), 600);
  assert.equal(room([clip(100)], null, 600), 500);
});

test("clips longer than what is left today are caught before the upload", () => {
  assert.equal(tooLong([clip(300), clip(300)], status()), null);
  assert.equal(
    tooLong([clip(300)], status({ left: { analyses: 2, seconds: 100 } })),
    "These clips are 5 min and you have 1 min 40 s left today. Remove one, or wait until midnight.",
  );
});

const answers = (...list: (object | Error)[]) => {
  let n = 0;
  const waits: number[] = [];
  return {
    ask: async () => {
      const next = list[Math.min(n++, list.length - 1)];
      if (next instanceof Error) throw next;
      return next as { state: string; result: string | null };
    },
    wait: async (ms: number) => void waits.push(ms),
    waits,
    asked: () => n,
  };
};
const gone = Object.assign(Error("gone"), { status: 404 });
const offline = Object.assign(Error("offline"), { status: 0 });

test("a finished answer is picked up without sending the video again", async () => {
  const a = answers({ state: "running", result: null }, offline, { state: "done", result: "list" });
  assert.equal(await outcome(a.ask, a.wait, 3), "list");
  assert.equal(a.waits.length, 2);
});
test("a request the server never got, or that failed, may be sent again", async () => {
  for (const end of [gone, { state: "failed", result: null }]) {
    const a = answers(end);
    assert.equal(await outcome(a.ask, a.wait, 3), null);
    assert.equal(a.asked(), 1);
  }
});
test("being offline is an error, not a reason to send again", async () => {
  const a = answers(offline);
  await assert.rejects(outcome(a.ask, a.wait, 0), /offline/);
  assert.equal(a.asked(), 1);
  const b = answers(offline);
  await assert.rejects(outcome(b.ask, b.wait, 3), /offline/);
  assert.equal(b.asked(), 4);
});
test("it stops waiting in the end", async () => {
  const a = answers({ state: "running", result: null });
  await assert.rejects(outcome(a.ask, a.wait, 3), /Still working/);
  assert.ok(a.waits.reduce((x, y) => x + y, 0) >= 10 * 60 * 1000);
});
