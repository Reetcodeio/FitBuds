/* Rules for clips, limits and retries on the Cook screen, kept apart so they can be tested
   without a phone. */

export type VideoStatus = {
  available: boolean;
  reason: "off" | "age" | "age_unknown" | "consent" | "limit" | "budget" | null;
  message: string | null;
  notice: { version: string; company: string; kept: string } | null;
  demo: boolean;
  left: { analyses: number; seconds: number };
  limits: { analyses: number; seconds: number };
};

/* Every name for the made-up answer says demo, so nobody can take it for recognition. */
export const words = (demo: boolean) =>
  demo
    ? {
        intro: "Record yourself cooking to try these screens. No AI looks at the video.",
        analyze: "Show the demo list",
        working: "Loading the demo list…",
        wait: "Your clips are being uploaded to test the connection. No AI looks at them.",
        review: "Demo list",
        ingredients: "Demo ingredients",
        save: "Save as a demo",
        log: "Log a demo",
        add: (meal: string) => `Add demo to ${meal}`,
      }
    : {
        intro:
          "Record yourself cooking. The AI lists each ingredient as it goes in and estimates how much, then the app totals the pot from USDA data. No weighing needed.",
        analyze: "List my ingredients",
        working: "Watching your video…",
        wait: "A short clip takes under a minute, a full cook longer. If the connection drops, the list is kept for you.",
        review: "Check ingredients",
        ingredients: "Ingredients",
        save: "Save this cook",
        log: "Log a cook",
        add: (meal: string) => `Add to ${meal}`,
      };

/* A clip waits this long for its cook to be finished. Then it is deleted from the phone. */
export const KEEP_MS = 24 * 60 * 60 * 1000;

const inDate = (at: number | null | undefined, now: number) =>
  at != null && at > now - KEEP_MS && at < now + KEEP_MS;

export const fresh = <T extends { at?: number }>(clips: T[], now: number) =>
  clips.filter((c) => inDate(c.at, now));

export const isVideo = (name: string) => /\.(mov|mp4|m4v|3gp)$/i.test(name);
export const fileName = (uri: string) => uri.slice(uri.lastIndexOf("/") + 1);

/* Videos in the picker's folder that no list mentions, such as after the app was closed halfway.
   Matched by name: the folder's own path changes when the app is updated.
   now: null means of any age. */
export function leftover(files: { name: string; changed: number | null }[], listed: string[], now: number | null) {
  const keep = new Set(listed.map(fileName));
  return files
    .filter((f) => isVideo(f.name) && !keep.has(f.name) && (now === null || !inDate(f.changed, now)))
    .map((f) => f.name);
}

export function spell(seconds: number) {
  const m = Math.floor(seconds / 60), s = Math.round(seconds % 60);
  return [m ? m + " min" : "", s || !m ? s + " s" : ""].filter(Boolean).join(" ");
}

export const allowance = ({ left }: VideoStatus) =>
  `${left.analyses} cooking ${left.analyses === 1 ? "video" : "videos"} and ${spell(left.seconds)} left today.`;

const length = (clips: { seconds: number | null }[]) => clips.reduce((t, c) => t + (c.seconds || 0), 0);

/* Seconds the next clip may last: one cook can't be longer than a whole day's allowance. */
export const room = (clips: { seconds: number | null }[], status: VideoStatus | null, oneClip: number) =>
  Math.max(0, Math.min(oneClip, (status?.limits.seconds ?? oneClip) - length(clips)));

/* The server measures the files itself. This only saves a pointless upload. */
export function tooLong(clips: { seconds: number | null }[], status: VideoStatus) {
  const total = length(clips);
  return total <= status.left.seconds
    ? null
    : `These clips are ${spell(total)} and you have ${spell(status.left.seconds)} left today. Remove one, or wait until midnight.`;
}

/* How an earlier request ended: its answer, or null if the video may be sent (again).
   dropped: how many lost connections to sit through before giving up. */
export async function outcome<T>(
  ask: () => Promise<{ state: string; result: T | null }>,
  wait: (ms: number) => Promise<unknown>,
  dropped: number,
): Promise<T | null> {
  for (let n = 0; n < 130; n++) {
    try {
      const { state, result } = await ask();
      if (state !== "running") return result;
    } catch (e) {
      if ((e as { status?: number }).status === 404) return null;
      if (dropped-- <= 0) throw e;
    }
    await wait(5000);
  }
  throw Error("Still working on your video. Come back to it in a few minutes.");
}
