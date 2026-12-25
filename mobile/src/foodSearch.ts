/* Longer than the gap between two letters at a normal typing pace. The server can't drop a search
   once asked, and one for the first two letters of a word can keep it busy for seconds. */
export const PAUSE_MS = 400;

/* The server sends local and reference foods first, then bundled catalog foods.
   Keep the sections explicit even if a future server changes their order. */
export function splitPackaged<F extends { group: string }>(foods: F[]) {
  return {
    local: foods.filter((f) => f.group !== "Expanded catalog"),
    packaged: foods.filter((f) => f.group === "Expanded catalog"),
  };
}

/* Ask once typing pauses. The function returned cancels: nothing asked later, no answer applied. */
export function afterPause<T>(
  ask: () => Promise<T>,
  done: (value: T) => void,
  failed: (error: any) => void,
  ms = PAUSE_MS,
) {
  let live = true;
  const timer = setTimeout(() => {
    ask().then(
      (v) => { if (live) done(v); },
      (e) => { if (live) failed(e); },
    );
  }, ms);
  return () => {
    live = false;
    clearTimeout(timer);
  };
}

type Named = { name: string; hindi: string; aliases?: string[]; group: string };
/* The foods already on this phone that match what was typed. */
export function matching<F extends Named>(foods: F[], q: string, group: string) {
  const needle = q.trim().toLowerCase();
  return foods.filter(
    (v) =>
      (!group || v.group === group) &&
      [v.name, v.hindi, ...(v.aliases || [])].join(" ").toLowerCase().includes(needle),
  );
}

/* Why a search didn't finish. The list on screen is then only what this phone already had, so it must
   not read as the full answer. */
export function searchIssue(status: number, timedOut = false): string {
  const why =
    status === 429 ? "Too many searches in a row. Wait a minute."
    : status === 401 ? "Sign-in needed to search the full food list."
    : status === 0 && timedOut ? "Food search took too long to answer."
    : status === 0 ? "Can’t reach FitBuds. Check your connection."
    : "FitBuds had a problem searching.";
  return why + " Only foods saved on this phone are shown, and logging may not work yet.";
}
