/* Rules for the Voice log screen, kept apart so they can be tested without a phone.
   Nothing here hears or understands anything. The phone's dictation hears, the server's plain
   rules read the words, and the person checks the result before it is saved. */

export type Match = { id: string; name: string; source: string; default_g: number };
/* One food as the server read it. said: an amount that is not a weight, such as "2 cups". */
export type Heard = {
  label: string;
  options: Match[];
  grams?: number | null;
  said?: string | null;
  // Only from AI: the match it points at, and whether the words left no doubt.
  suggested?: string | null;
  sure?: boolean;
};
export type Review = Heard & { key: string; selected: string; weight: string };
/* ai: an AI read the words. dropped: foods it named that nobody said. */
export type Answer = { engine?: string; ai?: boolean; meal?: string | null; items: Heard[]; dropped?: number };

/* How long the phone keeps listening when nothing new is heard. The owner has still to choose
   between 30 and 60 seconds. */
export const QUIET_SECONDS = 30;

/* Saying one of these ends the listening. A bare "off" is left out: "turn off the heat". */
const ENDING = /[\s,.]*\b(?:stop listening|i['’]?m done|i am done|that['’]?s all|that is all)[\s.!]*$/i;

/* A stop phrase counts once this long has passed with nothing more said, so that
   "I'm done with the onions" does not stop it halfway. */
export const STOP_PAUSE_MS = 1200;

/* The words heard so far without a closing stop phrase, and whether one was said. */
export function heard(text: string) {
  const said = (text || "").replace(/\s+/g, " ").trim();
  const stop = ENDING.test(said);
  return { text: stop ? said.replace(ENDING, "").trim() : said, stop };
}

/* Proposals hold only for the exact words they were read from. from: those words, or null when the
   foods came from a photo. */
export const CHANGED = "The words changed. Tap Find matches again.";
export const matchesWords = (from: string | null | undefined, shown: string) => from == null || from === shown;

/* The meal the rules found, if the diary has it. Otherwise the one already chosen. */
export const mealFrom = (found: string | null | undefined, meals: readonly string[], chosen: string) =>
  found && meals.includes(found) ? found : chosen;

/* Who heard the words and who read them, said plainly so nobody takes rules for AI. */
export function credit(by: "phone" | "typed" | "ai", engine?: string, ai = false, hearer = "AI") {
  return [
    by === "phone" ? "Heard by your phone’s dictation." : by === "ai" ? `Written down by ${hearer}.` : "",
    !engine || engine === "rules" ? "Read by plain rules, not AI." : ai ? `Read by ${engine}, an AI that can be wrong.` : `Read by ${engine}.`,
    "Check each food, its grams and the meal before you add them.",
  ]
    .filter(Boolean)
    .join(" ");
}

/* What to say about grams that were not heard as a weight. The field then shows the food's usual
   portion, which must not pass for what was said. */
export function amountNote(item: { grams?: number | null; said?: string | null }) {
  if (item.grams) return null;
  const usual = "The grams shown are this food’s usual portion. Change them to what you ate.";
  return (item.said ? `You said ${item.said}, which isn’t a weight. ` : "No weight was found. ") + usual;
}

/* The match chosen for the person before they look: only one the AI pointed at without any doubt.
   It is still theirs to change, and nothing is saved until they tap Add. */
export const firstChoice = (item: Heard) =>
  item.sure && item.grams && item.options.some((o) => o.id === item.suggested) ? item.suggested! : "";

export type NewEntry = { id: string; date: string; meal: string; food_id: string; grams: number; source: string };

/* The entries a tap on Add would save, or what still stops it. Nothing is saved from here. */
export function toSave(
  groups: Pick<Review, "key" | "selected" | "weight">[],
  date: string,
  meal: string,
  source: "search" | "scan",
): { entries: NewEntry[]; error?: undefined } | { entries?: undefined; error: string } {
  const entries = groups
    .filter((g) => g.selected)
    .map((g) => ({ id: g.key, date, meal, food_id: g.selected, grams: Number(g.weight), source }));
  if (!entries.length) return { error: "Choose a match for at least one food." };
  if (entries.some((e) => !(e.grams > 0 && e.grams <= 5000)))
    return { error: "Enter grams between 1 and 5000 for each food you chose." };
  return { entries };
}
