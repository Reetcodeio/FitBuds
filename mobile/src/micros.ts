export type MicroItem = {
  id: string;
  name: string;
  unit: string;
  amount: number;
  /** False when a food doesn't list this, so the amount is a minimum. */
  complete: boolean;
  daily: number | null;
  percent: number | null;
  from: { name: string; amount: number }[];
};
export type MicroPage = {
  foods: number;
  counted: number;
  for: "men" | "women" | "adults" | null;
  groups: { title: string; limit: boolean; items: MicroItem[] }[];
};

/** Enough digits to be useful, never more than the source can support. */
export function microAmount(v: number): string {
  if (v > 0 && v < 0.01) return "under 0.01";
  const digits = v >= 100 ? 0 : v >= 1 ? 1 : 2;
  return Number(v.toFixed(digits)).toLocaleString("en-IN", { maximumFractionDigits: 2 });
}

export function microText(i: MicroItem): string {
  const least = i.complete ? "" : i.amount > 0 ? "at least " : "";
  if (!i.complete && !i.amount) return "Not listed";
  return `${least}${microAmount(i.amount)}${i.daily == null ? "" : " of " + microAmount(i.daily)} ${i.unit}`;
}

export function microSources(i: MicroItem): string {
  const from = i.from.length
    ? "Mostly from " + i.from.map((f) => `${f.name} (${microAmount(f.amount)} ${i.unit})`).join(", ") + "."
    : i.complete
      ? "None of these foods have any."
      : "";
  return [from, i.complete ? "" : "Some foods don’t list it, so the real amount may be higher."].filter(Boolean).join(" ");
}

/** What the logged foods do list, for when a day's total is unknown because one food leaves it out. */
export function listedTotal(entries: { source?: string; nutrients: Record<string, number | null> }[], key: string) {
  const known = entries.filter((e) => e.source !== "quick" && e.nutrients[key] != null);
  return known.length ? known.reduce((t, e) => t + (e.nutrients[key] as number), 0) : null;
}
