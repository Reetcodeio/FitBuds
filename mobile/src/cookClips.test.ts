/* The clip store against a real folder. React Native, Expo and the signed-in account are stand-ins;
   what an iPhone itself does still has to be checked on one. */
import assert from "node:assert/strict";
import fs from "node:fs";
import { register } from "node:module";
import os from "node:os";
import path from "node:path";
import test, { afterEach, beforeEach } from "node:test";
import type { Clip } from "./cookClips.ts";

const phone = globalThis as unknown as { cache: string; user: { user_id: string } | null; os: string };
const standIns = `
import fs from "node:fs"; import path from "node:path"; import crypto from "node:crypto";
class Item {
  constructor(...parts) {
    this.path = path.normalize(parts.map((x) => (x?.uri ?? x).replace(/^file:\\/\\//, "")).join("/"));
    this.uri = "file://" + this.path; this.name = path.basename(this.path);
  }
  get exists() { return fs.existsSync(this.path); }
  get parentDirectory() { return new Directory(path.dirname(this.path)); }
}
export class File extends Item {
  create() { fs.writeFileSync(this.path, "", { flag: "wx" }); }
  write(text) { fs.writeFileSync(this.path, text); }
  async text() { return fs.readFileSync(this.path, "utf8"); }
  delete() { fs.unlinkSync(this.path); }
  get modificationTime() { return Math.round(fs.statSync(this.path).mtimeMs); }
}
export class Directory extends Item {
  list() {
    return fs.readdirSync(this.path).map((n) =>
      new (fs.statSync(path.join(this.path, n)).isDirectory() ? Directory : File)(this.path, n));
  }
}
export const Paths = { get cache() { return new Directory(globalThis.cache); } };
export const Platform = { get OS() { return globalThis.os; } };
export const randomUUID = () => crypto.randomUUID();
export const current = () => globalThis.user;`;
register(
  "data:text/javascript," +
    encodeURIComponent(`const url = ${JSON.stringify("data:text/javascript," + encodeURIComponent(standIns))};
export async function resolve(name, context, next) {
  if (["react-native", "expo-file-system", "expo-crypto", "./client"].includes(name)) return { url, shortCircuit: true };
  return next(name === "./cookRules" ? "./cookRules.ts" : name, context);
}`),
);

const DAY = 24 * 60 * 60 * 1000;
let root = "", opened = 0;
/* Opening the app afresh: nothing it held in memory is left. */
const open = (): Promise<typeof import("./cookClips.ts")> => import("./cookClips.ts?" + ++opened);
const folder = () => path.join(phone.cache, "ImagePicker");
const videos = () => fs.readdirSync(folder()).sort();
const film = (name: string, age = 0): Clip => {
  const file = path.join(folder(), name), then = (Date.now() - age) / 1000;
  fs.writeFileSync(file, "v");
  fs.utimesSync(file, then, then);
  return { uri: "file://" + file, name, type: "video/quicktime", seconds: 5, at: Date.now() - age };
};

beforeEach(() => {
  root = fs.mkdtempSync(path.join(os.tmpdir(), "phone-"));
  phone.cache = path.join(root, "A", "Library", "Caches");
  phone.user = { user_id: "a b" };
  phone.os = "ios";
  fs.mkdirSync(folder(), { recursive: true });
  fs.mkdirSync(path.join(root, "A", "tmp", "capture-1"), { recursive: true });
});
afterEach(() => fs.rmSync(root, { recursive: true, force: true }));

test("clips and their request ID survive closing the app", async () => {
  const app = await open();
  app.keepClips([film("one.mov"), film("two.mov")]);
  const again = await open();
  assert.deepEqual((await again.readClips()).map((c) => c.name), ["one.mov", "two.mov"]);
  assert.equal(again.analysisId(), app.analysisId());
  again.keepClips([film("one.mov")]);
  assert.notEqual(again.analysisId(), app.analysisId());
});

test("clips are still there after the app is updated or run again from Xcode, which moves its folder", async () => {
  (await open()).keepClips([film("one.mov")]);
  fs.renameSync(path.join(root, "A"), path.join(root, "B"));
  phone.cache = path.join(root, "B", "Library", "Caches");
  const app = await open();
  const [clip] = await app.readClips();
  assert.ok(clip && fs.existsSync(clip.uri.replace("file://", "")), "the clip points at its new place");
  await app.forgetClips();
  assert.deepEqual(videos(), []);
});

test("another account does not see them", async () => {
  (await open()).keepClips([film("one.mov")]);
  phone.user = { user_id: "someone else" };
  assert.deepEqual(await (await open()).readClips(), []);
});

test("signing out leaves no video behind, listed or not, and keeps photos", async () => {
  const app = await open();
  app.keepClips([film("listed.mov")]);
  film("closed-before-it-was-listed.mov");
  film("photo.jpg");
  fs.writeFileSync(path.join(root, "A", "tmp", "recorder.MOV"), "v");
  await app.forgetClips();
  assert.deepEqual(videos(), ["photo.jpg"]);
  assert.deepEqual(fs.readdirSync(phone.cache), ["ImagePicker"]);
  assert.ok(!fs.existsSync(path.join(root, "A", "tmp", "recorder.MOV")));
  assert.deepEqual(await app.readClips(), []);
});

test("signing out does not delete what another account still has waiting", async () => {
  (await open()).keepClips([film("theirs.mov")]);
  phone.user = { user_id: "someone else" };
  const app = await open();
  await app.readClips();
  app.keepClips([film("mine.mov")]);
  await app.forgetClips();
  assert.deepEqual(videos(), ["theirs.mov"]);
});

test("at start, the recorder's own copies go and other temporary files stay", async () => {
  const tmp = path.join(root, "A", "tmp");
  for (const name of ["rec.MOV", "capture-1/captured.mov", "other.bin"]) fs.writeFileSync(path.join(tmp, name), "v");
  await (await open()).sweepClips();
  assert.deepEqual(fs.readdirSync(tmp).sort(), ["capture-1", "other.bin"]);
  assert.deepEqual(fs.readdirSync(path.join(tmp, "capture-1")), []);
});

test("at start, day-old videos go whoever filmed them; listed and new ones stay", async () => {
  const app = await open();
  app.keepClips([film("mine.mov")]);
  phone.user = { user_id: "gone" };
  app.keepClips([film("theirs-old.mov", DAY + 1000)]);
  phone.user = { user_id: "a b" };
  film("abandoned.mov", 2 * DAY);
  film("just-now.mov");
  film("photo.jpg", 2 * DAY);
  fs.writeFileSync(path.join(phone.cache, "cook-clips-x.json"), "{broken");
  await (await open()).sweepClips();
  assert.deepEqual(videos(), ["just-now.mov", "mine.mov", "photo.jpg"]);
  assert.deepEqual(fs.readdirSync(phone.cache).sort(), ["ImagePicker", "cook-clips-a%20b.json"]);
});

test("a clip runs out while the app stays open", async () => {
  const app = await open();
  app.keepClips([film("one.mov", DAY - 200)]);
  await new Promise((done) => setTimeout(done, 300));
  assert.deepEqual(await app.readClips(), []);
  assert.deepEqual(videos(), []);
});

test("the photo library is never touched", async () => {
  const mine = path.join(root, "DCIM.mov");
  fs.writeFileSync(mine, "v");
  (await open()).deleteClips([{ uri: "file://" + mine, name: "DCIM.mov", type: "video/quicktime", seconds: 1 }]);
  assert.ok(fs.existsSync(mine));
});
