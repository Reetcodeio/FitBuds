import React from "react";
import { Pressable, StyleSheet, useWindowDimensions, View } from "react-native";
import Svg, { Circle, Defs, LinearGradient, Path, RadialGradient, Rect, Stop } from "react-native-svg";
import { current, fmt, longDate, shift } from "./client";
import { useTheme } from "./theme";
import { Icon, pressScale, Txt } from "./ui";
import { TodaySteps } from "./TodaySteps";

type Props = {
  today: string;
  logged: Set<string>;
  goal: number;
  syncedActivity?: { provider: string; steps: number | null };
  food: number | null;
  nutrients: Record<"protein" | "carbs" | "fiber", number | null>;
  exercise: number;
  minutes: number;
  hidden: boolean;
  onDay: (date: string) => void;
  onExercise: () => void;
  onIdeas: () => void;
  // Shown right under the calorie card: the app's main action.
  action?: React.ReactNode;
};

function SymbolDisc({ kind }: { kind: "sun" | "steps" | "exercise" | "apple" }) {
  const colors = { sun: "#FFDBAE", apple: "#FFF0E6", steps: "#FFF0E7", exercise: "#E5F4FF" };
  const large = kind === "sun" || kind === "apple";
  return (
    <View style={[styles.disc, { backgroundColor: colors[kind], width: large ? 46 : 32, height: large ? 46 : 32 }]}>
      <Svg width={large ? 31 : 21} height={large ? 31 : 21} viewBox="0 0 32 32" accessible={false}>
        {kind === "sun" && <>
          <Circle cx="16" cy="16" r="6" fill="#FF8A39" />
          <Path d="M16 3v3m0 20v3M3 16h3m20 0h3M6.8 6.8l2 2m14.4 14.4 2 2m0-18.4-2 2M8.8 23.2l-2 2" stroke="#B95018" strokeWidth="1.9" strokeLinecap="round" />
        </>}
        {kind === "apple" && <>
          <Path d="M15.5 11C10.2 7 4 10.8 5.4 18.2c1.1 6 4.6 10.5 8.6 9.1 1.3-.5 2.1-.5 3.6 0 4.6 1.5 8.2-5.4 8.8-10 .8-6.4-5.9-9.3-10.9-6.3Z" fill="#EA5439" />
          <Path d="M16.3 10.6c.2-3.7 2.6-6.3 7.8-6.2-1.2 4.5-3.8 6.9-7.8 6.2Z" fill="#4C854E" />
          <Path d="M15.8 11.1c-.3-2.1-1-3.9-2.6-5.3" fill="none" stroke="#674328" strokeWidth="2" strokeLinecap="round" />
          <Path d="M9.4 14.2c-1.1 1.3-1.2 2.7-.8 4.2" fill="none" stroke="#FFD0AC" strokeWidth="1.8" strokeLinecap="round" />
        </>}
        {kind === "steps" && <>
          <Path d="m5 12 4-4 4.7 4.2 2-1.3 2.2 3 2.1.5c.7 2.6 2.4 4.6 5.7 5.5l1.3 2.5-2 1.5h-8L5 16Z" fill="#E98855" />
          <Path d="m4.3 17.2 11.9 8.1h9.2m-9-12-2 2m4.2-.1-1.7 1.9" stroke="#A64922" strokeWidth="1.7" strokeLinecap="round" fill="none" />
        </>}
        {kind === "exercise" && <Path d="m9 23 14-14M5 18l9 9M3.5 21.6l6.8 6.9M18 5l9 9M21.6 3.5l6.9 6.8" stroke="#2C91CD" strokeWidth="3" strokeLinecap="round" />}
      </Svg>
    </View>
  );
}

function OrangeBackdrop() {
  return (
    <View pointerEvents="none" style={StyleSheet.absoluteFill}>
      <Svg width="100%" height="100%" accessible={false}>
        <Defs>
          <LinearGradient id="today-orange" x1="0%" y1="0%" x2="100%" y2="100%">
            <Stop offset="0" stopColor="#E56A32" />
            <Stop offset="42%" stopColor="#C64B20" />
            <Stop offset="1" stopColor="#E97436" />
          </LinearGradient>
          <RadialGradient id="today-glow" cx="83%" cy="22%" rx="60%" ry="75%">
            <Stop offset="0" stopColor="#FFAE74" stopOpacity=".72" />
            <Stop offset="1" stopColor="#FFAE74" stopOpacity="0" />
          </RadialGradient>
        </Defs>
        <Rect width="100%" height="100%" fill="url(#today-orange)" />
        <Rect width="100%" height="100%" fill="url(#today-glow)" />
      </Svg>
    </View>
  );
}

const ringParts = [
  { key: "protein", label: "Protein", color: "#FFE4A3" },
  { key: "carbs", label: "Carbs", color: "#A8DDF9" },
  { key: "fiber", label: "Fiber", color: "#B9E8B3" },
] as const;

function RemainingGauge({ food, budget, nutrients, onPress }: {
  food: number | null;
  budget: number;
  nutrients: Record<"protein" | "carbs" | "fiber", number | null>;
  onPress: () => void;
}) {
  const { width, fontScale } = useWindowDimensions();
  const { reduceMotion } = useTheme();
  const remaining = budget > 0 && food !== null ? budget - food : null;
  const value = fmt(remaining === null ? food : Math.abs(remaining));
  const title = budget > 0 ? "Daily calorie goal" : "Calories logged";
  const label = remaining !== null && remaining < 0 ? "over budget" : "remaining";
  const caption = budget > 0 ? `${label} of ${fmt(budget)} kcal` : "No goal yet. Set one in More.";
  const size = Math.min(244, width - 92);
  const circumference = 2 * Math.PI * 88;
  const arc = circumference / 3 - 10;
  const nutrition = ringParts.map(({ key, label: name }) =>
    `${name} ${nutrients[key] == null ? "unknown" : `${Math.round(nutrients[key] * 10) / 10} grams`}`,
  ).join(", ");
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={`${title}, ${value}. ${caption}. ${nutrition}. Open the diary`}
      onPress={onPress} style={({ pressed }) => [styles.gaugeButton, pressed && styles.pressed, pressScale(pressed, reduceMotion, 0.98)]}>
      <View style={[styles.gauge, { width: size, height: size }]}>
        <Svg width={size} height={size} viewBox="0 0 220 220" accessible={false}>
          <Circle cx="110" cy="110" r="88" fill="none" stroke="rgba(255,255,255,.18)" strokeWidth="19" />
          {ringParts.map(({ key, color }, i) => (
            <Circle key={key} cx="110" cy="110" r="88" fill="none" stroke={color} strokeWidth="19"
              strokeDasharray={[arc, circumference - arc]} rotation={-90 + i * 120} origin="110, 110" />
          ))}
        </Svg>
        <View style={styles.reading}>
          <Txt v="caption" center style={styles.white}>{title}</Txt>
          <Txt v="hero" style={[styles.number, { fontSize: fontScale > 1.35 || width < 365 ? 34 : 46 }]}>{value}</Txt>
          <Txt v="footnote" center style={styles.white}>{caption}</Txt>
        </View>
      </View>
      <View style={styles.legend}>
        {ringParts.map(({ key, label: name, color }) => (
          <View key={key} style={styles.legendItem}>
            <View style={[styles.legendDot, { backgroundColor: color }]} />
            <Txt v="footnote" style={styles.white}>{name} {nutrients[key] == null ? "—" : `${Math.round(nutrients[key] * 10) / 10} g`}</Txt>
          </View>
        ))}
      </View>
    </Pressable>
  );
}

function TotalPill({ label, value, icon }: { label: string; value: number | null; icon: string }) {
  return (
    <View style={styles.total}>
      <View style={styles.totalIcon}><Icon name={icon} size={17} color="#FFF" weight={2.1} /></View>
      <View style={styles.grow}>
        <Txt v="caption" style={styles.white}>{label}</Txt>
        <Txt v="subhead" style={styles.totalValue}>{value === null ? "Unknown" : fmt(value) + " kcal"}</Txt>
      </View>
    </View>
  );
}

export function TodayDashboard({ today, syncedActivity, logged, goal, food, nutrients, exercise, minutes, hidden, onDay, onExercise, onIdeas, action }: Props) {
  const { c, dark, reduceMotion } = useTheme();
  const { width, fontScale } = useWindowDimensions();
  const hour = new Date().getHours();
  const greeting = hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
  const userId = current()?.user_id;
  const budget = goal > 0 ? goal + exercise : 0;
  const left = budget > 0 && food !== null ? budget - food : null;
  // Say what the ideas screen will actually offer, so the card is worth opening.
  const ideasDetail = goal <= 0
    ? "Set a daily goal to see dishes that fit it"
    : hidden || left === null || left <= 0
      ? "Dishes that suit your diet and time"
      : `Dishes that fit the ${fmt(left)} kcal left today`;
  const stack = fontScale > 1.35 || width < 330;
  const activityTitle = (kind: "steps" | "exercise", title: string) => (
    <View style={styles.activityTitle}><SymbolDisc kind={kind} /><Txt v="headline" style={styles.shrink}>{title}</Txt></View>
  );

  return (
    <View style={styles.dashboard}>
      <View style={styles.header}>
        <SymbolDisc kind="sun" />
        <View style={styles.grow}>
          <Txt v="footnote" tone="ink2">{greeting}</Txt>
          <Txt v="title2" header>Your daily diary</Txt>
        </View>
      </View>

      <View style={styles.hero}>
        <OrangeBackdrop />
        <View style={styles.week}>
          {Array.from({ length: 7 }, (_, i) => shift(today, i - 6)).map(iso => {
            const selected = iso === today;
            const weekday = new Date(iso + "T12:00:00").toLocaleDateString("en-GB", { weekday: "short" });
            return (
              <Pressable key={iso} accessibilityRole="button" accessibilityState={{ selected }}
                accessibilityLabel={longDate(iso) + (logged.has(iso) ? ", food logged" : "")}
                onPress={() => onDay(iso)}
                style={({ pressed }) => [styles.dayHit, selected && styles.selectedHit, pressed && styles.pressed, pressScale(pressed, reduceMotion, 0.95)]}>
                <View style={[styles.dayPill, selected && styles.selectedDay]}>
                  <Txt v="caption" max={1.3} style={{ fontWeight: selected ? "600" : "500", color: selected ? "#32251E" : "#FFF" }}>{selected ? "Today" : weekday.slice(0, 2)}</Txt>
                  {logged.has(iso) && <View style={[styles.dot, { backgroundColor: selected ? "#BE4819" : "#FFF" }]} />}
                </View>
              </Pressable>
            );
          })}
        </View>
        <Txt v="caption" center style={styles.white}>{new Date(today + "T12:00:00").toLocaleDateString("en-GB", { day: "numeric", month: "short" })}</Txt>
        {hidden ? (
          <View style={styles.privacy}>
            <Icon name="diary" size={30} color="#FFF" />
            <Txt v="title2" center style={styles.white}>Numbers are hidden</Txt>
            <Txt v="footnote" center style={styles.white}>You can keep logging in your diary.</Txt>
          </View>
        ) : <>
          <RemainingGauge food={food} budget={budget} nutrients={nutrients} onPress={() => onDay(today)} />
          <View style={[styles.totals, stack && styles.column]}>
            <TotalPill label="Food" value={food} icon="grain" />
            <TotalPill label="Exercise" value={exercise} icon="flame" />
          </View>
        </>}
      </View>

      {action}

      <Pressable accessibilityRole="button" accessibilityLabel={`Meal ideas. ${ideasDetail}`}
        onPress={onIdeas} style={({ pressed }) => [styles.habit, { backgroundColor: c.surface }, pressed && styles.pressed, pressScale(pressed, reduceMotion, 0.98)]}>
        <SymbolDisc kind="apple" />
        <View style={styles.grow}>
          <Txt v="headline">Meal ideas</Txt>
          <Txt v="footnote" tone="ink2">{ideasDetail}</Txt>
        </View>
        <View style={[styles.start, { backgroundColor: c.ink }]}><Txt v="subhead" style={[styles.startText, { color: c.bg }]}>See ideas</Txt></View>
      </Pressable>

      <View style={[styles.activities, stack && styles.column]}>
        {syncedActivity && syncedActivity.provider !== "manual" ? <View style={styles.activity}>
          {activityTitle("steps","Steps")}<Txt v="headline">{syncedActivity.steps == null ? "—" : fmt(syncedActivity.steps)}</Txt>
          <Txt v="footnote" tone="ink2">{({apple:"Apple Health",android:"Health Connect",fitbit:"Fitbit"} as Record<string,string>)[syncedActivity.provider]}</Txt>
        </View> : userId && <TodaySteps key={userId + today} userId={userId} date={today}>{activityTitle("steps", "Steps")}</TodaySteps>}
        <View style={[styles.activity, { backgroundColor: c.surface }]}>
          {activityTitle("exercise", "Exercise")}
          <View style={styles.exerciseDetail}>
            {!hidden && <Txt v="footnote" style={{ color: c.accentInk }}>{fmt(exercise)} kcal</Txt>}
            <Txt v="footnote" tone="ink2">{fmt(minutes)} min</Txt>
          </View>
          <Pressable accessibilityRole="button" accessibilityLabel="Add exercise" onPress={onExercise}
            style={({ pressed }) => [styles.addExercise, { backgroundColor: dark ? c.fill : "#F3F4F4" }, pressed && styles.pressed, pressScale(pressed, reduceMotion)]}>
            <Icon name="plus" size={16} /><Txt v="footnote" style={styles.addExerciseText}>Add exercise</Txt>
          </Pressable>
        </View>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  dashboard: { gap: 15 },
  header: { flexDirection: "row", alignItems: "center", gap: 12, paddingVertical: 8 },
  disc: { borderRadius: 25, alignItems: "center", justifyContent: "center" },
  grow: { flex: 1, minWidth: 0 },
  shrink: { flexShrink: 1 },
  hero: { borderRadius: 25, overflow: "hidden", backgroundColor: "#C44D25", padding: 12, gap: 3 },
  pressed: { opacity: .76 },
  week: { flexDirection: "row", alignItems: "center", gap: 2 },
  dayHit: { flex: 1, minHeight: 44, justifyContent: "center" },
  selectedHit: { flex: 1.6 },
  dayPill: { minHeight: 35, borderRadius: 24, alignItems: "center", justifyContent: "center", backgroundColor: "rgba(116,40,12,.34)" },
  selectedDay: { backgroundColor: "#FFFDF8" },
  dot: { position: "absolute", width: 3, height: 3, borderRadius: 2, bottom: 4 },
  white: { color: "#FFFCFA" },
  gaugeButton: { alignItems: "center", paddingVertical: 2 },
  gauge: { alignItems: "center", justifyContent: "center" },
  reading: { position: "absolute", left: 31, right: 31, alignItems: "center" },
  legend: { flexDirection: "row", flexWrap: "wrap", justifyContent: "center", gap: 10, marginTop: 2 },
  legendItem: { flexDirection: "row", alignItems: "center", gap: 4 },
  legendDot: { width: 9, height: 9, borderRadius: 5 },
  number: { lineHeight: 53, fontWeight: "600", letterSpacing: -1.8, color: "#FFFDFB", fontVariant: ["tabular-nums"] },
  totals: { flexDirection: "row", gap: 8, marginTop: 6 },
  total: { flex: 1, flexDirection: "row", alignItems: "center", gap: 8, padding: 9, borderRadius: 16, backgroundColor: "rgba(120,44,15,.30)" },
  totalIcon: { width: 29, height: 29, borderRadius: 15, alignItems: "center", justifyContent: "center", backgroundColor: "rgba(255,255,255,.20)" },
  totalValue: { fontWeight: "600", color: "#FFFFFF" },
  privacy: { alignItems: "center", justifyContent: "center", gap: 6, paddingVertical: 28 },
  habit: { flexDirection: "row", alignItems: "center", gap: 10, padding: 13, borderRadius: 21 },
  // Primary actions are ink pills, matching the rest of the app; coral stays the one accent.
  start: { borderRadius: 24, paddingHorizontal: 16, minHeight: 40, justifyContent: "center" },
  startText: { fontWeight: "600" },
  activities: { flexDirection: "row", gap: 10, alignItems: "flex-start" },
  activity: { flex: 1, minWidth: 0, borderRadius: 22, padding: 14, gap: 9 },
  activityTitle: { flexDirection: "row", alignItems: "center", gap: 7, marginBottom: 5 },
  exerciseDetail: { flexDirection: "row", justifyContent: "space-between", flexWrap: "wrap", gap: 4 },
  addExercise: { minHeight: 44, borderRadius: 22, flexDirection: "row", justifyContent: "center", alignItems: "center", gap: 4 },
  addExerciseText: { fontWeight: "500" },
  column: { flexDirection: "column", alignItems: "stretch" },
});
