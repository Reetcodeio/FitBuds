import React, { useEffect, useRef, useState } from "react";
import { Platform, Pressable, StyleSheet, View } from "react-native";
import * as SecureStore from "expo-secure-store";
import { day, fmt, shift } from "./client";
import { Button, Field, pressScale, Txt } from "./ui";
import { useTheme } from "./theme";

const STEP_GOAL = 6000;
const BLUE = "#1684CF";

async function readCount(key: string) {
  const value = Platform.OS === "web" ? localStorage.getItem(key) : await SecureStore.getItemAsync(key);
  if (value === null) return null;
  if (!/^\d+$/.test(value) || !Number.isSafeInteger(Number(value))) throw Error("Invalid step count");
  return Number(value);
}

const dayKey = (userId: string, date: string) => `tracker.steps.${userId}.${date}`;
// Secure storage can't list its keys, so native builds note the first day an account saved steps.
const sinceKey = (userId: string) => `tracker.steps.${userId}.since`;
const isDay = (v: string | null) => !!v && /^\d{4}-\d{2}-\d{2}$/.test(v);

async function storeCount(userId: string, date: string, value: number | null) {
  const key = dayKey(userId, date);
  if (Platform.OS === "web") {
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, String(value));
  } else if (value === null) {
    await SecureStore.deleteItemAsync(key);
  } else {
    await SecureStore.setItemAsync(key, String(value));
    const since = await SecureStore.getItemAsync(sinceKey(userId));
    if (!isDay(since) || date < since!) await SecureStore.setItemAsync(sinceKey(userId), date);
  }
}

/* Remove every step count this device keeps for an account. Used when the account is deleted. */
export async function forgetSteps(userId: string) {
  const prefix = `tracker.steps.${userId}.`;
  if (Platform.OS === "web") {
    for (const k of Object.keys(localStorage)) if (k.startsWith(prefix)) localStorage.removeItem(k);
    return;
  }
  const today = day();
  const since = await SecureStore.getItemAsync(sinceKey(userId)).catch(() => null);
  // Counts saved before this note existed have no start day: look back a little over a year.
  let d = isDay(since) && since! <= today ? since! : shift(today, -400);
  const last = isDay(since) && since! > today ? since! : today;
  const keys: string[] = [];
  for (; d <= last; d = shift(d, 1)) keys.push(dayKey(userId, d));
  for (let i = 0; i < keys.length; i += 50)
    await Promise.all(keys.slice(i, i + 50).map((k) => SecureStore.deleteItemAsync(k).catch(() => undefined)));
  await SecureStore.deleteItemAsync(sinceKey(userId)).catch(() => undefined);
}

// The parent keys this card by account and local date so a pending edit never moves to another day.
export function TodaySteps({ userId, date, children }: {
  userId: string;
  date: string;
  children: React.ReactNode;
}) {
  const { c, reduceMotion } = useTheme();
  const key = dayKey(userId, date);
  const [count, setCount] = useState<number | null>(null);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const writing = useRef(false);

  useEffect(() => {
    let active = true;
    readCount(key)
      .then(value => { if (active) setCount(value); })
      .catch(() => { if (active) setError("Couldn’t read the steps saved on this device."); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [key]);

  async function save(clear = false) {
    if (writing.current) return;
    const input = draft.trim();
    if (!clear && (!/^\d+$/.test(input) || !Number.isSafeInteger(Number(input)))) {
      setError("Enter a whole number of steps, zero or more.");
      return;
    }
    writing.current = true;
    setSaving(true);
    const next = clear ? null : Number(input);
    try {
      await storeCount(userId, date, next);
      setCount(next);
      setEditing(false);
      setError("");
    } catch {
      setError("Couldn’t save steps on this device. Try again.");
    } finally {
      writing.current = false;
      setSaving(false);
    }
  }

  const percent = Math.round(((count ?? 0) / STEP_GOAL) * 100);
  const fill = Math.min(1, (count ?? 0) / STEP_GOAL);
  return (
    <View style={[s.card, { backgroundColor: c.surface }]}>
      <Pressable accessibilityRole="button" accessibilityLabel={count === null ? "Log steps" : `Edit steps, ${fmt(count)} logged`}
        accessibilityState={{ expanded: editing, disabled: loading || saving }} disabled={loading || saving}
        onPress={() => { setDraft(count === null ? "" : String(count)); setEditing(!editing); setError(""); }}
        style={({ pressed }) => [s.summary, { opacity: pressed ? 0.75 : 1 }, pressScale(pressed, reduceMotion, 0.98)]}>
        {children}
        <Txt v="footnote" tone="ink2">Goal · {fmt(STEP_GOAL)} steps</Txt>
        <View style={s.segments}>
          {[0, 1, 2, 3, 4].map(i => (
            <View key={i} style={[s.track, { backgroundColor: c.fill }]}>
              <View style={{ height: "100%", backgroundColor: BLUE, width: `${Math.min(1, Math.max(0, fill * 5 - i)) * 100}%` }} />
            </View>
          ))}
        </View>
        <View style={s.labels}>
          <Txt v="caption" tone="ink2">{loading ? "…" : count === null ? "Log steps" : fmt(percent) + "%"}</Txt>
          <Txt v="caption" style={{ fontWeight: "600" }}>{count === null ? "＋" : fmt(count)}</Txt>
        </View>
      </Pressable>
      {editing && (
        <View style={s.form}>
          <Field label="Steps today" numeric stacked value={draft} set={setDraft} placeholder="0" />
          <Button small kind="filled" label="Save steps" busy={saving} onPress={() => save()} />
          {count !== null && <Button small kind="plain" label="Clear steps" disabled={saving} onPress={() => save(true)} />}
          <Button small kind="plain" label="Cancel" disabled={saving} onPress={() => { setEditing(false); setError(""); }} />
        </View>
      )}
      {!!error && <Txt v="footnote" live style={s.error}>{error}</Txt>}
    </View>
  );
}

const s = StyleSheet.create({
  card: { flex: 1, borderRadius: 22, minWidth: 0, alignSelf: "stretch" },
  summary: { padding: 14, gap: 9 },
  segments: { flexDirection: "row", gap: 3, marginTop: 2 },
  track: { flex: 1, height: 6, overflow: "hidden", borderRadius: 4 },
  labels: { flexDirection: "row", justifyContent: "space-between", flexWrap: "wrap", gap: 3 },
  form: { paddingHorizontal: 8, paddingBottom: 8, gap: 4 },
  error: { marginHorizontal: 12, marginBottom: 12 },
});
