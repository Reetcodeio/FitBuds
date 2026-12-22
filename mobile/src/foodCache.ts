import { Platform } from "react-native";
import { File, Paths } from "expo-file-system";
import { current, type Food } from "./client";

function cacheFile() {
  const user = current()?.user_id;
  // The cache is account scoped. Never show another account's food history.
  return user && Platform.OS !== "web"
    ? new File(Paths.cache, `foods-${encodeURIComponent(user)}.json`)
    : null;
}

export async function readFoodCache(): Promise<Food[]> {
  try {
    const file = cacheFile();
    if (!file?.exists) return [];
    const value: unknown = JSON.parse(await file.text());
    return Array.isArray(value) ? value as Food[] : [];
  } catch {
    return [];
  }
}

export function writeFoodCache(foods: Food[]) {
  try {
    const file = cacheFile();
    if (!file) return;
    if (!file.exists) file.create();
    file.write(JSON.stringify(foods));
  } catch {
    // Cache failures must not prevent food search or logging.
  }
}
