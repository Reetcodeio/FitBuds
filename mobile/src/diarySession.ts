import { Platform } from "react-native";
import { restore, sb, signout, startLocal, type Session } from "./client";

const sessionKey = "tracker.dev";
const rememberKey = "tracker.remember.local";
export const canRememberDiary =
  Platform.OS === "web" && !sb && typeof window !== "undefined" &&
  ["localhost", "127.0.0.1", "[::1]"].includes(window.location.hostname);

export function isDiaryRemembered() {
  if (!canRememberDiary) return false;
  const token = sessionStorage.getItem(sessionKey);
  return token !== null && localStorage.getItem(rememberKey) === token;
}

export function rememberDiary(remember: boolean) {
  if (!canRememberDiary) return;
  const token = sessionStorage.getItem(sessionKey);
  if (remember && token) localStorage.setItem(rememberKey, token);
  else if (isDiaryRemembered()) localStorage.removeItem(rememberKey);
}

async function restoreOrStart() {
  if (canRememberDiary && !sessionStorage.getItem(sessionKey)) {
    const saved = localStorage.getItem(rememberKey);
    if (saved) sessionStorage.setItem(sessionKey, saved);
  }
  const session = await restore();
  if (session || sb) return session;
  return startLocal();
}

let opening: Promise<Session | null> | undefined;
export function openDiarySession() {
  // Overlapping mounts or retries must share the same local account creation.
  opening ??= restoreOrStart().finally(() => { opening = undefined; });
  return opening;
}

export async function closeDiarySession() {
  const token = canRememberDiary ? sessionStorage.getItem(sessionKey) : null;
  await signout();
  if (token && localStorage.getItem(rememberKey) === token)
    localStorage.removeItem(rememberKey);
}
