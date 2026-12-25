import "react-native-url-polyfill/auto";
import { Platform } from "react-native";
import * as SecureStore from "expo-secure-store";
import * as WebBrowser from "expo-web-browser";
import { createClient } from "@supabase/supabase-js";
import { resendIfDropped } from "./resend";

export const base = (
  process.env.EXPO_PUBLIC_API_URL ||
  (Platform.OS === "web" && typeof window !== "undefined"
    ? window.location.origin
    : "http://127.0.0.1:8000")
).replace(/\/$/, "");
const url = process.env.EXPO_PUBLIC_SUPABASE_URL;
const key = process.env.EXPO_PUBLIC_SUPABASE_PUBLISHABLE_KEY;
if (!!url !== !!key) throw Error("Both public Supabase settings are required.");
if (url && !base.startsWith("https://"))
  throw Error("Use HTTPS for the hosted API.");
// The local development identity only. If a build can't reach the keychain (an unsigned
// Simulator build has no application-identifier), keep it for this run instead of failing
// to open. Hosted sign-in (Supabase) never falls back: its session must stay in the vault.
const LOCAL_KEY = "tracker.dev";
const memory = new Map<string, string>();
const local = (k: string) => !url && k === LOCAL_KEY;
// A refresh token can exceed a single SecureStore value. Keep auth chunks in the OS vault.
const vault = {
  async getItem(k: string) {
    if (Platform.OS === "web") return sessionStorage.getItem(k);
    if (local(k)) {
      try {
        return (await keychain.getItem(k)) ?? memory.get(k) ?? null;
      } catch (e) {
        console.warn("Keychain unavailable; local diary token kept in memory.", e);
        return memory.get(k) ?? null;
      }
    }
    return keychain.getItem(k);
  },
  async setItem(k: string, value: string) {
    if (Platform.OS === "web") {
      sessionStorage.setItem(k, value);
      return;
    }
    if (local(k)) {
      memory.set(k, value);
      try {
        await keychain.setItem(k, value);
      } catch (e) {
        console.warn("Keychain unavailable; local diary token kept in memory.", e);
      }
      return;
    }
    await keychain.setItem(k, value);
  },
  async removeItem(k: string) {
    if (Platform.OS === "web") {
      sessionStorage.removeItem(k);
      return;
    }
    memory.delete(k);
    if (local(k)) {
      try {
        await keychain.removeItem(k);
      } catch {
        // Nothing stored there to remove.
      }
      return;
    }
    await keychain.removeItem(k);
  },
};
const keychain = {
  async getItem(k: string) {
    const meta = await SecureStore.getItemAsync(k);
    if (!meta) return null;
    const { n, id } = JSON.parse(meta);
    const parts = await Promise.all(
      Array.from({ length: n }, (_, i) =>
        SecureStore.getItemAsync(k + "." + id + "." + i),
      ),
    );
    return parts.some((v) => v === null) ? null : parts.join("");
  },
  async setItem(k: string, value: string) {
    const old = await SecureStore.getItemAsync(k);
    const id = Date.now().toString(36) + Math.random().toString(36).slice(2);
    const parts = value.match(/[\s\S]{1,1000}/g) || [""];
    await Promise.all(
      parts.map((part, i) =>
        SecureStore.setItemAsync(k + "." + id + "." + i, part),
      ),
    );
    await SecureStore.setItemAsync(k, JSON.stringify({ n: parts.length, id }));
    if (old) {
      const m = JSON.parse(old);
      await Promise.all(
        Array.from({ length: m.n }, (_, i) =>
          SecureStore.deleteItemAsync(k + "." + m.id + "." + i),
        ),
      );
    }
  },
  async removeItem(k: string) {
    const old = await SecureStore.getItemAsync(k);
    await SecureStore.deleteItemAsync(k);
    if (old) {
      const m = JSON.parse(old);
      await Promise.all(
        Array.from({ length: m.n }, (_, i) =>
          SecureStore.deleteItemAsync(k + "." + m.id + "." + i),
        ),
      );
    }
  },
};
export const sb =
  url && key
    ? createClient(url, key, {
        auth: {
          storage: vault,
          autoRefreshToken: true,
          persistSession: true,
          detectSessionInUrl: false,
          flowType: "pkce",
        },
      })
    : null;
export type Session = { user_id: string; access_token: string };
let active: Session | null = null;
export function current() {
  return active;
}
export async function restore() {
  if (sb) {
    const { data, error } = await sb.auth.getSession();
    if (error) throw error;
    active = data.session
      ? {
          user_id: data.session.user.id,
          access_token: data.session.access_token,
        }
      : null;
  } else {
    const raw = await vault.getItem("tracker.dev");
    active = raw ? JSON.parse(raw) : null;
  }
  return active;
}
export async function startLocal() {
  const session = await api<Session>("/dev/session", "POST");
  await vault.setItem("tracker.dev", JSON.stringify(session));
  active = session;
  return session;
}
export async function sign(email: string, password: string, create: boolean) {
  if (!sb) throw Error("Supabase is not configured.");
  const result = create
    ? await sb.auth.signUp({ email, password })
    : await sb.auth.signInWithPassword({ email, password });
  if (result.error) throw result.error;
  if (!result.data.session)
    throw Error("Check your email to confirm, then sign in here.");
  return restore();
}
export async function oauth(provider: "apple" | "google") {
  if (!sb) throw Error("Supabase is not configured.");
  const redirectTo = "aicalorietracker://auth/callback";
  const { data, error } = await sb.auth.signInWithOAuth({
    provider,
    options: { redirectTo, skipBrowserRedirect: true },
  });
  if (error || !data.url) throw error || Error("Provider unavailable.");
  const res = await WebBrowser.openAuthSessionAsync(data.url, redirectTo);
  if (res.type !== "success") return null;
  const code = new URL(res.url).searchParams.get("code");
  if (!code) throw Error("Sign-in did not return a code.");
  const exchanged = await sb.auth.exchangeCodeForSession(code);
  if (exchanged.error) throw exchanged.error;
  return restore();
}
export async function signout() {
  if (sb) await sb.auth.signOut({ scope: "local" });
  await vault.removeItem("tracker.dev");
  active = null;
}
export class ApiError extends Error {
  constructor(
    public status: number,
    msg: string,
    public timedOut = false,
  ) {
    super(msg);
  }
}
export const UNREACHABLE =
  "You’re offline or the service is unreachable. Check the connection and try again.";
/* The hosted service can take a minute to wake. Giving up sooner on a diary change reports it as
   failed although the service then completes it. */
const PATIENT = /^\/(diary|nutrition)\b/;
export async function api<T = any>(
  path: string,
  method = "GET",
  data?: unknown,
  timeoutMs = sb && (method.toUpperCase() === "GET" || PATIENT.test(path)) ? 75000 : 18000,
): Promise<T> {
  const send = () => request<T>(path, method, data, timeoutMs);
  return method.toUpperCase() === "GET" ? resendIfDropped(send) : send();
}
async function request<T>(path: string, method: string, data: unknown, timeoutMs: number): Promise<T> {
  const session = sb ? (await sb.auth.getSession()).data.session : null;
  const token = sb ? session?.access_token : active?.access_token;
  const form = data instanceof FormData;
  const ctrl = new AbortController();
  const began = Date.now();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const r = await fetch(base + "/v1" + path, {
      method,
      signal: ctrl.signal,
      headers: {
        ...(token ? { Authorization: "Bearer " + token } : {}),
        ...(form || data === undefined
          ? {}
          : { "Content-Type": "application/json" }),
      },
      body: form ? data : data === undefined ? undefined : JSON.stringify(data),
    });
    const text = await r.text();
    let json: any = null;
    try {
      json = text ? JSON.parse(text) : null;
    } catch {
      // A proxy or server error page, not the API's JSON. Report the status honestly.
      if (!r.ok) throw new ApiError(r.status, statusText(r.status));
      throw new ApiError(r.status, "The service sent an unreadable answer. Try again.");
    }
    if (!r.ok) throw new ApiError(r.status, explain(json?.detail, r.status));
    return json;
  } catch (e) {
    if (e instanceof ApiError) throw e;
    // Diagnostics: why the phone shows the offline message.
    console.error("[req] no answer", method, path.split("?")[0], Date.now() - began + "ms",
      ctrl.signal.aborted ? "app time limit" : String(e));
    throw new ApiError(0, UNREACHABLE, ctrl.signal.aborted);
  } finally {
    clearTimeout(timer);
  }
}
const FIELDS: Record<string, string> = {
  age: "Age",
  height: "Height",
  weight: "Weight",
  kg: "Weight",
  grams: "Grams",
  katori: "Katori size",
  roti: "Roti size",
  tsp_ml: "Teaspoon",
  tbsp_ml: "Tablespoon",
  cup_ml: "Cup",
  serving: "Serving size",
  name: "Name",
  override: "Daily energy",
  protein_override: "Protein",
  fat_override: "Fat",
  carbs_override: "Carbohydrate",
  cooked_weight_g: "Pot weight",
  servings: "Servings",
  date: "Date",
};
const PHRASES: [RegExp, string][] = [
  [/^Input should be greater than or equal to /, "must be at least "],
  [/^Input should be less than or equal to /, "must be at most "],
  [/^Input should be greater than /, "must be more than "],
  [/^Input should be less than /, "must be less than "],
  [/^Input should be a (valid|finite) (number|integer).*/, "must be a number"],
  [/^Field required$/, "is required"],
  [/^String should have at least 1 character$/, "is required"],
];
/* Turn a FastAPI 422 into one plain sentence that names the field. */
export function explain(detail: any, status = 422): string {
  if (typeof detail === "string") return detail;
  const first = Array.isArray(detail) ? detail[0] : null;
  if (!first?.msg) return statusText(status);
  const key = String(first.loc?.[first.loc.length - 1] ?? "");
  let msg = String(first.msg);
  for (const [re, to] of PHRASES) msg = msg.replace(re, to);
  const field = FIELDS[key];
  if (!field) return msg.charAt(0).toUpperCase() + msg.slice(1) + ".";
  return field + " " + msg.replace(/\.$/, "") + ".";
}
function statusText(status: number) {
  if (status === 413) return "That file is too large. Try a smaller one.";
  if (status === 429) return "Too many tries in a row. Wait a minute, then try again.";
  if (status >= 500) return "The service had a problem. Try again in a moment.";
  return "That didn’t work. Check the details and try again.";
}
export function day() {
  const d = new Date();
  return [
    d.getFullYear(),
    String(d.getMonth() + 1).padStart(2, "0"),
    String(d.getDate()).padStart(2, "0"),
  ].join("-");
}
export type Food = {
  id: string;
  name: string;
  hindi: string;
  group: string;
  unit: string;
  default_g: number;
  oil: boolean;
  review: string;
  source: string;
  notes?: string;
  favorite?: boolean;
  recent?: boolean;
  minutes?: number;
  method?: string;
  ingredients?: Record<string, number>;
  classifier?: boolean;
  kind: string;
  version: string;
  nutrients?: Record<string, number | null>;
  per100?: Record<string, number | null>;
  aliases?: string[];
  portion?: number;
  // Lists: the energy in the default serving. My foods: the label's serving name.
  serving_kcal?: number | null;
  serving_label?: string;
  // Packaged drinks listed per 100 ml: what the source gives and what it leaves out.
  basis_note?: string;
  // An older saved copy, used because the product couldn't be checked again just now.
  stale?: boolean;
  brand?: string;
  // USDA reference foods (kind "food") only.
  usda_name?: string;
  fdc_id?: number;
  portion_basis?: string;
};
export type Profile = {
  hide_numbers: boolean;
  memory: boolean;
  share_photos: boolean;
  diet: string;
  allergies: string[];
  // Spoon and cup sizes are there once the person has set them.
  portions: { katori: number; roti: number; tsp_ml?: number; tbsp_ml?: number; cup_ml?: number };
  onboarded: boolean;
  // Whether this server can analyze a cooking video. Without it, ingredients are typed in.
  cook_video?: boolean;
  // This server has no video AI: whatever is filmed, it answers with the same made-up dal.
  cook_demo?: boolean;
  // Which company's video analysis this person agreed to, and when.
  cook_consent?: { version: string; at: string };
  // Which wording about sending voice entries to outside AI companies they agreed to, and when.
  voice_consent?: { version: string; at: string };
  targets: Record<string, any> | null;
  body: any;
  chai_milk: boolean;
  chai_sugar: boolean;
};
export const num = (v: number | null | undefined) =>
  v == null ? "Unknown" : Math.round(v).toString();
/* Rounded with digit grouping, for display text: 2,211 */
export const fmt = (v: number | null | undefined) =>
  v == null ? "Unknown" : Math.round(v).toLocaleString("en-IN");
/* "about 150 g": honest precision for estimates (v1.2 plan, 18.4) */
export const about = (g: number) =>
  "about " + (g >= 100 ? Math.round(g / 5) * 5 : Math.round(g)) + " g";
/* "2026-11-30" plus n days, in local time. */
export const shift = (iso: string, n: number) => {
  const d = new Date(iso + "T12:00:00");
  d.setDate(d.getDate() + n);
  return [
    d.getFullYear(),
    String(d.getMonth() + 1).padStart(2, "0"),
    String(d.getDate()).padStart(2, "0"),
  ].join("-");
};
/* "Today", "Yesterday", "Tomorrow" or "Sat, 28 Nov" */
export const dayName = (iso: string) => {
  const t = day();
  if (iso === t) return "Today";
  if (iso === shift(t, -1)) return "Yesterday";
  if (iso === shift(t, 1)) return "Tomorrow";
  const d = new Date(iso + "T12:00:00");
  return (
    d.toLocaleDateString("en-GB", { weekday: "short" }) +
    ", " +
    d.toLocaleDateString("en-GB", { day: "numeric", month: "short" })
  );
};
/* "Monday, 30 November" */
export const longDate = (iso: string) => {
  const d = new Date(iso + "T12:00:00");
  return (
    d.toLocaleDateString("en-GB", { weekday: "long" }) +
    ", " +
    d.toLocaleDateString("en-GB", { day: "numeric", month: "long" })
  );
};
/* Default meal by the clock: people log what they are about to eat. */
export const mealNow = () => {
  const h = new Date().getHours();
  return h < 11 ? "breakfast" : h < 15 ? "lunch" : h < 18 ? "snacks" : "dinner";
};
