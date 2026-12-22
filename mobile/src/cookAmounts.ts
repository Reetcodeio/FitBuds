/* Small rules for the Cook screen, kept apart so they can be tested without a phone. */

/* Grams for a share of the pot. The pot's weight and its per-100 g values use the same basis, so a
   half is exactly half the calories even when nothing was weighed. */
export const ateGrams = (pot: number, share: number) => Math.round(pot * share * 10) / 10;

/* One serving when the cook has servings. Otherwise the whole pot: people who cook for themselves
   mostly eat what they made. */
export const firstAmount = (cook: { servings: number | null; portion: number; yield_g: number }) =>
  String(cook.servings ? Math.round(cook.portion) : ateGrams(cook.yield_g, 1));

/* When an ingredient went in: "1:15", or "Clip 2, 0:12" if there were several clips. */
export function when(line: { t: number | null; clip?: number | null }, clips: number) {
  const s = line.t == null ? null : Math.round(line.t);
  const clock = s == null ? "" : Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0");
  return [clips > 1 && line.clip ? "Clip " + line.clip : "", clock].filter(Boolean).join(", ");
}

/* Lines that still need a person to look at them. */
export const toCheck = (row: { ingredient: string | null; sure?: boolean; line?: { needs_review: boolean } }) =>
  !!row.line?.needs_review && !(row.sure && row.ingredient);
