// Run: node --experimental-strip-types --test mobile/src/resend.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import { resendIfDropped } from "./resend.ts";

const failure = (status: number, timedOut = false) => Object.assign(new Error("HTTP " + status), { status, timedOut });
function sender(...outcomes: (Error | string)[]) {
  let sent = 0;
  const send = async () => {
    const next = outcomes[sent++];
    if (next instanceof Error) throw next;
    return next;
  };
  return { send, count: () => sent };
}

test("a dropped connection is tried once more", async () => {
  const s = sender(failure(0), "ok");
  assert.equal(await resendIfDropped(s.send, 0), "ok");
  assert.equal(s.count(), 2);
});

test("still offline: the second failure is reported, with no third try", async () => {
  const s = sender(failure(0), failure(0), "ok");
  await assert.rejects(resendIfDropped(s.send, 0), { status: 0 });
  assert.equal(s.count(), 2);
});

test("an answer from the server is final, and so is running out of time", async () => {
  for (const e of [failure(401), failure(409), failure(500), failure(0, true)]) {
    const s = sender(e, "ok");
    await assert.rejects(resendIfDropped(s.send, 0), e);
    assert.equal(s.count(), 1);
  }
});
