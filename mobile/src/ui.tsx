import React, { useEffect, useRef, useState } from "react";
import {
  AccessibilityInfo,
  ActivityIndicator,
  Animated,
  Easing,
  InputAccessoryView,
  Keyboard,
  KeyboardAvoidingView,
  Modal,
  Platform,
  Pressable,
  ScrollView,
  StatusBar,
  StyleProp,
  StyleSheet,
  Switch,
  Text,
  TextInput,
  TextStyle,
  useColorScheme,
  useWindowDimensions,
  View,
  ViewStyle,
} from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import * as SecureStore from "expo-secure-store";
import Svg, { Circle, Defs, LinearGradient, Path, Rect, Stop } from "react-native-svg";
import {
  AppearanceMode,
  Palette,
  palette,
  radius,
  space,
  Theme,
  ThemeContext,
  interFor,
  type,
  useTheme,
  wash as washColors,
} from "./theme";
import { fmt, num } from "./client";

const hairline = StyleSheet.hairlineWidth;
/* Press response for tappable surfaces: a slight scale-down while held (never below 0.95), off
   with Reduce Motion, where the opacity change alone confirms the press. */
export const pressScale = (pressed: boolean, reduceMotion: boolean, to = 0.97): ViewStyle => ({
  transform: [{ scale: pressed && !reduceMotion ? to : 1 }],
});
// Browsers draw their own focus box inside our fields; the field draws focus itself.
const noOutline = (Platform.OS === "web" ? { outlineStyle: "none" } : {}) as TextStyle;
const continuous = { borderCurve: "continuous" } as ViewStyle;

/* ---------- Theme ---------- */

const APPEARANCE_KEY = "fitbuds.appearance";

export function ThemeProvider({ children }: { children: React.ReactNode }) {
  const scheme = useColorScheme();
  const [appearance, setAppearanceState] = useState<AppearanceMode>("system");
  useEffect(() => {
    let live = true;
    const read = Platform.OS === "web"
      ? Promise.resolve(localStorage.getItem(APPEARANCE_KEY))
      : SecureStore.getItemAsync(APPEARANCE_KEY);
    read.then((saved) => {
      if (live && (saved === "system" || saved === "light" || saved === "dark")) setAppearanceState(saved);
    }).catch(() => {});
    return () => { live = false; };
  }, []);
  const [contrast, setContrast] = useState(false);
  const [reduceMotion, setReduceMotion] = useState(false);
  useEffect(() => {
    let live = true;
    const read = async () => {
      const [m, c] = await Promise.all([
        AccessibilityInfo.isReduceMotionEnabled().catch(() => false),
        (Platform.OS === "ios"
          ? AccessibilityInfo.isDarkerSystemColorsEnabled()
          : Platform.OS === "android"
            ? AccessibilityInfo.isHighTextContrastEnabled()
            : Promise.resolve(false)
        ).catch(() => false),
      ]);
      if (live) {
        setReduceMotion(!!m);
        setContrast(!!c);
      }
    };
    read();
    const subs = [
      AccessibilityInfo.addEventListener("reduceMotionChanged", (v) =>
        setReduceMotion(!!v),
      ),
      Platform.OS === "ios"
        ? AccessibilityInfo.addEventListener("darkerSystemColorsChanged", (v) =>
            setContrast(!!v),
          )
        : null,
    ];
    return () => {
      live = false;
      subs.forEach((s) => s?.remove());
    };
  }, []);
  const dark = appearance === "system" ? scheme === "dark" : appearance === "dark";
  const setAppearance = async (next: AppearanceMode) => {
    if (Platform.OS === "web") localStorage.setItem(APPEARANCE_KEY, next);
    else await SecureStore.setItemAsync(APPEARANCE_KEY, next);
    setAppearanceState(next);
  };
  const value: Theme = {
    c: palette(dark, contrast),
    dark,
    reduceMotion,
    appearance,
    setAppearance,
  };
  const ring = value.c.ink;
  // Keyboard users on the web need to see where they are. Browsers' default ring is a thin
  // dark line that disappears on the orange Today card, so draw one in ink, keyboard only.
  useEffect(() => {
    if (Platform.OS !== "web" || typeof document === "undefined") return;
    let tag = document.getElementById("fitbuds-focus") as HTMLStyleElement | null;
    if (!tag) {
      tag = document.createElement("style");
      tag.id = "fitbuds-focus";
      document.head.appendChild(tag);
    }
    tag.textContent =
      `[role="button"]:focus-visible,[role="tab"]:focus-visible,[role="switch"]:focus-visible,` +
      `[role="radio"]:focus-visible,[role="link"]:focus-visible,a:focus-visible` +
      `{outline:3px solid ${ring}!important;outline-offset:2px}`;
  }, [ring]);
  return (
    <ThemeContext.Provider value={value}>
      <StatusBar barStyle={dark ? "light-content" : "dark-content"} />
      {children}
    </ThemeContext.Provider>
  );
}

/* ---------- Text ---------- */

type Tone = "ink" | "ink2" | "ink3" | "accent" | "onAccent" | "onInverse";
const toneColor = (c: Palette, t: Tone) =>
  t === "accent" ? c.accentInk : (c as Record<string, string>)[t];

export function Txt({
  children,
  v = "body",
  tone = "ink",
  hi = false,
  center = false,
  header = false,
  lines,
  style,
  max,
  live,
}: {
  children: React.ReactNode;
  v?: keyof typeof type;
  tone?: Tone;
  hi?: boolean;
  center?: boolean;
  header?: boolean;
  lines?: number;
  style?: StyleProp<TextStyle>;
  max?: number;
  live?: boolean;
}) {
  const { c } = useTheme();
  // Each Inter weight is its own file: pick the file for the weight asked for and
  // leave fontWeight normal, so no platform fakes a bolder face on top.
  const weight = (StyleSheet.flatten(style) as TextStyle | undefined)?.fontWeight;
  const family = hi ? type.hindi.fontFamily : weight ? interFor(weight) : type[v].fontFamily;
  return (
    <Text
      accessibilityRole={header ? "header" : undefined}
      accessibilityLanguage={hi ? "hi-IN" : undefined}
      accessibilityLiveRegion={live ? "polite" : undefined}
      numberOfLines={lines}
      maxFontSizeMultiplier={max}
      style={[
        type[v],
        hi && type.hindi,
        { color: toneColor(c, tone) },
        center && { textAlign: "center" },
        style,
        { fontFamily: family, fontWeight: "normal" },
      ]}
    >
      {children}
    </Text>
  );
}

/* ---------- Icons: one 24-pt line family, 1.75 stroke, round joins ---------- */

const ICONS: Record<string, string> = {
  today:
    "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z M12 7a5 5 0 1 0 0 10 5 5 0 0 0 0-10z",
  cook: "M3.5 10.5h17 M5 10.5v3.5a5 5 0 0 0 5 5h4a5 5 0 0 0 5-5v-3.5 M2 10.5h1.5 M20.5 10.5H22 M9.5 4.5c.6.8.6 1.7 0 2.5 M14.5 4.5c.6.8.6 1.7 0 2.5",
  ideas:
    "M4 5.5C6.5 4.5 9.5 4.5 12 6c2.5-1.5 5.5-1.5 8-.5v13c-2.5-1-5.5-1-8 .5-2.5-1.5-5.5-1.5-8-.5z M12 6v13",
  me: "M12 4a3.75 3.75 0 1 0 0 7.5A3.75 3.75 0 0 0 12 4z M4.5 20a7.5 7.5 0 0 1 15 0",
  scan: "M4 8V6a2 2 0 0 1 2-2h2 M16 4h2a2 2 0 0 1 2 2v2 M20 16v2a2 2 0 0 1-2 2h-2 M8 20H6a2 2 0 0 1-2-2v-2 M12 8.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7z",
  camera:
    "M4 8h3l1.5-2.5h7L17 8h3v11H4z M12 10.5a3 3 0 1 0 0 6 3 3 0 0 0 0-6z",
  photo:
    "M4 5h16v14H4z M4 16l4.5-4.5 3.5 3.5 2.5-2.5L20 17.5 M15.5 8.5h.01",
  barcode: "M4 6v12 M7 6v12 M10.5 6v12 M13 6v12 M16.5 6v12 M20 6v12",
  search: "M10.5 4a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13z M15.5 15.5 20 20",
  chevron: "M9.5 6l6 6-6 6",
  back: "M15 5.5 8.5 12l6.5 6.5",
  plus: "M12 5v14 M5 12h14",
  minus: "M5 12h14",
  check: "M5 12.5l4.5 4.5L19 7.5",
  close: "M6.5 6.5l11 11 M17.5 6.5l-11 11",
  info: "M12 3.5a8.5 8.5 0 1 0 0 17 8.5 8.5 0 0 0 0-17z M12 11v5.5 M12 7.75h.01",
  alert:
    "M12 3.5a8.5 8.5 0 1 0 0 17 8.5 8.5 0 0 0 0-17z M12 7.5v5.5 M12 16.25h.01",
  chai: "M5 9h11v5a5 5 0 0 1-5 5h-1a5 5 0 0 1-5-5z M16 10.5h1.5a2.5 2.5 0 0 1 0 5H16 M8.5 3.5c.6.8.6 1.7 0 2.5 M12 3.5c.6.8.6 1.7 0 2.5",
  bookmark: "M7 4h10v16l-5-3.5L7 20z",
  star: "M12 4l2.4 5 5.3.6-4 3.6 1.1 5.3L12 15.8l-4.8 2.7 1.1-5.3-4-3.6 5.3-.6z",
  video: "M4 7h11v10H4z M15 10.5l5-3v9l-5-3z",
  trash: "M5 7h14 M9.5 7V4.5h5V7 M7 7l.8 12h8.4L17 7",
  diary: "M6 3.5h11.5a1.5 1.5 0 0 1 1.5 1.5v14a1.5 1.5 0 0 1-1.5 1.5H6z M6 3.5v17 M9.5 8h6 M9.5 11.5h6",
  progress: "M4 20h16 M6.5 16.5v-4 M11 16.5V8 M15.5 16.5v-6 M20 4.5l-5 4-4-3-5 4",
  more: "M5.5 10.6a1.4 1.4 0 1 1 0 2.8 1.4 1.4 0 0 1 0-2.8z M12 10.6a1.4 1.4 0 1 1 0 2.8 1.4 1.4 0 0 1 0-2.8z M18.5 10.6a1.4 1.4 0 1 1 0 2.8 1.4 1.4 0 0 1 0-2.8z",
  flame: "M12 3.5c.5 3 4.5 5 4.5 9.5a4.5 4.5 0 0 1-9 0c0-2 1-3.5 2-4.5.3 1.5 1 2.3 2 2.5-.5-2.5 0-5.5.5-7.5z",
  water: "M12 3.5c3 4 5.5 7 5.5 10a5.5 5.5 0 0 1-11 0c0-3 2.5-6 5.5-10z",
  scale: "M5 4.5h14l-1.5 15h-11z M9 8.5a3 3 0 0 1 6 0 M12 8.5l1.2-1.6",
  bolt: "M13 3.5 5.5 13.5h6l-1 7 7.5-10h-6z",
  copy: "M8.5 8.5h10v11h-10z M15.5 8.5V4.5h-10v11h3",
  edit: "M5 19l1-4 9.5-9.5 3 3L9 18z M13.5 7.5l3 3",
  torch: "M8 3.5h8l-1.5 5h-5z M9.5 8.5h5v10.5a1.5 1.5 0 0 1-1.5 1.5h-2a1.5 1.5 0 0 1-1.5-1.5z M12 12.5v2.5",
  label: "M6 3.5h9l3 3v14H6z M9 9.5h6 M9 13h6 M9 16.5h4",
  grain: "M12 20.5V9 M12 9c-2.5 0-3.5-2-3.5-4.5C11 4.5 12 6.5 12 9z M12 9c2.5 0 3.5-2 3.5-4.5C13 4.5 12 6.5 12 9z M12 14c-2.5 0-3.5-2-3.5-4.5C11 9.5 12 11.5 12 14z M12 14c2.5 0 3.5-2 3.5-4.5C13 9.5 12 11.5 12 14z",
  drumstick: "M14.5 3.5a5.5 5.5 0 0 1 4 9.3c-1.6 1.7-4 2-5.7 1.2L9.6 17.2a2 2 0 1 1-2.3 2.3 2 2 0 1 1-2.3-2.3 2 2 0 0 1 2.3-2.3l3.2-3.2c-.8-1.7-.5-4.1 1.2-5.7a5.5 5.5 0 0 1 2.8-2.5z",
  calendar: "M4.5 6h15v14h-15z M4.5 10h15 M8.5 3.5V7.5 M15.5 3.5V7.5",
  sparkle: "M12 3.5l1.8 5.2 5.2 1.8-5.2 1.8L12 17.5l-1.8-5.2L5 10.5l5.2-1.8z M18.5 16l.7 2 2 .7-2 .7-.7 2-.7-2-2-.7 2-.7z",
};
const FILLED: Record<string, string> = {
  today:
    "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zm0 4.5a4.5 4.5 0 1 1 0 9 4.5 4.5 0 0 1 0-9z",
  me: "M12 4a3.75 3.75 0 1 0 0 7.5A3.75 3.75 0 0 0 12 4zM4.5 20a7.5 7.5 0 0 1 15 0z",
  star: "M12 4l2.4 5 5.3.6-4 3.6 1.1 5.3L12 15.8l-4.8 2.7 1.1-5.3-4-3.6 5.3-.6z",
  bookmark: "M7 4h10v16l-5-3.5L7 20z",
};

export function Icon({
  name,
  size = 24,
  color,
  filled = false,
  weight = 1.75,
}: {
  name: string;
  size?: number;
  color?: string;
  filled?: boolean;
  weight?: number;
}) {
  const { c } = useTheme();
  const stroke = color || c.ink2;
  const solid = filled && FILLED[name];
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" accessible={false}>
      {solid ? (
        <Path d={FILLED[name]} fill={stroke} fillRule="evenodd" />
      ) : null}
      <Path
        d={ICONS[name]}
        fill="none"
        stroke={stroke}
        strokeWidth={weight}
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </Svg>
  );
}

/* ---------- Layout: screens, headers, sections ---------- */

export const ChromeContext = React.createContext({ tabBar: false });

export function Screen({
  title,
  large = false,
  subtitle,
  back,
  trailing,
  footer,
  children,
  testID,
  wash = false,
}: {
  wash?: boolean;
  title?: string;
  large?: boolean;
  subtitle?: string;
  back?: { label: string; onPress: () => void };
  trailing?: React.ReactNode;
  footer?: React.ReactNode;
  children: React.ReactNode;
  testID?: string;
}) {
  const { c, dark } = useTheme();
  const { width } = useWindowDimensions();
  const insets = useSafeAreaInsets();
  const { tabBar } = React.useContext(ChromeContext);
  const [washTop, washEnd] = washColors(dark);
  const edge = width < 390 ? space.lg : space.xl;
  const bottom = tabBar ? 0 : insets.bottom;
  const column: ViewStyle = {
    width: "100%",
    maxWidth: 640,
    alignSelf: "center",
    paddingHorizontal: edge,
  };
  return (
    <KeyboardAvoidingView
      testID={testID}
      behavior={Platform.OS === "ios" ? "padding" : undefined}
      style={{ flex: 1, backgroundColor: c.bg }}
    >
      {wash && (
        <Svg
          width="100%"
          height={380}
          style={{ position: "absolute", left: 0, right: 0, top: 0 }}
          pointerEvents="none"
          accessible={false}
        >
          <Defs>
            <LinearGradient id="screenWash" x1="0" y1="0" x2="0" y2="1">
              <Stop offset="0" stopColor={washTop} />
              <Stop offset="1" stopColor={washEnd} />
            </LinearGradient>
          </Defs>
          <Rect x="0" y="0" width="100%" height="100%" fill="url(#screenWash)" />
        </Svg>
      )}
      {!large && (back || title) && (
        <View
          style={[
            column,
            {
              minHeight: 48,
              flexDirection: "row",
              alignItems: "center",
              gap: space.sm,
            },
          ]}
        >
          <View style={{ flex: 1, alignItems: "flex-start" }}>
            {back && (
              <Pressable
                accessibilityRole="button"
                accessibilityLabel={"Back to " + back.label}
                onPress={back.onPress}
                hitSlop={8}
                style={({ pressed }) => ({
                  flexDirection: "row",
                  alignItems: "center",
                  minHeight: 44,
                  marginLeft: -6,
                  opacity: pressed ? 0.5 : 1,
                })}
              >
                <Icon name="back" color={c.accentInk} weight={2.2} />
                <Txt tone="accent" lines={1} max={1.4}>
                  {back.label}
                </Txt>
              </Pressable>
            )}
          </View>
          {!!title && (
            <View style={{ flex: 2, alignItems: "center" }}>
              <Txt v="headline" header lines={1} max={1.4}>
                {title}
              </Txt>
            </View>
          )}
          <View style={{ flex: 1, alignItems: "flex-end" }}>{trailing}</View>
        </View>
      )}
      <ScrollView
        keyboardShouldPersistTaps="handled"
        keyboardDismissMode={Platform.OS === "ios" ? "interactive" : "on-drag"}
        contentContainerStyle={[
          column,
          {
            paddingTop: large ? space.sm : space.xs,
            paddingBottom: footer ? space.xxl : space.xxxl + bottom,
            gap: space.xxl,
          },
        ]}
      >
        {large && (
          <View
            style={{
              flexDirection: "row",
              alignItems: "flex-end",
              justifyContent: "space-between",
              gap: space.md,
              paddingTop: space.md,
            }}
          >
            <View style={{ flex: 1 }}>
              <Txt v="largeTitle" header>
                {title}
              </Txt>
              {!!subtitle && (
                <Txt v="subhead" tone="ink2">
                  {subtitle}
                </Txt>
              )}
            </View>
            {trailing}
          </View>
        )}
        {children}
      </ScrollView>
      {footer && (
        <View
          style={{
            backgroundColor: c.bg,
            borderTopWidth: hairline,
            borderColor: c.separator,
            paddingTop: space.md,
            paddingBottom: space.md + bottom,
          }}
        >
          <View style={[column, { gap: space.sm }]}>{footer}</View>
        </View>
      )}
    </KeyboardAvoidingView>
  );
}

/* A soft shadow lifts white cards off the grey page in light mode; dark mode uses tone. */
export const lift = (dark: boolean): ViewStyle =>
  dark
    ? {}
    : {
        shadowColor: "#2B1A12",
        shadowOpacity: 0.06,
        shadowRadius: 16,
        shadowOffset: { width: 0, height: 6 },
        elevation: 2,
      };

export function Section({
  header,
  footer,
  accessory,
  children,
  plain = false,
}: {
  header?: string;
  footer?: string;
  accessory?: React.ReactNode;
  children: React.ReactNode;
  plain?: boolean;
}) {
  const { c, dark } = useTheme();
  const items = React.Children.toArray(children).filter(Boolean);
  return (
    <View style={{ gap: space.sm }}>
      {(header || accessory) && (
        <View
          style={{
            flexDirection: "row",
            alignItems: "flex-end",
            justifyContent: "space-between",
            paddingHorizontal: space.lg,
            gap: space.md,
          }}
        >
          {!!header && (
            <Txt v="headline" header style={{ flexShrink: 1 }}>
              {header}
            </Txt>
          )}
          {accessory}
        </View>
      )}
      {plain ? (
        <View style={{ gap: space.md }}>{items}</View>
      ) : (
        <View
          style={[
            {
              backgroundColor: c.surface,
              borderRadius: radius.section,
            },
            continuous,
            lift(dark),
          ]}
        >
          <View style={[{ borderRadius: radius.section, overflow: "hidden" }, continuous]}>
          {items.map((child, i) => (
            <React.Fragment key={i}>
              {i > 0 && (
                <View
                  style={{
                    height: hairline,
                    backgroundColor: c.separator,
                    marginLeft: space.lg,
                  }}
                />
              )}
              {child}
            </React.Fragment>
          ))}
          </View>
        </View>
      )}
      {!!footer && (
        <Txt v="footnote" tone="ink2" style={{ paddingHorizontal: space.lg }}>
          {footer}
        </Txt>
      )}
    </View>
  );
}

export function Row({
  title,
  subtitle,
  hindi,
  value,
  onPress,
  chevron,
  leading,
  trailing,
  label,
  selected,
  role,
  action = false,
}: {
  action?: boolean;
  title: string;
  subtitle?: string;
  hindi?: string;
  value?: string;
  onPress?: () => void;
  chevron?: boolean;
  leading?: React.ReactNode;
  trailing?: React.ReactNode;
  label?: string;
  selected?: boolean;
  role?: "button" | "radio" | "link";
}) {
  const { c } = useTheme();
  const { fontScale, width } = useWindowDimensions();
  // Long values move under the title on narrow screens and at large text sizes.
  const stack = !!value && (fontScale > 1.6 || width * 0.42 < value.length * 8.5 * fontScale);
  chevron = chevron ?? (!!onPress && !action);
  const body = (
    <>
      {leading}
      <View style={{ flex: 1, gap: 1 }}>
        <Txt tone={action ? "accent" : "ink"}>{title}</Txt>
        {!!hindi && (
          <Txt hi tone="ink2">
            {hindi}
          </Txt>
        )}
        {!!subtitle && (
          <Txt v="subhead" tone="ink2">
            {subtitle}
          </Txt>
        )}
        {stack && <Txt tone="ink2">{value}</Txt>}
      </View>
      {!stack && !!value && (
        <Txt tone="ink2" style={{ fontVariant: ["tabular-nums"] }}>
          {value}
        </Txt>
      )}
      {trailing}
      {selected !== undefined && (
        <View style={{ width: 24 }}>
          {selected && <Icon name="check" color={c.accentInk} weight={2.4} />}
        </View>
      )}
      {chevron && <Icon name="chevron" size={18} color={c.ink3} weight={2} />}
    </>
  );
  const style = {
    flexDirection: "row" as const,
    alignItems: "center" as const,
    gap: space.md,
    minHeight: 48,
    paddingHorizontal: space.lg,
    paddingVertical: 11,
  };
  if (!onPress) return <View style={style}>{body}</View>;
  const a11y = label ?? [title, subtitle, value].filter(Boolean).join(", ");
  return (
    <Pressable
      accessibilityRole={role === "radio" ? "radio" : "button"}
      accessibilityLabel={a11y}
      aria-checked={role === "radio" ? !!selected : undefined}
      accessibilityState={
        role === "radio" ? { checked: !!selected } : undefined
      }
      onPress={onPress}
      style={({ pressed }) => [
        style,
        { backgroundColor: pressed ? c.pressed : "transparent" },
      ]}
    >
      {body}
    </Pressable>
  );
}

/* ---------- Controls ---------- */

export function Button({
  label,
  onPress,
  kind = "gray",
  disabled = false,
  icon,
  small = false,
  a11y,
  expanded,
  busy = false,
  center = false,
}: {
  label: string;
  onPress: () => void;
  center?: boolean;
  kind?: "filled" | "gray" | "plain";
  disabled?: boolean;
  icon?: string;
  small?: boolean;
  a11y?: string;
  expanded?: boolean;
  busy?: boolean;
}) {
  const { c, reduceMotion } = useTheme();
  // Primary actions are ink pills, as in the reference; coral stays for status.
  const fg = kind === "filled" ? c.bg : kind === "plain" ? c.accentInk : c.ink;
  const bg = kind === "filled" ? c.ink : kind === "gray" ? c.fill : "transparent";
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={a11y || label}
      accessibilityState={{ disabled: disabled || busy, busy, expanded }}
      aria-expanded={expanded}
      disabled={disabled || busy}
      onPress={onPress}
      hitSlop={small ? 6 : 0}
      style={({ pressed }) => [
        {
          minHeight: small ? 36 : 50,
          minWidth: 44,
          flexDirection: "row",
          gap: space.sm,
          alignItems: "center",
          justifyContent: "center",
          paddingHorizontal: small ? space.md : space.lg,
          paddingVertical: small ? 6 : 12,
          borderRadius: radius.pill,
          backgroundColor: bg,
          opacity: disabled ? 0.45 : pressed ? 0.7 : 1,
          alignSelf: center ? "center" : small || kind === "plain" ? "flex-start" : "stretch",
        },
        pressScale(pressed, reduceMotion),
        continuous,
      ]}
    >
      {busy ? (
        <ActivityIndicator color={fg} />
      ) : (
        icon && <Icon name={icon} size={small ? 18 : 22} color={fg} weight={2} />
      )}
      <Txt
        v={small ? "subhead" : "headline"}
        style={{ color: fg, fontWeight: "500", flexShrink: 1 }}
        center
      >
        {label}
      </Txt>
    </Pressable>
  );
}

type Option = string | { value: string; label: string };
const opt = (o: Option) =>
  typeof o === "string" ? { value: o, label: o } : o;

export function Segmented({
  options,
  value,
  onChange,
  label,
}: {
  options: Option[];
  value: string;
  onChange: (v: string) => void;
  label: string;
}) {
  const { c, dark } = useTheme();
  const { fontScale, width } = useWindowDimensions();
  const list = options.map(opt);
  const chars = list.reduce((n, o) => n + o.label.length, 0);
  const vertical = fontScale * chars * 10 > width - 80;
  return (
    <View
      accessibilityRole="radiogroup"
      accessibilityLabel={label}
      style={[
        {
          flexDirection: vertical ? "column" : "row",
          backgroundColor: c.fill,
          borderRadius: radius.control - 2,
          padding: 2,
          gap: 2,
        },
        continuous,
      ]}
    >
      {list.map((o) => {
        const on = o.value === value;
        return (
          <Pressable
            key={o.value}
            accessibilityRole="radio"
            accessibilityLabel={o.label}
            accessibilityState={{ checked: on }}
            aria-checked={on}
            onPress={() => onChange(o.value)}
            style={({ pressed }) => [
              {
                flex: vertical ? undefined : 1,
                minHeight: 40,
                justifyContent: "center",
                alignItems: "center",
                paddingHorizontal: space.sm,
                borderRadius: radius.control - 4,
                backgroundColor: on ? (dark ? c.pressed : c.surface) : "transparent",
                opacity: pressed && !on ? 0.6 : 1,
              },
              on && !dark && styles.lift,
              continuous,
            ]}
          >
            <Txt
              v="subhead"
              center
              style={{ fontWeight: on ? "600" : "400" }}
              tone={on ? "ink" : "ink2"}
            >
              {o.label}
            </Txt>
          </Pressable>
        );
      })}
    </View>
  );
}

export function ChoiceList({
  options,
  value,
  onChange,
  label,
  header,
  footer,
}: {
  options: { value: string; label: string; detail?: string }[];
  value: string;
  onChange: (v: string) => void;
  label: string;
  header?: string;
  footer?: string;
}) {
  return (
    <View accessibilityRole="radiogroup" accessibilityLabel={label}>
      <Section header={header} footer={footer}>
        {options.map((o) => (
          <Row
            key={o.value}
            role="radio"
            title={o.label}
            subtitle={o.detail}
            label={o.label}
            selected={o.value === value}
            chevron={false}
            onPress={() => onChange(o.value)}
          />
        ))}
      </Section>
    </View>
  );
}

export function Stepper({
  text,
  detail,
  onMinus,
  onPlus,
  minusOff,
  plusOff,
}: {
  text: string;
  detail?: string;
  onMinus: () => void;
  onPlus: () => void;
  minusOff?: boolean;
  plusOff?: boolean;
}) {
  const { c } = useTheme();
  const round = (icon: string, a11y: string, off: boolean | undefined, f: () => void) => (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={a11y}
      accessibilityState={{ disabled: !!off }}
      disabled={off}
      onPress={f}
      style={({ pressed }) => ({
        width: 48,
        height: 48,
        borderRadius: 24,
        alignItems: "center",
        justifyContent: "center",
        backgroundColor: c.fill,
        opacity: off ? 0.4 : pressed ? 0.6 : 1,
      })}
    >
      <Icon name={icon} color={c.ink} weight={2.2} />
    </Pressable>
  );
  return (
    <View
      style={{
        flexDirection: "row",
        alignItems: "center",
        gap: space.md,
        paddingHorizontal: space.lg,
        paddingVertical: space.md,
      }}
    >
      {round("minus", "Less, by half a portion", minusOff, onMinus)}
      <View style={{ flex: 1, alignItems: "center" }} accessibilityLiveRegion="polite">
        <Txt v="title2" center>
          {text}
        </Txt>
        {!!detail && (
          <Txt v="subhead" tone="ink2" center>
            {detail}
          </Txt>
        )}
      </View>
      {round("plus", "More, by half a portion", plusOff, onPlus)}
    </View>
  );
}

export function SwitchRow({
  label,
  value,
  set,
  detail,
}: {
  label: string;
  value: boolean;
  set: (b: boolean) => void;
  detail?: string;
}) {
  const { c } = useTheme();
  return (
    <Pressable
      accessibilityRole="switch"
      accessibilityLabel={label}
      accessibilityState={{ checked: value }}
      aria-checked={value}
      onPress={() => set(!value)}
      style={({ pressed }) => ({
        flexDirection: "row",
        alignItems: "center",
        gap: space.md,
        minHeight: 48,
        paddingHorizontal: space.lg,
        paddingVertical: 10,
        backgroundColor: pressed ? c.pressed : "transparent",
      })}
    >
      <View style={{ flex: 1, gap: 2 }}>
        <Txt>{label}</Txt>
        {!!detail && (
          <Txt v="footnote" tone="ink2">
            {detail}
          </Txt>
        )}
      </View>
      <View
        pointerEvents="none"
        accessibilityElementsHidden
        importantForAccessibility="no-hide-descendants"
        aria-hidden
      >
        <Switch
          accessible={false}
          tabIndex={-1}
          value={value}
          trackColor={{ true: c.accent, false: c.fill }}
          thumbColor="#FFFFFF"
          {...({ activeThumbColor: "#FFFFFF" } as object)}
          ios_backgroundColor={c.fill}
        />
      </View>
    </Pressable>
  );
}

/* A form row inside a Section: label leading, value trailing, unit after it. */
export function Field({
  label,
  value,
  set,
  numeric = false,
  secure = false,
  unit,
  placeholder,
  stacked = false,
  email = false,
}: {
  label: string;
  value: string;
  set: (s: string) => void;
  numeric?: boolean;
  secure?: boolean;
  unit?: string;
  placeholder?: string;
  stacked?: boolean;
  email?: boolean;
}) {
  const { c } = useTheme();
  const { fontScale } = useWindowDimensions();
  const [focused, setFocused] = useState(false);
  const column = stacked || fontScale > 1.5;
  return (
    <View
      style={{
        flexDirection: column ? "column" : "row",
        alignItems: column ? "stretch" : "center",
        gap: column ? 2 : space.md,
        minHeight: 48,
        paddingHorizontal: space.lg,
        paddingVertical: column ? 10 : 4,
      }}
    >
      <Txt
        v={column ? "subhead" : "body"}
        tone={column ? "ink2" : "ink"}
        style={column ? undefined : { flexShrink: 1, maxWidth: "62%" }}
      >
        {label}
      </Txt>
      <View
        style={{
          flexGrow: 1,
          flexShrink: 1,
          flexBasis: column ? "auto" : 0,
          minWidth: 64,
          flexDirection: "row",
          alignItems: "center",
          gap: 6,
          borderBottomWidth: Platform.OS === "web" ? 2 : 0,
          borderColor: focused ? c.accentInk : "transparent",
        }}
      >
        <View style={{ flexGrow: 1, flexShrink: 1, flexBasis: 0, minWidth: 0 }}>
        <TextInput
          onFocus={() => setFocused(true)}
          onBlur={() => setFocused(false)}
          accessibilityLabel={label}
          value={value}
          placeholder={placeholder}
          placeholderTextColor={c.ink3}
          autoCapitalize="none"
          autoCorrect={!email && !numeric && !secure}
          secureTextEntry={secure}
          textContentType={secure ? "password" : email ? "emailAddress" : undefined}
          keyboardType={numeric ? "decimal-pad" : email ? "email-address" : "default"}
          inputAccessoryViewID={
            Platform.OS === "ios" && numeric ? "tracker-number-pad" : undefined
          }
          onChangeText={numeric ? (t) => set(t.replace(",", ".")) : set}
          style={[
            type.body,
            {
              width: "100%",
              minHeight: 40,
              color: c.ink,
              textAlign: column ? "left" : "right",
              paddingVertical: 8,
              fontVariant: numeric ? ["tabular-nums"] : undefined,
            },
            noOutline,
          ]}
        />
        </View>
        {!!unit && (
          <Txt tone="ink2" max={1.6}>
            {unit}
          </Txt>
        )}
      </View>
    </View>
  );
}

export function SearchField({
  value,
  set,
  label,
  placeholder,
  autoFocus,
}: {
  value: string;
  set: (s: string) => void;
  label: string;
  placeholder: string;
  autoFocus?: boolean;
}) {
  const { c } = useTheme();
  const [focused, setFocused] = useState(false);
  return (
    <View
      style={[
        {
          flexDirection: "row",
          alignItems: "center",
          gap: space.sm,
          backgroundColor: c.fill,
          borderRadius: radius.control,
          paddingHorizontal: space.md,
          minHeight: 44,
          borderWidth: 2,
          borderColor: focused && Platform.OS === "web" ? c.accentInk : "transparent",
        },
        continuous,
      ]}
    >
      <Icon name="search" size={20} color={c.ink2} />
      <TextInput
        accessibilityLabel={label}
        accessibilityRole="search"
        value={value}
        onChangeText={set}
        placeholder={placeholder}
        placeholderTextColor={c.ink2}
        autoCapitalize="none"
        autoCorrect={false}
        autoFocus={autoFocus}
        returnKeyType="search"
        onFocus={() => setFocused(true)}
        onBlur={() => setFocused(false)}
        style={[type.body, { flex: 1, minWidth: 0, color: c.ink, paddingVertical: 10 }, noOutline]}
      />
      {!!value && (
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Clear search"
          onPress={() => set("")}
          hitSlop={10}
        >
          <Icon name="close" size={18} color={c.ink2} />
        </Pressable>
      )}
    </View>
  );
}

export function NumberPadToolbar() {
  const { c } = useTheme();
  if (Platform.OS !== "ios") return null;
  return (
    <InputAccessoryView nativeID="tracker-number-pad" backgroundColor={c.raised}>
      <View
        style={{
          alignItems: "flex-end",
          paddingHorizontal: space.md,
          borderTopWidth: hairline,
          borderColor: c.separator,
        }}
      >
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Done"
          onPress={Keyboard.dismiss}
          style={{ minWidth: 68, minHeight: 44, justifyContent: "center", alignItems: "center" }}
        >
          <Txt v="headline" tone="accent">
            Done
          </Txt>
        </Pressable>
      </View>
    </InputAccessoryView>
  );
}

/* ---------- Feedback ---------- */

export function Banner({
  text,
  title,
  error = false,
  action,
  onClose,
}: {
  text: string;
  title?: string;
  error?: boolean;
  action?: { label: string; onPress: () => void };
  onClose?: () => void;
}) {
  const { c } = useTheme();
  useEffect(() => {
    if (error && text) AccessibilityInfo.announceForAccessibility?.(text);
  }, [error, text]);
  const fg = error ? c.onInverse : c.ink;
  return (
    <View
      accessibilityRole={error ? "alert" : "summary"}
      accessibilityLiveRegion="polite"
      style={[
        {
          flexDirection: "row",
          gap: space.md,
          alignItems: "flex-start",
          backgroundColor: error ? c.inverse : c.accentSoft,
          borderRadius: radius.section,
          padding: space.md + 2,
        },
        continuous,
      ]}
    >
      <Icon
        name={error ? "alert" : "info"}
        color={error ? c.accent : c.accentInk}
        size={22}
        weight={2}
      />
      <View style={{ flex: 1, gap: 2 }}>
        {!!title && (
          <Txt v="headline" style={{ color: fg }}>
            {title}
          </Txt>
        )}
        <Txt v="callout" style={{ color: fg }}>
          {text}
        </Txt>
        {action && (
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={action.label}
            onPress={action.onPress}
            style={{ minHeight: 36, justifyContent: "center", alignSelf: "flex-start" }}
          >
            <Txt v="headline" style={{ color: error ? c.accent : c.accentInk }}>
              {action.label}
            </Txt>
          </Pressable>
        )}
      </View>
      {onClose && (
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Dismiss"
          onPress={onClose}
          hitSlop={12}
        >
          <Icon name="close" size={18} color={fg} />
        </Pressable>
      )}
    </View>
  );
}

export function Working({ text }: { text: string }) {
  const { c } = useTheme();
  return (
    <View
      accessibilityLiveRegion="polite"
      style={{ flexDirection: "row", gap: space.sm, alignItems: "center" }}
    >
      <ActivityIndicator color={c.ink2} />
      <Txt v="subhead" tone="ink2">
        {text}
      </Txt>
    </View>
  );
}

export function Empty({
  title,
  text,
  children,
}: {
  title: string;
  text: string;
  children?: React.ReactNode;
}) {
  return (
    <View style={{ gap: space.sm, paddingVertical: space.lg, alignItems: "center" }}>
      <Txt v="title2" center header>
        {title}
      </Txt>
      <Txt tone="ink2" center>
        {text}
      </Txt>
      {children && <View style={{ alignSelf: "stretch", marginTop: space.md, gap: space.sm }}>{children}</View>}
    </View>
  );
}

/* ---------- The signature: the day drawn as a steel thali ---------- */

const AnimatedCircle = Animated.createAnimatedComponent(Circle);

export function Thali({
  eaten,
  target,
  macros,
  goals,
  hidden,
}: {
  eaten: number | null;
  target: number;
  macros: Record<string, number | null>;
  goals: Record<string, number> | null;
  hidden: boolean;
}) {
  const { c, reduceMotion } = useTheme();
  const { width, fontScale } = useWindowDimensions();
  const size = Math.min(268, width - 72);
  // Plate r 112, raised lip r 101, calorie ring r 86. Katoris sit on the rim at the bottom.
  const R = 86,
    C = 2 * Math.PI * R;
  const known = eaten !== null && target > 0 && !hidden;
  const frac = known ? Math.min(1, Math.max(0, (eaten as number) / target)) : 0;
  const anim = useRef(new Animated.Value(frac)).current;
  useEffect(() => {
    if (reduceMotion) anim.setValue(frac);
    else
      Animated.timing(anim, {
        toValue: frac,
        duration: 650,
        easing: Easing.out(Easing.cubic),
        useNativeDriver: false,
      }).start();
  }, [frac, reduceMotion, anim]);
  const offset = anim.interpolate({ inputRange: [0, 1], outputRange: [C, 0] });
  const angle = frac * 2 * Math.PI - Math.PI / 2;
  const left = known ? target - (eaten as number) : 0;
  const over = left < 0;
  const katoris = ["protein", "carbs", "fat"].map((k, i) => {
    const a = ((215 - i * 35) * Math.PI) / 180; // clockwise from the top of the plate
    const goal = goals?.[k] || 0;
    const v = macros[k];
    return {
      k,
      x: 130 + 112 * Math.sin(a),
      y: 130 - 112 * Math.cos(a),
      f: !hidden && goal > 0 && v != null ? Math.min(1, v / goal) : 0,
    };
  });
  return (
    <View style={{ alignItems: "center", gap: space.lg }}>
      <View style={{ width: size, height: size, alignItems: "center", justifyContent: "center" }}>
        <Svg
          width={size}
          height={size}
          viewBox="0 0 260 260"
          accessible={false}
          style={{ position: "absolute" }}
        >
          <Circle cx="130" cy="130" r="112" fill={c.surface} stroke={c.separator} strokeWidth="1.5" />
          <Circle cx="130" cy="130" r="101" fill="none" stroke={c.separator} strokeWidth="1" />
          <Circle cx="130" cy="130" r={R} fill="none" stroke={c.fill} strokeWidth="15" />
          {known && (
            <AnimatedCircle
              cx="130"
              cy="130"
              r={R}
              fill="none"
              stroke={c.accent}
              strokeWidth="15"
              strokeLinecap="round"
              strokeDasharray={[C, C]}
              strokeDashoffset={offset as unknown as number}
              transform="rotate(-90 130 130)"
            />
          )}
          {known && frac > 0 && (
            <Circle
              cx={130 + R * Math.cos(angle)}
              cy={130 + R * Math.sin(angle)}
              r="4.5"
              fill={c.ink}
            />
          )}
          {katoris.map((k) => (
            <React.Fragment key={k.k}>
              <Circle cx={k.x} cy={k.y} r="16" fill={c.surface} stroke={c.border} strokeWidth="1.5" />
              <Circle cx={k.x} cy={k.y} r="10" fill="none" stroke={c.fill} strokeWidth="4.5" />
              {k.f > 0 && (
                <Circle
                  cx={k.x}
                  cy={k.y}
                  r="10"
                  fill="none"
                  stroke={c.ink2}
                  strokeWidth="4.5"
                  strokeDasharray={[2 * Math.PI * 10 * k.f, 2 * Math.PI * 10]}
                  transform={`rotate(-90 ${k.x} ${k.y})`}
                />
              )}
            </React.Fragment>
          ))}
        </Svg>
        <View style={{ alignItems: "center", paddingHorizontal: 36 }}>
          {known ? (
            <>
              <Txt v="hero" max={1.3} lines={1} style={{ fontVariant: ["tabular-nums"] }}>
                {fmt(Math.abs(left))}
              </Txt>
              <Txt v="subhead" tone="ink2" center max={1.5}>
                {over ? "kcal over today’s target" : "kcal left today"}
              </Txt>
            </>
          ) : (
            <Txt v="title2" tone="ink2" center max={1.5}>
              {hidden ? "Today’s plate" : eaten === null ? "Energy unknown" : "No daily target"}
            </Txt>
          )}
        </View>
      </View>
      {known && (
        <Txt v="subhead" tone="ink2" center>
          {fmt(eaten)} eaten of {fmt(target)} kcal
        </Txt>
      )}
      {!hidden && (
        <View
          style={{
            flexDirection: fontScale > 1.5 ? "column" : "row",
            alignSelf: "stretch",
            justifyContent: "space-around",
            gap: space.sm,
          }}
        >
          {["protein", "carbs", "fat"].map((k) => (
            <Stat
              key={k}
              label={k[0].toUpperCase() + k.slice(1)}
              value={num(macros[k]) + (goals?.[k] ? " of " + num(goals[k]) : "")}
              unit="g"
            />
          ))}
        </View>
      )}
    </View>
  );
}

function Stat({ label, value, unit }: { label: string; value: string; unit: string }) {
  return (
    <View accessible accessibilityLabel={`${label}, ${value} ${unit === "g" ? "grams" : "kilocalories"}`} style={{ alignItems: "center" }}>
      <Txt v="footnote" tone="ink2">
        {label}
      </Txt>
      <Txt v="subhead" style={{ fontWeight: "600", fontVariant: ["tabular-nums"] }}>
        {value} {unit}
      </Txt>
    </View>
  );
}

/* A katori seen from above, for kitchen-size choices. */
export function Katori({ size, selected }: { size: number; selected: boolean }) {
  const { c } = useTheme();
  return (
    <Svg width={size} height={size} viewBox="0 0 64 64" accessible={false}>
      <Circle cx="32" cy="32" r="30" fill={selected ? c.accentSoft : c.surface} stroke={selected ? c.accentInk : c.border} strokeWidth="2" />
      <Circle cx="32" cy="32" r="23" fill={selected ? c.accent : c.fill} />
    </Svg>
  );
}

/* Seven days of energy as bars, with the target as a dashed line. */
export function WeekBars({
  days,
  target,
  hidden,
}: {
  days: { date: string; kcal: number | null; count: number }[];
  target: number;
  hidden: boolean;
}) {
  const { c } = useTheme();
  const top = Math.max(target, ...days.map((d) => d.kcal || 0), 1) * 1.1;
  const h = 150;
  return (
    <View style={{ gap: space.sm, padding: space.lg }}>
      <View style={{ height: h, flexDirection: "row", alignItems: "flex-end", gap: space.sm }}>
        {target > 0 && !hidden && (
          <View
            accessible={false}
            style={{
              position: "absolute",
              left: 0,
              right: 0,
              bottom: (target / top) * h,
              borderTopWidth: 1,
              borderStyle: "dashed",
              borderColor: c.ink3,
            }}
          />
        )}
        {days.map((d) => {
          const name = new Date(d.date + "T12:00:00").toLocaleDateString("en-GB", { weekday: "long" });
          const v = hidden ? (d.count ? top * 0.5 : 0) : d.kcal || 0;
          return (
            <View
              key={d.date}
              accessible
              accessibilityLabel={
                name + ", " + (hidden ? (d.count ? "meals logged" : "nothing logged") : num(d.kcal) + " kilocalories")
              }
              style={{ flex: 1, height: h, justifyContent: "flex-end" }}
            >
              <View
                style={{
                  height: Math.max(v > 0 ? 6 : 2, (v / top) * h),
                  borderRadius: 6,
                  backgroundColor: v > 0 ? c.accent : c.fill,
                }}
              />
            </View>
          );
        })}
      </View>
      <View style={{ flexDirection: "row", gap: space.sm }}>
        {days.map((d) => (
          <Txt key={d.date} v="caption" tone="ink2" center style={{ flex: 1 }} max={1.4}>
            {new Date(d.date + "T12:00:00").toLocaleDateString("en-GB", { weekday: "narrow" })}
          </Txt>
        ))}
      </View>
    </View>
  );
}

/* ---------- Tab bar: four sections, and logging as a separate, always-reachable tab ---------- */

export const TABS = [
  { key: "Today", icon: "today" },
  { key: "Diary", icon: "diary" },
  { key: "Progress", icon: "progress" },
  { key: "More", icon: "more" },
];

export function TabBar({
  active,
  onSelect,
}: {
  active: string;
  onSelect: (k: string) => void;
}) {
  const { c, dark, reduceMotion } = useTheme();
  const insets = useSafeAreaInsets();
  const tab = (t: { key: string; icon: string }) => {
    const on = t.key === active;
    return (
      <Pressable
        key={t.key}
        accessibilityRole="tab"
        accessibilityLabel={t.key}
        accessibilityState={{ selected: on }}
        aria-selected={on}
        onPress={() => onSelect(t.key)}
        style={{ flex: 1, minHeight: 50, alignItems: "center", justifyContent: "center", gap: 2 }}
      >
        <Icon name={t.icon} size={26} filled={on} color={on ? c.ink : c.ink3} />
        <Txt
          v="caption"
          lines={1}
          max={1.3}
          style={{ fontSize: 11, lineHeight: 13, fontWeight: on ? "600" : "400", color: on ? c.ink : c.ink3 }}
        >
          {t.key}
        </Txt>
        <View style={{ width: 4, height: 4, borderRadius: 2, backgroundColor: on ? c.accent : "transparent" }} />
      </Pressable>
    );
  };
  return (
    <View
      style={{
        backgroundColor: c.surface,
        borderTopWidth: dark ? hairline : 0,
        borderColor: c.separator,
        paddingBottom: Math.max(6, insets.bottom),
        paddingTop: 6,
        shadowColor: "#2B1A12",
        shadowOpacity: dark ? 0 : 0.06,
        shadowRadius: 18,
        shadowOffset: { width: 0, height: -4 },
        elevation: 8,
      }}
    >
      <View
        accessibilityRole="tablist"
        style={{
          width: "100%",
          maxWidth: 640,
          alignSelf: "center",
          flexDirection: "row",
          alignItems: "center",
          paddingHorizontal: space.sm,
        }}
      >
        {TABS.slice(0, 2).map(tab)}
        <View style={{ width: 76, alignItems: "center" }}>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Add"
            accessibilityHint="Log food, quick add, scan, exercise or water"
            onPress={() => onSelect("Add")}
            style={({ pressed }) => [
              {
                width: 60,
                height: 60,
                marginTop: -22,
                borderRadius: 30,
                backgroundColor: c.accent,
                alignItems: "center",
                justifyContent: "center",
                borderWidth: 4,
                borderColor: c.surface,
                opacity: pressed ? 0.8 : 1,
              },
              pressScale(pressed, reduceMotion, 0.94),
              lift(dark),
            ]}
          >
            <Icon name="plus" size={30} color={c.onAccent} weight={2.4} />
          </Pressable>
        </View>
        {TABS.slice(2).map(tab)}
      </View>
    </View>
  );
}

/* A round icon-only button, such as the + that logs a search result in one tap. */
export function IconButton({
  icon,
  label,
  onPress,
  done = false,
  disabled = false,
}: {
  icon: string;
  label: string;
  onPress: () => void;
  done?: boolean;
  disabled?: boolean;
}) {
  const { c, reduceMotion } = useTheme();
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityState={{ disabled }}
      disabled={disabled}
      onPress={onPress}
      hitSlop={6}
      style={({ pressed }) => [
        {
          width: 36,
          height: 36,
          borderRadius: 18,
          alignItems: "center",
          justifyContent: "center",
          backgroundColor: done ? c.accent : c.fill,
          opacity: disabled ? 0.45 : pressed ? 0.6 : 1,
        },
        pressScale(pressed, reduceMotion, 0.92),
      ]}
    >
      <Icon name={done ? "check" : icon} size={20} color={done ? c.onAccent : c.ink} weight={2.2} />
    </Pressable>
  );
}

/* Equal tiles for the main ways to log, like the buttons under MyFitnessPal's search bar. */
export function Tiles({
  items,
}: {
  items: { icon: string; label: string; onPress: () => void }[];
}) {
  const { c, dark, reduceMotion } = useTheme();
  const { fontScale } = useWindowDimensions();
  return (
    <View style={{ flexDirection: fontScale > 1.5 ? "column" : "row", gap: space.sm }}>
      {items.map((t) => (
        <Pressable
          key={t.label}
          accessibilityRole="button"
          accessibilityLabel={t.label}
          onPress={t.onPress}
          style={({ pressed }) => [
            {
              flex: 1,
              minHeight: 76,
              borderRadius: radius.section,
              backgroundColor: c.surface,
              alignItems: "center",
              justifyContent: "center",
              gap: 6,
              paddingVertical: space.md,
              paddingHorizontal: space.sm,
              opacity: pressed ? 0.6 : 1,
            },
            pressScale(pressed, reduceMotion),
            continuous,
            lift(dark),
          ]}
        >
          <Icon name={t.icon} size={26} color={c.accentInk} weight={2} />
          <Txt v="subhead" center style={{ fontWeight: "600" }}>
            {t.label}
          </Txt>
        </Pressable>
      ))}
    </View>
  );
}

/* A thin bar for "this much of the goal". */
export function Meter({ value, goal }: { value: number | null; goal: number }) {
  const { c } = useTheme();
  const f = value == null || !goal ? 0 : Math.min(1, value / goal);
  return (
    <View
      accessible={false}
      style={{ height: 6, borderRadius: 3, backgroundColor: c.fill, overflow: "hidden" }}
    >
      <View
        style={{
          width: `${f * 100}%`,
          height: 6,
          borderRadius: 3,
          backgroundColor: value != null && goal && value > goal ? c.ink : c.accent,
        }}
      />
    </View>
  );
}

/* A bottom sheet of actions, the iOS action sheet pattern. */
export function Sheet({
  visible,
  title,
  actions,
  onClose,
}: {
  visible: boolean;
  title?: string;
  actions: { label: string; icon?: string; detail?: string; onPress: () => void }[];
  onClose: () => void;
}) {
  const { c } = useTheme();
  const insets = useSafeAreaInsets();
  return (
    <Modal visible={visible} transparent animationType="slide" onRequestClose={onClose}>
      <View style={{ flex: 1, justifyContent: "flex-end" }}>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Close"
          onPress={onClose}
          style={[StyleSheet.absoluteFill, { backgroundColor: "rgba(0,0,0,0.32)" }]}
        />
        <View
          accessibilityViewIsModal
          style={{
            width: "100%",
            maxWidth: 640,
            alignSelf: "center",
            backgroundColor: c.bg,
            borderTopLeftRadius: radius.sheet,
            borderTopRightRadius: radius.sheet,
            paddingTop: space.md,
            paddingHorizontal: space.lg,
            paddingBottom: Math.max(space.lg, insets.bottom + space.sm),
            gap: space.md,
          }}
        >
          <View style={{ alignSelf: "center", width: 36, height: 5, borderRadius: 3, backgroundColor: c.separator }} />
          {!!title && (
            <Txt v="headline" header center>
              {title}
            </Txt>
          )}
          <Section>
            {actions.map((a) => (
              <Row
                key={a.label}
                title={a.label}
                subtitle={a.detail}
                chevron={false}
                leading={a.icon ? <Icon name={a.icon} color={c.accentInk} weight={2} /> : undefined}
                onPress={() => {
                  onClose();
                  a.onPress();
                }}
              />
            ))}
          </Section>
          <Button label="Cancel" onPress={onClose} />
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  lift: {
    shadowColor: "#000",
    shadowOpacity: 0.12,
    shadowRadius: 3,
    shadowOffset: { width: 0, height: 1 },
    elevation: 1,
  },
});
