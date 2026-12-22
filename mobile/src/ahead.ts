/* Diary entries shown ahead of the server's copy of the day.

   A new food appears at once and is saved behind the screen. "saved" is unset while the save is on
   its way; afterwards it holds the newest day load begun by then. That load may have read the diary
   before the save, so the entry stays until the answer to a later one. */
export type Entry = { id: string; date: string; nutrients: Record<string, number | null> };
export type Ahead<E extends Entry = Entry> = { entry: E; saved?: number };

export const drop = <E extends Entry>(list: Ahead<E>[], id: string) => list.filter((a) => a.entry.id !== id);
export const put = <E extends Entry>(list: Ahead<E>[], entry: E, saved?: number): Ahead<E>[] => [
  ...drop(list, entry.id),
  { entry, saved },
];
/* What is still needed once day load n is on screen. */
export const loaded = <E extends Entry>(list: Ahead<E>[], n: number) =>
  list.filter((a) => a.saved === undefined || n <= a.saved);

/* The day as loaded, plus the entries ahead of it. Totals follow the API's totals(). */
export function withAhead<E extends Entry, D extends { entries: E[]; totals: Record<string, number | null> }>(
  day: D,
  date: string,
  list: Ahead<E>[],
): D {
  const mine = new Map(list.filter((a) => a.entry.date === date).map((a) => [a.entry.id, a.entry]));
  if (!mine.size) return day;
  const known = new Set(day.entries.map((e) => e.id));
  const entries = [
    ...day.entries.map((e) => mine.get(e.id) ?? e),
    ...[...mine.values()].filter((e) => !known.has(e.id)),
  ];
  const totals: Record<string, number | null> = {};
  for (const k of Object.keys(entries[0].nutrients)) {
    const values = entries.map((e) => e.nutrients[k]);
    totals[k] = values.some((v) => v == null)
      ? null
      : Math.round((values as number[]).reduce((t, v) => t + v, 0) * 1000) / 1000;
  }
  return { ...day, entries, totals };
}
