/* The premium layer: cards, rings, the week strip, chips and the scanner's viewfinder.
   Built only on React Native and react-native-svg, so no native module is added. */
import React, { useEffect, useRef, useState } from "react";
import {
  ActivityIndicator,
  Animated,
  Easing,
  Platform,
  Pressable,
  ScrollView,
  StyleProp,
  Text,
  TextInput,
  useWindowDimensions,
  View,
  ViewStyle,
} from "react-native";
import Svg, { Circle, Line, Path } from "react-native-svg";
import { day, fmt, num, shift } from "./client";
import { Icon, lift, pressScale, Txt } from "./ui";
import { fonts, radius, space, useTheme } from "./theme";

const native = Platform.OS !== "web";
const continuous = { borderCurve: "continuous" } as ViewStyle;

/* Colour emoji stand in for food photos and 3D icons, as in the reference. They are
   decoration: screen readers skip them and read the label around them. */
export function Emoji({ e, size = 20 }: { e: string; size?: number }) {
  return (
    <Text
      accessible={false}
      importantForAccessibility="no"
      allowFontScaling={false}
      style={{ fontSize: size, lineHeight: Math.round(size * 1.2), textAlign: "center" }}
    >
      {e}
    </Text>
  );
}
export const MACRO_EMOJI: Record<string, string> = { carbs: "🍚", protein: "🍗", fat: "🧈" };
export function mealEmoji(meal: string) {
  const m = meal.toLowerCase();
  return m.includes("break") ? "🍳" : m.includes("lunch") ? "🍛" : m.includes("dinner") ? "🍲" : "🥟";
}

/* Blend two #RRGGBB colours; t = 0 gives a, 1 gives b. */
function mix(a: string, b: string, t: number) {
  const n = (h: string, i: number) => parseInt(h.slice(1 + i * 2, 3 + i * 2), 16);
  const k = Math.min(1, Math.max(0, t));
  return (
    "#" +
    [0, 1, 2]
      .map((i) => Math.round(n(a, i) + (n(b, i) - n(a, i)) * k).toString(16).padStart(2, "0"))
      .join("")
  );
}

/* A small outlined pill label, like "Daily calorie goal" and "Carbs" in the reference. */
export function Tag({ children }: { children: string }) {
  const { c } = useTheme();
  return (
    <View
      style={{
        borderWidth: 1,
        borderColor: c.separator,
        borderRadius: radius.pill,
        paddingHorizontal: 12,
        paddingVertical: 4,
        backgroundColor: c.surface,
      }}
    >
      <Txt v="footnote" max={1.3}>
        {children}
      </Txt>
    </View>
  );
}

export function Card({
  children,
  style,
  onPress,
  label,
}: {
  children: React.ReactNode;
  style?: StyleProp<ViewStyle>;
  onPress?: () => void;
  label?: string;
}) {
  const { c, dark, reduceMotion } = useTheme();
  const base: StyleProp<ViewStyle> = [
    { backgroundColor: c.surface, borderRadius: radius.section, padding: space.lg },
    continuous,
    lift(dark),
    style,
  ];
  if (!onPress) return <View style={base}>{children}</View>;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      onPress={onPress}
      style={({ pressed }) => [base, { opacity: pressed ? 0.75 : 1 }, pressScale(pressed, reduceMotion, 0.98)]}
    >
      {children}
    </Pressable>
  );
}

/* A progress ring with something in the middle. */
export function Ring({
  value,
  goal,
  size = 120,
  stroke = 12,
  color,
  children,
}: {
  value: number | null;
  goal: number;
  size?: number;
  stroke?: number;
  color?: string;
  children?: React.ReactNode;
}) {
  const { c, reduceMotion } = useTheme();
  const r = (size - stroke) / 2,
    C = 2 * Math.PI * r;
  const f = value == null || !goal ? 0 : Math.min(1, Math.max(0, value / goal));
  const anim = useRef(new Animated.Value(f)).current;
  useEffect(() => {
    if (reduceMotion) anim.setValue(f);
    else
      Animated.timing(anim, {
        toValue: f,
        duration: 700,
        easing: Easing.out(Easing.cubic),
        useNativeDriver: false,
      }).start();
  }, [f, reduceMotion, anim]);
  const offset = anim.interpolate({ inputRange: [0, 1], outputRange: [C, 0] });
  const over = value != null && goal > 0 && value > goal;
  return (
    <View style={{ width: size, height: size, alignItems: "center", justifyContent: "center" }}>
      <Svg width={size} height={size} style={{ position: "absolute" }} accessible={false}>
        <Circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke={c.fill} strokeWidth={stroke} />
        <AnimatedCircle
          cx={size / 2}
          cy={size / 2}
          r={r}
          fill="none"
          stroke={over ? c.ink : color || c.accent}
          strokeWidth={stroke}
          strokeLinecap="round"
          strokeDasharray={[C, C]}
          strokeDashoffset={offset as unknown as number}
          transform={`rotate(-90 ${size / 2} ${size / 2})`}
        />
      </Svg>
      {children}
    </View>
  );
}
const AnimatedCircle = Animated.createAnimatedComponent(Circle);

/* The calories-left card: a big number and a ring, then Goal, Food and Exercise. */
export function CalorieCard({
  goal,
  food,
  exercise,
  hidden,
  onPress,
}: {
  goal: number;
  food: number | null;
  exercise: number;
  hidden: boolean;
  onPress?: () => void;
}) {
  const { c } = useTheme();
  const { fontScale } = useWindowDimensions();
  const budget = goal + exercise;
  const left = food == null ? null : budget - food;
  if (hidden)
    return (
      <Card onPress={onPress} label="Today’s diary">
        <Txt v="title2">Numbers are hidden</Txt>
        <Txt tone="ink2">Your meals are still logged. Turn numbers back on in More.</Txt>
      </Card>
    );
  const stacked = fontScale > 1.4;
  return (
    <Card
      onPress={onPress}
      label={`${left != null && left < 0 ? "Over by" : "Calories left"} ${fmt(left == null ? null : Math.abs(left))}. Goal ${fmt(goal)}, food ${fmt(food)}, exercise ${fmt(exercise)}`}
      style={{ gap: space.lg }}
    >
      <View style={{ flexDirection: stacked ? "column" : "row", alignItems: stacked ? "flex-start" : "center", gap: space.lg }}>
        <View style={{ flex: stacked ? undefined : 1, gap: 2 }}>
          <Txt v="hero" max={1.2} lines={1} style={{ fontVariant: ["tabular-nums"] }}>
            {fmt(left == null ? null : Math.abs(left))}
          </Txt>
          <Txt v="subhead" tone="ink2">
            {left != null && left < 0 ? "Calories over" : "Calories left"}
          </Txt>
        </View>
        <Ring value={food} goal={budget} size={112} stroke={11}>
          <Icon name="flame" size={30} color={c.accentInk} weight={2} />
        </Ring>
      </View>
      <View style={{ flexDirection: "row", justifyContent: "space-between", gap: space.sm }}>
        {(
          [
            ["Goal", goal],
            ["Food", food],
            ["Exercise", exercise],
          ] as const
        ).map(([l, v]) => (
          <View key={l} style={{ flex: 1, gap: 1 }}>
            <Txt v="caption" tone="ink2" max={1.3}>
              {l}
            </Txt>
            <Txt v="headline" max={1.3} style={{ fontVariant: ["tabular-nums"] }}>
              {fmt(v)}
            </Txt>
          </View>
        ))}
      </View>
    </Card>
  );
}

/* Three cards, as in the reference: a thin ring around the macro's emoji, grams
   eaten in a regular-weight number, the goal in grey and an outlined label. */
export function MacroCards({
  totals,
  goals,
  hidden,
}: {
  totals: Record<string, number | null>;
  goals: Record<string, number> | null;
  hidden: boolean;
}) {
  const { c } = useTheme();
  const { fontScale } = useWindowDimensions();
  if (hidden) return null;
  return (
    <View style={{ flexDirection: fontScale > 1.4 ? "column" : "row", gap: space.sm }}>
      {(
        [
          ["carbs", "Carbs", c.accentInk],
          ["protein", "Protein", c.ink],
          ["fat", "Fat", c.ink],
        ] as const
      ).map(([k, l, color]) => {
        const v = totals[k] ?? null,
          g = goals?.[k] || 0;
        return (
          <Card key={k} style={{ flex: 1, paddingVertical: space.lg, paddingHorizontal: space.sm, gap: 10, alignItems: "center" }}>
            <View
              accessible
              accessibilityLabel={`${l}: ${num(v)}${g ? " of " + num(g) : ""} grams`}
              style={{ alignItems: "center", gap: 4 }}
            >
              <Ring value={v} goal={g} size={62} stroke={3} color={color}>
                <View
                  style={{
                    width: 50,
                    height: 50,
                    borderRadius: 25,
                    backgroundColor: c.bg,
                    alignItems: "center",
                    justifyContent: "center",
                  }}
                >
                  <Emoji e={MACRO_EMOJI[k]} size={24} />
                </View>
              </Ring>
              <Txt v="title2" max={1.3} style={{ marginTop: 6, fontVariant: ["tabular-nums"] }}>
                {num(v)}
              </Txt>
              <Txt v="caption" tone="ink2" max={1.3}>
                {g ? `of ${num(g)} g` : "grams"}
              </Txt>
            </View>
            <Tag>{l}</Tag>
          </Card>
        );
      })}
    </View>
  );
}

/* The reference's gauge: a semicircle of long ticks that warm from pale peach to
   coral as the day fills, grey beyond, with a thin coral arc inside. The ticks count
   up when the number changes; Reduce Motion shows the end state at once. */
export function Gauge({
  value,
  goal,
  children,
}: {
  value: number | null;
  goal: number;
  children?: React.ReactNode;
}) {
  const { c, dark, reduceMotion } = useTheme();
  const { width } = useWindowDimensions();
  const W = Math.min(310, width - 72);
  const N = 56;
  const f = value == null || !goal ? 0 : Math.min(1, Math.max(0, value / goal));
  const over = value != null && goal > 0 && value > goal;
  const target = Math.round(N * f);
  const [shown, setShown] = useState(reduceMotion ? target : 0);
  useEffect(() => {
    if (reduceMotion) {
      setShown(target);
      return;
    }
    const id = setInterval(() => {
      setShown((k) => {
        const next = k < target ? k + 1 : k > target ? k - 1 : k;
        if (next === target) clearInterval(id);
        return next;
      });
    }, 12);
    return () => clearInterval(id);
  }, [target, reduceMotion]);
  const cx = W / 2,
    cy = W / 2 + 2,
    r2 = W / 2 - 2,
    r1 = r2 - Math.max(26, W * 0.15),
    ri = r1 - 12;
  const pale = dark ? "#5A2D1F" : "#FDDBC1",
    warm = dark ? "#C2593A" : "#FAB47F",
    end = over ? c.ink : c.accent,
    off = dark ? "#34302E" : "#E8E8EA";
  const tone = (i: number) => {
    const t = shown <= 1 ? 1 : i / (shown - 1);
    return over ? mix(dark ? "#6E6A67" : "#BDBDC1", end, t) : t < 0.55 ? mix(pale, warm, t / 0.55) : mix(warm, end, (t - 0.55) / 0.45);
  };
  const phi = (shown / N) * Math.PI;
  const at = (a: number, r: number) => `${cx + r * Math.cos(a)} ${cy - r * Math.sin(a)}`;
  return (
    <View style={{ width: W, height: W / 2 + 30, alignItems: "center" }}>
      <Svg width={W} height={W / 2 + 6} accessible={false}>
        {[...Array(N).keys()].map((i) => {
          const a = Math.PI - (i / (N - 1)) * Math.PI;
          const on = i < shown;
          return (
            <Line
              key={i}
              x1={cx + r1 * Math.cos(a)}
              y1={cy - r1 * Math.sin(a)}
              x2={cx + r2 * Math.cos(a)}
              y2={cy - r2 * Math.sin(a)}
              stroke={on ? tone(i) : off}
              strokeWidth={3.2}
              strokeLinecap="round"
            />
          );
        })}
        <Path d={`M ${at(Math.PI, ri)} A ${ri} ${ri} 0 0 1 ${at(0, ri)}`} stroke={c.separator} strokeWidth={1} fill="none" />
        {shown > 0 && (
          <Path
            d={`M ${at(Math.PI, ri)} A ${ri} ${ri} 0 0 1 ${at(Math.PI - phi, ri)}`}
            stroke={end}
            strokeWidth={1.6}
            strokeLinecap="round"
            fill="none"
          />
        )}
      </Svg>
      <View style={{ position: "absolute", bottom: 0, alignItems: "center", gap: 0 }}>{children}</View>
    </View>
  );
}

/* The day's hero card: the goal label, the gauge with calories left, then the
   MyFitnessPal sum — goal, food and exercise — in one quiet row. */
export function HeroCard({
  goal,
  food,
  exercise,
  hidden,
  onPress,
}: {
  goal: number;
  food: number | null;
  exercise: number;
  hidden: boolean;
  week?: React.ReactNode;
  onPress?: () => void;
}) {
  const { c } = useTheme();
  const { fontScale, width } = useWindowDimensions();
  const budget = goal + exercise;
  const left = food == null ? null : budget - food;
  // The number shrinks with the gauge so it stays inside the arc on narrow phones.
  const big = Math.min(52, Math.round(Math.min(310, width - 72) * 0.17));
  return (
    <Card style={{ gap: space.lg, paddingHorizontal: space.md, paddingTop: space.lg }}>
      {hidden ? (
        <View style={{ gap: 4, paddingHorizontal: space.sm }}>
          <Txt v="title2">Numbers are hidden</Txt>
          <Txt tone="ink2">Your meals are still logged. Turn numbers back on in More.</Txt>
        </View>
      ) : (
        <>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={`${left != null && left < 0 ? "Over by" : "Calories left"} ${fmt(left == null ? null : Math.abs(left))} of ${fmt(budget)}. Open the diary`}
            onPress={onPress}
            style={({ pressed }) => ({ alignItems: "center", gap: space.md, opacity: pressed ? 0.75 : 1 })}
          >
            <Tag>Daily calorie goal</Tag>
            <Gauge value={food} goal={budget}>
              <View
                style={{
                  width: 36,
                  height: 36,
                  borderRadius: 18,
                  borderWidth: 1,
                  borderColor: c.separator,
                  alignItems: "center",
                  justifyContent: "center",
                  marginBottom: 2,
                }}
              >
                <Emoji e="🔥" size={17} />
              </View>
              <Txt v="hero" max={1.2} lines={1} style={{ fontSize: big, lineHeight: Math.round(big * 1.12), fontVariant: ["tabular-nums"] }}>
                {fmt(left == null ? null : Math.abs(left))}
              </Txt>
              <Txt v="footnote" tone="ink2" max={1.3}>
                {left != null && left < 0 ? "over" : "left"} of {fmt(budget)} kcal
              </Txt>
            </Gauge>
          </Pressable>
          <View
            style={{
              flexDirection: fontScale > 1.4 ? "column" : "row",
              borderTopWidth: 1,
              borderColor: c.separator,
              paddingTop: space.md,
            }}
          >
            {(
              [
                ["Goal", goal, ""],
                ["Food", food, "−"],
                ["Exercise", exercise, "+"],
              ] as const
            ).map(([l, v, op]) => (
              <View key={l} style={{ flex: 1, flexDirection: "row", alignItems: "center", gap: 6, paddingHorizontal: space.sm }}>
                {!!op && (
                  <Txt v="subhead" tone="ink3" style={{ marginRight: 2 }}>
                    {op}
                  </Txt>
                )}
                <View style={{ flexShrink: 1 }}>
                  <Txt v="caption" tone="ink2" max={1.3}>
                    {l}
                  </Txt>
                  <Txt v="headline" max={1.3} style={{ fontVariant: ["tabular-nums"] }}>
                    {fmt(v)}
                  </Txt>
                </View>
              </View>
            ))}
          </View>
        </>
      )}
    </Card>
  );
}

/* The date in a pill, top left of Today. */
export function DatePill({ iso, onPress }: { iso: string; onPress?: () => void }) {
  const { c, dark } = useTheme();
  const d = new Date(iso + "T12:00:00");
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={"Diary for " + d.toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" })}
      onPress={onPress}
      style={({ pressed }) => [
        {
          flexDirection: "row",
          alignItems: "center",
          gap: space.sm,
          backgroundColor: c.surface,
          borderRadius: radius.pill,
          paddingVertical: 6,
          paddingLeft: 6,
          paddingRight: 16,
          opacity: pressed ? 0.7 : 1,
          alignSelf: "flex-start",
        },
        lift(dark),
      ]}
    >
      <View
        style={{
          width: 36,
          height: 36,
          borderRadius: 18,
          borderWidth: 1,
          borderColor: c.separator,
          alignItems: "center",
          justifyContent: "center",
        }}
      >
        <Icon name="calendar" size={18} color={c.ink} />
      </View>
      <View>
        <Txt v="subhead" style={{ fontWeight: "500" }} max={1.3}>
          {d.toLocaleDateString("en-GB", { weekday: "long" })}
        </Txt>
        <Txt v="caption" tone="ink2" max={1.3}>
          {d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" })}
        </Txt>
      </View>
    </Pressable>
  );
}

/* A meal on Today, after the reference: name and what's in it, a coral link to add
   food, emoji macro chips, and a peach tile on the right with the meal's energy. */
export function MealCard({
  title,
  items,
  kcal,
  macros,
  hidden,
  onPress,
  onAdd,
}: {
  title: string;
  items: string[];
  kcal: number | null;
  macros: Record<string, number>;
  hidden: boolean;
  onPress: () => void;
  onAdd: () => void;
}) {
  const { c } = useTheme();
  const { fontScale } = useWindowDimensions();
  const chip = (k: string, v: number) => (
    <View
      key={k}
      style={{
        flexDirection: "row",
        alignItems: "center",
        gap: 4,
        borderWidth: 1,
        borderColor: c.separator,
        borderRadius: radius.pill,
        paddingLeft: 4,
        paddingRight: 9,
        paddingVertical: 2,
      }}
    >
      <Emoji e={MACRO_EMOJI[k]} size={13} />
      <Txt v="caption" tone="ink2" style={{ fontVariant: ["tabular-nums"] }}>
        {Math.round(v)} g
      </Txt>
    </View>
  );
  const tile = fontScale <= 1.4;
  return (
    <Card style={{ padding: 0 }}>
      <View style={[{ flexDirection: "row", borderRadius: radius.section, overflow: "hidden" }, continuous]}>
        <View style={{ flex: 1, padding: space.lg, paddingRight: space.md, gap: 4 }}>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={`${title}, ${items.length ? items.join(", ") : "nothing logged"}${hidden || !items.length ? "" : ", " + fmt(kcal) + " kcal"}. Open the diary`}
            onPress={onPress}
            style={({ pressed }) => ({ gap: 2, opacity: pressed ? 0.6 : 1 })}
          >
            <Txt v="headline">{title}</Txt>
            <Txt v="subhead" tone="ink2" lines={2}>
              {items.length ? items.join(", ") : "Nothing logged yet"}
            </Txt>
          </Pressable>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={"Add food to " + title}
            onPress={onAdd}
            hitSlop={10}
            style={({ pressed }) => ({ alignSelf: "flex-start", minHeight: 32, justifyContent: "center", opacity: pressed ? 0.5 : 1 })}
          >
            <Txt v="subhead" tone="accent" style={{ textDecorationLine: "underline" }}>
              Add food
            </Txt>
          </Pressable>
          {!hidden && items.length > 0 && (
            <View
              accessible
              accessibilityLabel={`Carbs ${Math.round(macros.carbs || 0)} grams, protein ${Math.round(macros.protein || 0)} grams, fat ${Math.round(macros.fat || 0)} grams`}
              style={{ flexDirection: "row", gap: 6, flexWrap: "wrap" }}
            >
              {chip("carbs", macros.carbs || 0)}
              {chip("protein", macros.protein || 0)}
              {chip("fat", macros.fat || 0)}
            </View>
          )}
        </View>
        {tile && (
          <View
            accessible={false}
            importantForAccessibility="no-hide-descendants"
            style={{ width: 104, backgroundColor: c.accentSoft, alignItems: "center", justifyContent: "center", paddingVertical: space.lg }}
          >
            <Emoji e={mealEmoji(title)} size={42} />
            {!hidden && items.length > 0 && (
              <View
                style={{
                  position: "absolute",
                  bottom: 10,
                  backgroundColor: "rgba(17,17,17,0.78)",
                  borderRadius: radius.pill,
                  paddingHorizontal: 10,
                  paddingVertical: 3,
                }}
              >
                <Txt v="caption" style={{ color: "#FFFFFF", fontWeight: "500", fontVariant: ["tabular-nums"] }}>
                  {fmt(kcal)} kcal
                </Txt>
              </View>
            )}
          </View>
        )}
      </View>
    </Card>
  );
}

/* The scanner's call to action: a white card with a coral lens badge. */
export function ScanCTA({ onPress }: { onPress: () => void }) {
  const { c } = useTheme();
  return (
    <Card onPress={onPress} label="Scan a meal. Point the camera at one dish." style={{ flexDirection: "row", alignItems: "center", gap: space.md }}>
      <View
        style={{
          width: 52,
          height: 52,
          borderRadius: 26,
          backgroundColor: c.accent,
          alignItems: "center",
          justifyContent: "center",
        }}
      >
        <Icon name="scan" size={26} color={c.onAccent} weight={2.1} />
      </View>
      <View style={{ flex: 1, gap: 2 }}>
        <Txt v="headline">Scan a meal</Txt>
        <Txt v="footnote" tone="ink2">
          Point the camera at one dish. You confirm it before anything is logged.
        </Txt>
      </View>
      <Icon name="chevron" size={20} color={c.ink3} weight={2.2} />
    </Card>
  );
}

/* A small stat card: exercise, water, weight. */
export function StatCard({
  icon,
  title,
  value,
  detail,
  onPress,
  action,
}: {
  icon: string;
  title: string;
  value: string;
  detail?: string;
  onPress?: () => void;
  action?: React.ReactNode;
}) {
  const { c } = useTheme();
  return (
    <Card onPress={onPress} label={[title, value, detail].filter(Boolean).join(", ")} style={{ flex: 1, gap: space.sm, padding: space.md }}>
      <View style={{ flexDirection: "row", alignItems: "center", gap: space.sm }}>
        <View
          style={{
            width: 30,
            height: 30,
            borderRadius: 15,
            backgroundColor: c.accentSoft,
            alignItems: "center",
            justifyContent: "center",
          }}
        >
          <Icon name={icon} size={17} color={c.accentInk} weight={2} />
        </View>
        <Txt v="subhead" style={{ fontWeight: "500", flexShrink: 1 }} max={1.3}>
          {title}
        </Txt>
      </View>
      <Txt v="title2" max={1.3} style={{ fontVariant: ["tabular-nums"] }}>
        {value}
      </Txt>
      {!!detail && (
        <Txt v="caption" tone="ink2" max={1.3}>
          {detail}
        </Txt>
      )}
      {action}
    </Card>
  );
}

/* Seven days ending today. The selected day is filled; days with food have a dot. */
export function WeekStrip({
  selected,
  logged,
  onSelect,
}: {
  selected: string;
  logged: Set<string>;
  onSelect: (d: string) => void;
}) {
  const { c } = useTheme();
  const today = day();
  const days = [...Array(7).keys()].map((i) => shift(today, i - 6));
  return (
    <View style={{ flexDirection: "row", justifyContent: "space-between", gap: 4 }}>
      {days.map((d) => {
        const on = d === selected;
        const date = new Date(d + "T12:00:00");
        const wd = date.toLocaleDateString("en-GB", { weekday: "short" });
        return (
          <Pressable
            key={d}
            accessibilityRole="button"
            accessibilityLabel={date.toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" }) + (logged.has(d) ? ", food logged" : "")}
            accessibilityState={{ selected: on }}
            onPress={() => onSelect(d)}
            style={({ pressed }) => [
              {
                flex: 1,
                minHeight: 62,
                borderRadius: 16,
                alignItems: "center",
                justifyContent: "center",
                gap: 2,
                backgroundColor: on ? c.ink : c.surface,
                opacity: pressed ? 0.6 : 1,
              },
              continuous,
            ]}
          >
            <Txt v="caption" max={1.2} style={{ color: on ? c.bg : c.ink2 }}>
              {wd.slice(0, 3)}
            </Txt>
            <Txt v="headline" max={1.2} style={{ color: on ? c.bg : c.ink, fontVariant: ["tabular-nums"] }}>
              {date.getDate()}
            </Txt>
            <View
              style={{
                width: 5,
                height: 5,
                borderRadius: 3,
                backgroundColor: logged.has(d) ? c.accent : "transparent",
              }}
            />
          </Pressable>
        );
      })}
    </View>
  );
}

/* A horizontal row of filter chips. */
export function ChipRow({
  options,
  value,
  onChange,
  label,
}: {
  options: string[];
  value: string;
  onChange: (v: string) => void;
  label: string;
}) {
  const { c } = useTheme();
  return (
    <ScrollView
      horizontal
      showsHorizontalScrollIndicator={false}
      accessibilityLabel={label}
      contentContainerStyle={{ gap: space.sm, paddingRight: space.lg }}
      style={{ flexGrow: 0 }}
    >
      {options.map((o) => {
        const on = o === value;
        return (
          <Pressable
            key={o}
            accessibilityRole="radio"
            accessibilityLabel={o}
            accessibilityState={{ checked: on }}
            aria-checked={on}
            onPress={() => onChange(on ? "" : o)}
            style={({ pressed }) => ({
              minHeight: 36,
              paddingHorizontal: 14,
              borderRadius: radius.pill,
              justifyContent: "center",
              backgroundColor: on ? c.ink : c.surface,
              borderWidth: on ? 0 : 1,
              borderColor: c.separator,
              opacity: pressed ? 0.6 : 1,
            })}
          >
            <Txt v="subhead" max={1.3} style={{ color: on ? c.bg : c.ink, fontWeight: "500" }}>
              {o}
            </Txt>
          </Pressable>
        );
      })}
    </ScrollView>
  );
}

/* The pill-shaped search bar with scan shortcuts inside it. */
export function SearchBar({
  value,
  set,
  label,
  placeholder,
  actions,
}: {
  value: string;
  set: (s: string) => void;
  label: string;
  placeholder: string;
  actions: { icon: string; label: string; onPress: () => void }[];
}) {
  const { c, dark } = useTheme();
  return (
    <View
      style={[
        {
          flexDirection: "row",
          alignItems: "center",
          gap: space.sm,
          minHeight: 52,
          borderRadius: radius.pill,
          backgroundColor: c.surface,
          paddingLeft: space.lg,
          paddingRight: 6,
        },
        lift(dark),
      ]}
    >
      <Icon name="search" size={20} color={c.ink2} weight={2} />
      <TextInput
        accessibilityLabel={label}
        value={value}
        onChangeText={set}
        placeholder={placeholder}
        placeholderTextColor={c.ink3}
        autoCorrect={false}
        autoCapitalize="none"
        returnKeyType="search"
        clearButtonMode="while-editing"
        style={[
          { flex: 1, minWidth: 0, minHeight: 44, fontFamily: fonts.regular, fontSize: 16, letterSpacing: -0.15, color: c.ink },
          Platform.OS === "web" ? ({ outlineStyle: "none" } as object) : null,
        ]}
      />
      {!!value && Platform.OS !== "ios" && (
        <Pressable accessibilityRole="button" accessibilityLabel="Clear search" onPress={() => set("")} hitSlop={8}>
          <Icon name="close" size={18} color={c.ink2} />
        </Pressable>
      )}
      {actions.map((a) => (
        <Pressable
          key={a.label}
          accessibilityRole="button"
          accessibilityLabel={a.label}
          onPress={a.onPress}
          style={({ pressed }) => ({
            width: 40,
            height: 40,
            borderRadius: 20,
            alignItems: "center",
            justifyContent: "center",
            backgroundColor: c.fill,
            opacity: pressed ? 0.6 : 1,
          })}
        >
          <Icon name={a.icon} size={20} color={c.ink} weight={2} />
        </Pressable>
      ))}
    </View>
  );
}

/* The viewfinder: four corner brackets that breathe and a line that sweeps down,
   like a scanner reading the plate. Motion stops with Reduce Motion. */
export function ScanFrame({
  width,
  height,
  active = true,
  color = "#FFFFFF",
  line = CORAL,
}: {
  width: number;
  height: number;
  active?: boolean;
  color?: string;
  line?: string;
}) {
  const { reduceMotion } = useTheme();
  const sweep = useRef(new Animated.Value(0)).current;
  const breathe = useRef(new Animated.Value(0)).current;
  useEffect(() => {
    if (reduceMotion || !active) {
      sweep.setValue(0.5);
      breathe.setValue(0);
      return;
    }
    const a = Animated.loop(
      Animated.sequence([
        Animated.timing(sweep, { toValue: 1, duration: 1600, easing: Easing.inOut(Easing.quad), useNativeDriver: native }),
        Animated.timing(sweep, { toValue: 0, duration: 1600, easing: Easing.inOut(Easing.quad), useNativeDriver: native }),
      ]),
    );
    const b = Animated.loop(
      Animated.sequence([
        Animated.timing(breathe, { toValue: 1, duration: 900, easing: Easing.inOut(Easing.sin), useNativeDriver: native }),
        Animated.timing(breathe, { toValue: 0, duration: 900, easing: Easing.inOut(Easing.sin), useNativeDriver: native }),
      ]),
    );
    a.start();
    b.start();
    return () => {
      a.stop();
      b.stop();
    };
  }, [reduceMotion, active, sweep, breathe]);
  const L = Math.min(40, Math.min(width, height) / 4),
    t = 2.5,
    r = 8;
  const corner = (rot: number) => (
    <Svg width={L} height={L} viewBox={`0 0 ${L} ${L}`} style={{ transform: [{ rotate: rot + "deg" }] }}>
      <Path
        d={`M${t / 2} ${L} V${r} A${r - t / 2} ${r - t / 2} 0 0 1 ${r} ${t / 2} H${L}`}
        stroke={color}
        strokeWidth={t}
        strokeLinecap="round"
        fill="none"
      />
    </Svg>
  );
  const scale = breathe.interpolate({ inputRange: [0, 1], outputRange: [1, 1.025] });
  const y = sweep.interpolate({ inputRange: [0, 1], outputRange: [10, height - 12] });
  return (
    <Animated.View
      pointerEvents="none"
      accessible={false}
      style={{ width, height, transform: [{ scale }] }}
    >
      <View style={{ position: "absolute", left: 0, top: 0 }}>{corner(0)}</View>
      <View style={{ position: "absolute", right: 0, top: 0 }}>{corner(90)}</View>
      <View style={{ position: "absolute", right: 0, bottom: 0 }}>{corner(180)}</View>
      <View style={{ position: "absolute", left: 0, bottom: 0 }}>{corner(270)}</View>
      {active && !reduceMotion && (
        <Animated.View
          style={{
            position: "absolute",
            left: 16,
            right: 16,
            top: 0,
            transform: [{ translateY: y }],
          }}
        >
          <View style={{ height: 22, marginBottom: -13, backgroundColor: line, opacity: 0.16, borderRadius: 11 }} />
          <View style={{ height: 2.5, borderRadius: 2, backgroundColor: line, opacity: 0.95 }} />
        </Animated.View>
      )}
    </Animated.View>
  );
}

/* Steps shown while a photo is analysed. Each one ticks when its time comes. */
export function ScanSteps({ steps, done }: { steps: string[]; done: number }) {
  const { c } = useTheme();
  return (
    <View style={{ gap: space.md }} accessibilityLiveRegion="polite">
      {steps.map((s, i) => {
        const state = i < done ? "done" : i === done ? "now" : "later";
        return (
          <View key={s} style={{ flexDirection: "row", alignItems: "center", gap: space.md }}>
            <View
              style={{
                width: 26,
                height: 26,
                borderRadius: 13,
                alignItems: "center",
                justifyContent: "center",
                backgroundColor: state === "done" ? c.accent : c.fill,
              }}
            >
              {state === "done" ? (
                <Icon name="check" size={16} color={c.onAccent} weight={2.6} />
              ) : state === "now" ? (
                <Pulse />
              ) : null}
            </View>
            <Txt tone={state === "later" ? "ink3" : "ink"} style={{ fontWeight: state === "now" ? "600" : "400" }}>
              {s}
            </Txt>
          </View>
        );
      })}
    </View>
  );
}

function Pulse() {
  const { c, reduceMotion } = useTheme();
  const v = useRef(new Animated.Value(0)).current;
  useEffect(() => {
    if (reduceMotion) return;
    const a = Animated.loop(
      Animated.sequence([
        Animated.timing(v, { toValue: 1, duration: 600, useNativeDriver: native }),
        Animated.timing(v, { toValue: 0, duration: 600, useNativeDriver: native }),
      ]),
    );
    a.start();
    return () => a.stop();
  }, [reduceMotion, v]);
  return (
    <Animated.View
      style={{
        width: 10,
        height: 10,
        borderRadius: 5,
        backgroundColor: c.accentInk,
        opacity: v.interpolate({ inputRange: [0, 1], outputRange: [0.35, 1] }),
        transform: [{ scale: v.interpolate({ inputRange: [0, 1], outputRange: [0.8, 1.2] }) }],
      }}
    />
  );
}

/* A logged food as a card row: name, meal and macros, energy on the right. */
export function FoodCard({
  name,
  meta,
  kcal,
  macros,
  hidden,
  onPress,
}: {
  name: string;
  meta: string;
  kcal: number | null;
  macros: Record<string, number | null>;
  hidden: boolean;
  onPress: () => void;
}) {
  const { c } = useTheme();
  return (
    <Card
      onPress={onPress}
      label={`${name}, ${meta}${hidden ? "" : ", " + fmt(kcal) + " kcal"}`}
      style={{ flexDirection: "row", alignItems: "center", gap: space.md, padding: space.md }}
    >
      <View
        style={{
          width: 48,
          height: 48,
          borderRadius: 14,
          backgroundColor: c.accentSoft,
          alignItems: "center",
          justifyContent: "center",
        }}
      >
        <Txt v="title2" style={{ color: c.accentInk }}>
          {name.trim()[0]?.toUpperCase() || "·"}
        </Txt>
      </View>
      <View style={{ flex: 1, gap: 2 }}>
        <Txt v="headline" lines={1}>
          {name}
        </Txt>
        <Txt v="footnote" tone="ink2" lines={1}>
          {meta}
          {hidden ? "" : ` · P ${num(macros.protein)} · C ${num(macros.carbs)} · F ${num(macros.fat)}`}
        </Txt>
      </View>
      {!hidden && (
        <Txt v="headline" style={{ fontVariant: ["tabular-nums"] }}>
          {fmt(kcal)}
        </Txt>
      )}
    </Card>
  );
}

/* ---------- Scanner chrome: glass buttons on the dark camera view ---------- */
const GLASS = "rgba(255,255,255,0.18)";
const ON_DARK = "#FFFFFF";
const INK = "#111111";
// The reference coral. White text on it is 3.1:1, so text on the chosen chip uses a
// deeper coral (white 4.7:1); icons on coral stay at the reference colour (3:1 rule).
export const CORAL = "#F8633E";
const CORAL_DEEP = "#CF4420";
export const SCAN_BG = "#0E0D0C";

export function GlassButton({
  icon,
  label,
  onPress,
  active = false,
  disabled = false,
}: {
  icon: string;
  label: string;
  onPress: () => void;
  active?: boolean;
  disabled?: boolean;
}) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityState={{ disabled, selected: active }}
      disabled={disabled}
      onPress={onPress}
      hitSlop={6}
      style={({ pressed }) => ({
        width: 48,
        height: 48,
        borderRadius: 24,
        alignItems: "center",
        justifyContent: "center",
        backgroundColor: active ? CORAL : GLASS,
        opacity: disabled ? 0.4 : pressed ? 0.6 : 1,
      })}
    >
      <Icon name={icon} size={22} color={ON_DARK} weight={2} />
    </Pressable>
  );
}

export function StatusPill({ text, busy = false }: { text: string; busy?: boolean }) {
  return (
    <View
      accessibilityLiveRegion="polite"
      style={{
        flexDirection: "row",
        alignItems: "center",
        gap: 8,
        backgroundColor: GLASS,
        borderRadius: radius.pill,
        paddingHorizontal: 16,
        paddingVertical: 8,
        maxWidth: "90%",
      }}
    >
      {busy && <ActivityIndicator size="small" color={ON_DARK} />}
      <Txt v="subhead" max={1.4} style={{ color: ON_DARK, fontStyle: busy ? "italic" : "normal" }}>
        {text}
      </Txt>
    </View>
  );
}

export function ModeSwitch({
  options,
  value,
  onChange,
}: {
  options: { value: string; label: string }[];
  value: string;
  onChange: (v: string) => void;
}) {
  return (
    <View
      accessibilityRole="radiogroup"
      style={{
        flexDirection: "row",
        alignSelf: "center",
        backgroundColor: GLASS,
        borderRadius: radius.pill,
        padding: 4,
        gap: 4,
      }}
    >
      {options.map((o) => {
        const on = o.value === value;
        return (
          <Pressable
            key={o.value}
            accessibilityRole="radio"
            accessibilityLabel={o.label}
            accessibilityState={{ checked: on }}
            aria-checked={on}
            onPress={() => onChange(o.value)}
            style={{
              minHeight: 36,
              paddingHorizontal: 18,
              borderRadius: radius.pill,
              justifyContent: "center",
              backgroundColor: on ? ON_DARK : "transparent",
            }}
          >
            <Txt v="subhead" max={1.3} style={{ fontWeight: "500", color: on ? INK : ON_DARK }}>
              {o.label}
            </Txt>
          </Pressable>
        );
      })}
    </View>
  );
}

export function Shutter({ onPress, disabled }: { onPress: () => void; disabled?: boolean }) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel="Take the photo"
      accessibilityState={{ disabled }}
      disabled={disabled}
      onPress={onPress}
      style={({ pressed }) => ({
        width: 78,
        height: 78,
        borderRadius: 39,
        borderWidth: 4,
        borderColor: ON_DARK,
        alignItems: "center",
        justifyContent: "center",
        opacity: disabled ? 0.35 : 1,
        transform: [{ scale: pressed ? 0.92 : 1 }],
      })}
    >
      <View style={{ width: 62, height: 62, borderRadius: 31, backgroundColor: ON_DARK }} />
    </Pressable>
  );
}

/* The white pill with a coral check, as in the reference: "Log Dal tadka ✓". */
export function ConfirmPill({
  label,
  onPress,
  icon = "check",
  busy = false,
}: {
  label: string;
  onPress?: () => void;
  icon?: string;
  busy?: boolean;
}) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityState={{ busy, disabled: busy || !onPress }}
      disabled={busy || !onPress}
      onPress={onPress}
      style={({ pressed }) => ({
        flex: 1,
        minHeight: 58,
        borderRadius: radius.pill,
        backgroundColor: ON_DARK,
        flexDirection: "row",
        alignItems: "center",
        paddingLeft: 22,
        paddingRight: 6,
        gap: 8,
        opacity: pressed ? 0.85 : 1,
      })}
    >
      <Txt v="body" lines={1} max={1.3} style={{ flex: 1, color: INK }}>
        {label}
      </Txt>
      <View
        style={{
          width: 46,
          height: 46,
          borderRadius: 23,
          backgroundColor: CORAL,
          alignItems: "center",
          justifyContent: "center",
        }}
      >
        {busy ? (
          <ActivityIndicator color={ON_DARK} />
        ) : (
          <Icon name={icon} size={22} color={ON_DARK} weight={2.4} />
        )}
      </View>
    </Pressable>
  );
}

/* A detected dish under the viewfinder; the chosen one is filled coral. */
export function MatchChip({
  name,
  detail,
  selected,
  onPress,
  label,
}: {
  name: string;
  detail: string;
  selected: boolean;
  onPress: () => void;
  label: string;
}) {
  return (
    <Pressable
      accessibilityRole="radio"
      accessibilityLabel={label}
      accessibilityState={{ checked: selected }}
      aria-checked={selected}
      onPress={onPress}
      style={({ pressed }) => [
        {
          flexDirection: "row",
          alignItems: "center",
          gap: 10,
          minWidth: 170,
          maxWidth: 240,
          borderRadius: 14,
          padding: 7,
          paddingRight: 16,
          backgroundColor: selected ? CORAL_DEEP : ON_DARK,
          opacity: pressed ? 0.85 : 1,
        },
        continuous,
      ]}
    >
      <View
        style={{
          width: 42,
          height: 42,
          borderRadius: 12,
          backgroundColor: selected ? "rgba(255,255,255,0.22)" : "#FFE6DE",
          alignItems: "center",
          justifyContent: "center",
        }}
      >
        <Txt v="headline" style={{ color: selected ? ON_DARK : "#B23A17" }}>
          {name.trim()[0]?.toUpperCase()}
        </Txt>
      </View>
      <View style={{ flexShrink: 1 }}>
        <Txt v="callout" lines={1} style={{ color: selected ? ON_DARK : INK }}>
          {name}
        </Txt>
        <Txt v="caption" lines={1} style={{ color: selected ? ON_DARK : "#5F5F64" }}>
          {detail}
        </Txt>
      </View>
    </Pressable>
  );
}

/* A faint grid inside the viewfinder, like a camera's framing guide. */
export function Grid({ width, height }: { width: number; height: number }) {
  const n = 6;
  return (
    <Svg width={width} height={height} style={{ position: "absolute" }} accessible={false}>
      {[...Array(n - 1).keys()].map((i) => (
        <React.Fragment key={i}>
          <Line x1={((i + 1) * width) / n} y1={8} x2={((i + 1) * width) / n} y2={height - 8} stroke="#FFFFFF" strokeOpacity={0.14} strokeWidth={1} />
          <Line x1={8} y1={((i + 1) * height) / n} x2={width - 8} y2={((i + 1) * height) / n} stroke="#FFFFFF" strokeOpacity={0.14} strokeWidth={1} />
        </React.Fragment>
      ))}
    </Svg>
  );
}
