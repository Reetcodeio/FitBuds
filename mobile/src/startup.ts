/* Opening the diary: what Today shows comes first, the rest follows in the background.

   The API serves one request per account at a time (each holds the account's lock until it
   commits), so requests sent together still queue on the server. Saved meals and the food list
   are therefore asked for only once Today's data has arrived, and never twice at once. */
import type { Food } from "./client";

type Get = <T>(path: string) => Promise<T>;
export type SavedMeal = { id: string; name: string };
export type Rest = { saved?: SavedMeal[]; foods?: Food[] };

// APIs from before /today answer it with 404. They get the three separate requests from then on.
const separate = new WeakSet<Get>();

/* The profile (goals and settings), the day's diary and the weight log: all that Today shows.
   Asked for in one request, since each request pays for a sign-in check, a database connection
   and the account's lock before its own work. */
export async function loadToday<P, D, W>(get: Get, on: string): Promise<[P, D, W]> {
  if (!separate.has(get)) {
    try {
      const today = await get<{ profile: P; diary: D; weights: W }>("/today?date=" + on);
      return [today.profile, today.diary, today.weights];
    } catch (e) {
      if ((e as { status?: number }).status !== 404) throw e;
      separate.add(get);
    }
  }
  const [profile, diary, weights] = await Promise.all([
    get<P>("/profile"),
    get<D>("/diary?date=" + on),
    get<W>("/weights"),
  ]);
  return [profile as P, diary as D, weights as W];
}

/* Saved meals and the food list, which only Add food and More use.
   ensure: join the load already running, or start one, so nothing is asked for twice at once.
   reload: ask again after a change. A load it replaces can no longer apply its answer.
   cancel: on sign-out, keep running loads from applying theirs.
   Each list that arrives is applied; the promise rejects with the first failure. */
export function restLoader(get: Get, apply: (rest: Rest) => void) {
  let newest = 0;
  let running: Promise<void> | undefined;
  const reload = () => {
    const n = ++newest;
    const load = Promise.allSettled([
      get<SavedMeal[]>("/saved-meals"),
      get<Food[]>("/foods/search"),
    ]).then(([saved, foods]) => {
      if (n !== newest) return;
      const rest: Rest = {};
      if (saved.status === "fulfilled") rest.saved = saved.value;
      if (foods.status === "fulfilled") rest.foods = foods.value;
      apply(rest);
      for (const r of [saved, foods]) if (r.status === "rejected") throw r.reason;
    });
    const settle = () => {
      if (running === load) running = undefined;
    };
    running = load;
    load.then(settle, settle);
    return load;
  };
  return {
    ensure: () => running ?? reload(),
    reload,
    cancel() {
      newest++;
      running = undefined;
    },
  };
}
