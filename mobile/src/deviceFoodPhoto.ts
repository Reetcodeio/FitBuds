import { requireOptionalNativeModule } from "expo-modules-core";

import { api, Food } from "./client";
import { isMixedDishLabel } from "./photoLabels";

// Android food photos: label on the device with the bundled ML Kit model, then look the
// labels up with the normal signed-in food search. The user reviews every suggestion;
// nothing estimates grams or saves an entry. No photo is uploaded and no scan ID exists.
type DeviceVision = { classifyPhoto(uri: string): Promise<string[]> };

const nativeModule =
  process.env.EXPO_OS === "android"
    ? requireOptionalNativeModule<DeviceVision>("FitBudsDevice")
    : null;
export const photoVision = typeof nativeModule?.classifyPhoto === "function" ? nativeModule : null;

const GENERIC_LABELS = new Set([
  "food", "dish", "cuisine", "meal", "ingredient", "recipe", "produce", "fast food",
  "snack", "dessert", "drink", "beverage", "baked goods", "tableware", "dishware",
  "plate", "bowl", "cup", "cutlery", "table", "hand", "finger", "person", "room",
]);
const MAX_LABELS = 3;
const PER_LABEL = 2;

export async function suggestFromDevice(vision: DeviceVision, uri: string) {
  const labels: string[] = [];
  for (const raw of await vision.classifyPhoto(uri)) {
    const label = raw.trim().toLowerCase();
    if (label && !GENERIC_LABELS.has(label) && !isMixedDishLabel(label) && !labels.includes(label)) labels.push(label);
    if (labels.length === MAX_LABELS) break;
  }
  const seen = new Set<string>();
  const matches: { id: string; evidence: string; food: Food }[] = [];
  for (const label of labels) {
    const found = await api<Food[]>("/foods/search?q=" + encodeURIComponent(label));
    for (const food of found.slice(0, PER_LABEL)) {
      if (seen.has(food.id)) continue;
      seen.add(food.id);
      matches.push({ id: food.id, evidence: "Photo label on this phone: " + label, food });
    }
  }
  return { route: matches.length ? "confirm" : "search", matches };
}
