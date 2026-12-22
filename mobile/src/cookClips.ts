import { Platform } from "react-native";
import * as Crypto from "expo-crypto";
import { Directory, File, Paths } from "expo-file-system";
import { current } from "./client";
import { fileName, fresh, isVideo, leftover } from "./cookRules";

export const MAX_CLIPS = 6;
// at: when it was filmed or picked. It is deleted a day later at the latest.
export type Clip = { uri: string; name: string; type: string; seconds: number | null; at?: number; file?: Blob };
/* One cook being filmed. The id goes with every request to analyze these clips, so the server can
   tell a retry from a new cook and never pays for the same clips twice. */
type Held = { user?: string; id: string; clips: Clip[] };

// A pot can simmer for half an hour between two clips. The list outlives the Cook screen, and on a
// phone it outlives the app being closed in the background.
let held: Held = { id: "", clips: [] };

const phone = Platform.OS !== "web";
const PREFIX = "cook-clips-";
const listOf = (user: string) => new File(Paths.cache, PREFIX + encodeURIComponent(user) + ".json");

const pickerFolder = () => new Directory(Paths.cache, "ImagePicker");

/* The app's own folder moves when the app is updated, or run again from Xcode. File names stay. */
function here(clip: Clip): Clip {
  if (new File(clip.uri).exists) return clip;
  const moved = new File(pickerFolder(), fileName(clip.uri));
  return moved.exists ? { ...clip, uri: moved.uri } : clip;
}

async function stored(file: File): Promise<{ id: string; clips: Clip[] }> {
  try {
    const saved = JSON.parse(await file.text());
    if (typeof saved?.id === "string" && Array.isArray(saved.clips))
      return { id: saved.id, clips: saved.clips.map(here) };
  } catch {
    // Missing or damaged. Its videos are deleted by age.
  }
  return { id: "", clips: [] };
}

export async function readClips(): Promise<Clip[]> {
  const user = current()?.user_id;
  if (held.user !== user) held = { user, id: "", clips: [] };
  if (user && phone && !held.clips.length) {
    const saved = await stored(listOf(user));
    // iOS may have cleared a video from the cache since.
    held = { user, id: saved.id, clips: saved.clips.filter((c) => new File(c.uri).exists) };
  }
  const keep = fresh(held.clips, Date.now());
  if (keep.length < held.clips.length) {
    deleteClips(held.clips.filter((c) => !keep.includes(c)));
    keepClips(keep);
  }
  return held.clips;
}

export function keepClips(clips: Clip[]) {
  const user = current()?.user_id;
  held = { user, id: Crypto.randomUUID(), clips };
  if (!user || !phone) return;
  try {
    const file = listOf(user);
    if (!clips.length) {
      if (file.exists) file.delete();
      return;
    }
    if (!file.exists) file.create();
    file.write(JSON.stringify({ id: held.id, clips }));
  } catch {
    // The clips still work while the app stays open.
  }
}

/* The same until the clips change. */
export const analysisId = () => held.id;

const remove = (file: File) => {
  try {
    if (file.exists) file.delete();
  } catch {
    // Already gone.
  }
};

/* Delete the app's own copies, which the picker puts in its cache. Never the photo library. */
export function deleteClips(clips: Clip[]) {
  if (!phone) return;
  for (const c of clips) if (/\/caches?\//i.test(c.uri)) remove(new File(c.uri));
}

/* Every clip list on this phone, whoever it belongs to. */
async function lists() {
  const files = Paths.cache.list().filter((f): f is File => f instanceof File && f.name.startsWith(PREFIX));
  return Promise.all(files.map(async (file) => ({ file, clips: (await stored(file)).clips })));
}

function deleteLeftovers(listed: Clip[], now: number | null) {
  const folder = pickerFolder();
  const files = folder.exists ? folder.list().filter((f): f is File => f instanceof File) : [];
  const found = files.map((f) => ({ name: f.name, changed: f.modificationTime }));
  const old = new Set(leftover(found, listed.map((c) => c.uri), now));
  for (const f of files) if (old.has(f.name)) remove(f);
}

/* Signing out, deleting the account or no longer allowing video: nothing of this person's stays,
   not even a clip the app was closed on before it was listed. */
export async function forgetClips() {
  deleteClips(await readClips());
  keepClips([]);
  if (!phone) return;
  clearRecorderCopies();
  try {
    deleteLeftovers((await lists()).flatMap((l) => l.clips), null);
  } catch {
    // Whatever is left goes by age when the app starts.
  }
}

/* On iPhone the picker copies a recording and leaves the original in the app's temporary folder. */
export function clearRecorderCopies() {
  if (Platform.OS !== "ios") return;
  try {
    const folder = new Directory(Paths.cache.parentDirectory.parentDirectory, "tmp");
    for (const item of folder.exists ? folder.list() : []) {
      if (item instanceof File) {
        if (isVideo(item.name)) remove(item);
      } else for (const inside of item.list()) if (inside instanceof File && isVideo(inside.name)) remove(inside);
    }
  } catch {
    // iOS empties this folder by itself, only later.
  }
}

/* When the app starts: delete every clip older than a day, whoever filmed it, and any video that
   was left behind when the app was closed halfway. */
export async function sweepClips() {
  if (!phone) return;
  clearRecorderCopies();
  try {
    const now = Date.now();
    const kept: Clip[] = [];
    for (const { file, clips } of await lists()) {
      const keep = fresh(clips, now);
      deleteClips(clips.filter((c) => !keep.includes(c)));
      kept.push(...keep);
      if (!keep.length) remove(file);
    }
    deleteLeftovers(kept, now);
  } catch {
    // Tried again the next time the app starts.
  }
}
