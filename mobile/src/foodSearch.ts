/* Longer than the gap between two letters at a normal typing pace. The server can't drop a search
   once asked, and one for the first two letters of a word can keep it busy for seconds. */
export const PAUSE_MS = 400;

/* Ask once typing pauses. The function returned cancels: nothing asked later, no answer applied. */
export function afterPause<T>(
  ask: () => Promise<T>,
  done: (value: T) => void,
  failed: () => void,
  ms = PAUSE_MS,
) {
  let live = true;
  const timer = setTimeout(() => {
    ask().then(
      (v) => { if (live) done(v); },
      () => { if (live) failed(); },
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
