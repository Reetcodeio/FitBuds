import React from "react";
import { Pressable, StyleSheet, useWindowDimensions, View } from "react-native";
import Svg, { Circle } from "react-native-svg";
import { fmt, Profile } from "../client";
import { useTheme } from "../theme";
import { Icon, Txt } from "../ui";
import { TodaySteps } from "../TodaySteps";

export type Entry = {
  id: string;
  food_id: string;
  name: string;
  meal: string;
  grams: number;
  nutrients: Record<string, number | null>;
};
export type Diary = {
  entries: Entry[];
  totals: Record<string, number | null>;
  exercise_kcal: number;
  exercise: { id: string; name: string; minutes: number; kcal: number }[];
  water_ml: number;
};
export type Action =
  | "search"
  | "barcode"
  | "quick"
  | "scan"
  | "goals"
  | "exercise"
  | "ideas"
  | "library";
const amber = "#FFC187";
const graphite = "#202720";

export function Tap({
  label,
  icon,
  onPress,
  primary = false,
  disabled = false,
}: {
  label: string;
  icon?: string;
  onPress: () => void;
  primary?: boolean;
  disabled?: boolean;
}) {
  const { c } = useTheme();
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      disabled={disabled}
      accessibilityState={{ disabled }}
      onPress={onPress}
      style={({ pressed }) => [
        s.tap,
        {
          backgroundColor: primary ? amber : c.surface,
          opacity: disabled ? 0.5 : pressed ? 0.78 : 1,
        },
      ]}
    >
      {icon && (
        <Icon name={icon} size={18} color={primary ? graphite : c.ink} />
      )}
      <Txt
        v="headline"
        style={{ color: primary ? graphite : c.ink, flexShrink: 1 }}
      >
        {label}
      </Txt>
    </Pressable>
  );
}

function Meter({ fraction }: { fraction: number | null }) {
  const length = 2 * Math.PI * 37;
  return (
    <Svg accessible={false} width={91} height={91} viewBox="0 0 90 90">
      <Circle
        cx={45}
        cy={45}
        r={37}
        stroke="#555E50"
        strokeWidth={6}
        fill="none"
      />
      {fraction != null && fraction > 0 && (
        <Circle
          cx={45}
          cy={45}
          r={37}
          stroke={amber}
          fill="none"
          strokeWidth={6}
          strokeLinecap="round"
          strokeDasharray={length}
          strokeDashoffset={length * (1 - Math.min(1, fraction))}
          transform="rotate(-90 45 45)"
        />
      )}
      <Circle
        cx={45}
        cy={45}
        r={23}
        stroke="#64705E"
        strokeWidth={1}
        fill="none"
      />
      <Circle cx={45} cy={45} r={4} fill={amber} />
    </Svg>
  );
}

export function Overview({
  d,
  p,
  date,
  uid,
  action,
  water,
  busy,
}: {
  d: Diary;
  p: Profile;
  date: string;
  uid: string;
  action: (a: Action) => void;
  water: () => void;
  busy: boolean;
}) {
  const { c } = useTheme();
  const { width, fontScale } = useWindowDimensions();
  const narrow = width < 360 || fontScale > 1.35;
  const goal = Number(p.targets?.kcal) || 0;
  const food = d.entries.length ? d.totals.kcal : 0;
  const budget = goal ? goal + d.exercise_kcal : 0;
  const left = budget && food != null ? budget - food : null;
  const hide = p.hide_numbers;
  return (
    <View style={{ gap: 16 }}>
      <View style={s.hero}>
        <View style={s.heroHead}>
          <View style={{ flex: 1 }}>
            <Txt v="subhead" style={s.subtle}>
              {hide ? "Meal diary" : goal ? "Calorie budget" : "Food energy"}
            </Txt>
            <Txt v="hero" header style={s.figure}>
              {hide
                ? String(d.entries.length)
                : fmt(goal ? (left == null ? null : Math.abs(left)) : food)}
            </Txt>
            <Txt v="body" style={s.light}>
              {hide
                ? d.entries.length === 1
                  ? "entry logged"
                  : "entries logged"
                : !goal
                  ? "kcal logged"
                  : left == null
                    ? "remaining unavailable"
                    : left < 0
                      ? "kcal over budget"
                      : "kcal remaining"}
            </Txt>
          </View>
          {!narrow && (
            <Meter
              fraction={hide || !goal || food == null ? null : food / budget}
            />
          )}
        </View>
        {!hide && (
          <View style={s.legend}>
            <View>
              <Txt v="caption" style={s.subtle}>
                {goal ? "Food" : "Meals logged"}
              </Txt>
              <Txt v="headline" style={s.light}>
                {goal
                  ? fmt(food) + " kcal"
                  : new Set(d.entries.map((e) => e.meal)).size}
              </Txt>
            </View>
            <View>
              <Txt v="caption" style={s.subtle}>
                Exercise
              </Txt>
              <Txt v="headline" style={s.light}>
                {fmt(d.exercise_kcal)} kcal
              </Txt>
            </View>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel={goal ? "Edit daily goal" : "Set daily goal"}
              onPress={() => action("goals")}
              style={s.goal}
            >
              <Txt v="caption" style={s.subtle}>
                Daily goal
              </Txt>
              <Txt v="headline" style={{ color: amber }}>
                {goal ? fmt(goal) + " kcal" : "Set goal ↗"}
              </Txt>
            </Pressable>
          </View>
        )}
      </View>
      <View style={[s.row, narrow && s.stack]}>
        <Tap
          primary
          icon="plus"
          label="Log food"
          onPress={() => action("search")}
        />
        <Tap
          icon="barcode"
          label="Scan barcode"
          onPress={() => action("barcode")}
        />
      </View>
      {!hide && (
        <View style={[s.card, { backgroundColor: c.surface }]}>
          <Txt v="headline" header>
            Macronutrients
          </Txt>
          <View style={[s.row, narrow && s.stack]}>
            {(["protein", "carbs", "fat"] as const).map((key, i) => {
              const n = d.entries.length ? d.totals[key] : 0,
                target = p.targets?.[key];
              const color = ["#BD693A", "#748957", "#9782AD"][i];
              return (
                <View key={key} style={{ flex: 1, gap: 5 }}>
                  <View
                    style={{
                      flexDirection: "row",
                      alignItems: "center",
                      gap: 5,
                    }}
                  >
                    <View
                      style={{
                        width: 7,
                        height: 7,
                        borderRadius: 4,
                        backgroundColor: color,
                      }}
                    />
                    <Txt v="footnote" tone="ink2">
                      {["Protein", "Carbs", "Fat"][i]}
                    </Txt>
                  </View>
                  <Txt v="headline">
                    {n == null ? "Unknown" : fmt(n) + " g"}
                    {target != null ? " / " + fmt(target) + " g" : ""}
                  </Txt>
                  {!!target && n != null && (
                    <View
                      style={{
                        height: 4,
                        backgroundColor: c.fill,
                        borderRadius: 4,
                        overflow: "hidden",
                      }}
                    >
                      <View
                        style={{
                          width: `${Math.min(100, (n / target) * 100)}%`,
                          height: 4,
                          backgroundColor: color,
                        }}
                      />
                    </View>
                  )}
                </View>
              );
            })}
          </View>
        </View>
      )}
      <Txt header v="title2">
        Activity
      </Txt>
      <View style={[s.row, narrow && s.stack]}>
        <TodaySteps key={uid + date} userId={uid} date={date}>
          <Txt v="headline">Steps</Txt>
        </TodaySteps>
        <View style={[s.card, { flex: 1, backgroundColor: c.surface }]}>
          <Txt v="headline">Exercise</Txt>
          <Txt v="title2">
            {fmt(d.exercise.reduce((sum, e) => sum + e.minutes, 0))} min
          </Txt>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Log exercise"
            onPress={() => action("exercise")}
            style={s.hit}
          >
            <Txt v="subhead" tone="accent">
              Add exercise
            </Txt>
          </Pressable>
        </View>
      </View>
      <View style={[s.water, { backgroundColor: c.surface }]}>
        <View>
          <Txt v="headline">Water</Txt>
          <Txt v="subhead" tone="ink2">
            {fmt(d.water_ml)} ml logged
          </Txt>
        </View>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Add 250 ml of water"
          disabled={busy || d.water_ml > 9750}
          onPress={water}
          style={s.hit}
        >
          <Txt v="subhead" tone="accent">
            + 250 ml
          </Txt>
        </Pressable>
      </View>
      <View style={[s.row, narrow && s.stack]}>
        <Tap icon="bolt" label="Quick add" onPress={() => action("quick")} />
        <Tap icon="ideas" label="Meal ideas" onPress={() => action("ideas")} />
      </View>
      <Tap
        icon="search"
        label="Browse food library"
        onPress={() => action("library")}
      />
    </View>
  );
}

const s = StyleSheet.create({
  hero: { backgroundColor: graphite, borderRadius: 24, padding: 23, gap: 20 },
  heroHead: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 12,
  },
  figure: {
    color: "#FAF6E8",
    fontFamily: "InterSemi",
    letterSpacing: -2,
    marginVertical: 4,
  },
  light: { color: "#FAF6E8" },
  subtle: { color: "#CFD4C5" },
  legend: {
    borderTopWidth: 1,
    borderColor: "#495147",
    paddingTop: 14,
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 12,
  },
  goal: { minHeight: 44, justifyContent: "center" },
  row: { flexDirection: "row", gap: 10, alignItems: "stretch" },
  stack: { flexDirection: "column" },
  tap: {
    flexGrow: 1,
    minHeight: 51,
    borderRadius: 15,
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
    gap: 8,
    padding: 10,
  },
  card: { borderRadius: 20, padding: 16, gap: 10, minWidth: 0 },
  water: {
    borderRadius: 18,
    paddingHorizontal: 16,
    paddingVertical: 12,
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  hit: { minHeight: 44, justifyContent: "center", paddingHorizontal: 4 },
});
