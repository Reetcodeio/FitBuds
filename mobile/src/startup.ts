/* Opening the diary: what Today shows comes first, the rest follows in the background.

   The API serves one request per account at a time (each holds the account's lock until it
   commits), so requests sent together still queue on the server. Saved meals and the food list
   are therefore asked for only once Today's data has arrived, and never twice at once. */
import type { Food } from "./client";

type Get = <T>(path: string) => Promise<T>;
export type SavedMeal = { id: string; name: string };
export type Rest = { saved?: SavedMeal[]; foods?: Food[] };

/* The profile (goals and settings), the day's diary and the weight log: all that Today shows. */
export function loadToday<P, D, W>(get: Get, on: string) {
  return Promise.all([get<P>("/profile"), get<D>("/diary?date=" + on), get<W>("/weights")]);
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
