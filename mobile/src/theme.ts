import { createContext, useContext } from "react";
import { TextStyle } from "react-native";

/*
 * Coral on paper — after Jelly's "Mobile Calorie Tracker App" (Dribbble 26807483).
 *   Paper — near-white grey pages, white cards, near-black ink, a warm peach wash
 *           behind the top of Today.
 *   Coral — the single accent: the calorie gauge, the add button, check marks and the
 *           chosen chip. Coral is a fill, never text on white (3.1:1); accentInk is.
 *   Ink   — primary buttons are black pills, as in the reference.
 * Errors are not a third color. They use the inverted banner, an alert glyph and
 * words, so meaning never rests on hue alone.
 *
 * Contrast, light (dark):
 *   ink 18.9:1 on surface (15.6)   ink2 6.3:1 (6.9)   ink3 6.0:1 (5.9)
 *   accentInk 6.0:1 on surface (7.7)   ink on accent 6.2:1 (7.3)   border 4.1:1 (3.6)
 */
export type Palette = {
  bg: string;
  surface: string;
  raised: string;
  fill: string;
  pressed: string;
  separator: string;
  border: string;
  ink: string;
  ink2: string;
  ink3: string;
  accent: string;
  accentInk: string;
  accentSoft: string;
  onAccent: string;
  inverse: string;
  onInverse: string;
};

const light: Palette = {
  bg: "#F4F4F4",
  surface: "#FFFFFF",
  raised: "#FFFFFF",
  fill: "#EFEFF1",
  pressed: "#E5E5E8",
  separator: "#E6E6E8",
  border: "#7C7C82",
  ink: "#111111",
  ink2: "#5F5F64",
  ink3: "#636368",
  accent: "#F8633E",
  accentInk: "#B23A17",
  accentSoft: "#FFE6DE",
  onAccent: "#FFFFFF",
  inverse: "#1C1A19",
  onInverse: "#F5F2F0",
};

const dark: Palette = {
  bg: "#0E0D0C",
  surface: "#1C1A19",
  raised: "#252321",
  fill: "#2A2725",
  pressed: "#34302E",
  separator: "#34302E",
  border: "#76716E",
  ink: "#F5F2F0",
  ink2: "#A8A3A0",
  ink3: "#9A9592",
  accent: "#FF7A52",
  accentInk: "#FF8D6B",
  accentSoft: "#3A2119",
  onAccent: "#111111",
  inverse: "#F5F2F0",
  onInverse: "#111111",
};

export function palette(dark_: boolean, contrast: boolean): Palette {
  const p = dark_ ? dark : light;
  if (!contrast) return p;
  // Increase Contrast: secondary text moves one step toward ink, separators become borders.
  return {
    ...p,
    ink2: p.ink,
    ink3: p.ink2,
    separator: p.border,
    accentInk: dark_ ? "#FFB096" : "#8F2C0E",
  };
}

export type AppearanceMode = "system" | "light" | "dark";

export type Theme = {
  c: Palette;
  dark: boolean;
  reduceMotion: boolean;
  appearance: AppearanceMode;
  setAppearance: (mode: AppearanceMode) => Promise<void>;
};

export const ThemeContext = createContext<Theme>({
  c: light,
  dark: false,
  reduceMotion: false,
  appearance: "system",
  setAppearance: async () => {},
});
export const useTheme = () => useContext(ThemeContext);

/* 4-point grid. Screen edges follow iOS layout margins: 16 compact, 20 regular. */
export const space = { xs: 4, sm: 8, md: 12, lg: 16, xl: 20, xxl: 24, xxxl: 32 };
export const radius = { section: 18, control: 14, sheet: 28, pill: 999 };

/* Peach wash behind the top of Today, fading into the page (top, bottom). */
export const wash = (dark_: boolean): [string, string] =>
  dark_ ? ["#3A2119", "#0E0D0C"] : ["#FCC9B9", "#F4F4F4"];

/*
 * Type: Inter throughout, as in the reference — regular and medium weights for
 * numbers and reading, semibold for titles; bold is rare. Txt maps fontWeight to the
 * matching Inter file. Anek Devanagari carries Hindi. Sizes follow iOS text styles at
 * the default Dynamic Type size (a point smaller, since Inter runs wider than SF) and
 * scale with the person's setting.
 */
export const fonts = {
  regular: "Inter",
  medium: "InterMedium",
  semibold: "InterSemi",
  bold: "InterBold",
};
export function interFor(weight?: TextStyle["fontWeight"]): string {
  const w = typeof weight === "number" ? weight : parseInt(String(weight ?? "400"), 10) || (weight === "bold" ? 700 : 400);
  return w >= 700 ? fonts.bold : w >= 600 ? fonts.semibold : w >= 500 ? fonts.medium : fonts.regular;
}
export const type: Record<string, TextStyle> = {
  hero: { fontFamily: fonts.regular, fontSize: 52, lineHeight: 58, letterSpacing: -1.6 },
  largeTitle: { fontFamily: fonts.semibold, fontSize: 32, lineHeight: 38, letterSpacing: -0.9 },
  title: { fontFamily: fonts.semibold, fontSize: 26, lineHeight: 32, letterSpacing: -0.6 },
  title2: { fontFamily: fonts.medium, fontSize: 21, lineHeight: 26, letterSpacing: -0.4 },
  headline: { fontFamily: fonts.medium, fontSize: 16, lineHeight: 22, letterSpacing: -0.2 },
  body: { fontFamily: fonts.regular, fontSize: 16, lineHeight: 22, letterSpacing: -0.15 },
  callout: { fontFamily: fonts.regular, fontSize: 15, lineHeight: 21, letterSpacing: -0.1 },
  subhead: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 19, letterSpacing: -0.1 },
  footnote: { fontFamily: fonts.regular, fontSize: 13, lineHeight: 18 },
  caption: { fontFamily: fonts.regular, fontSize: 12, lineHeight: 16 },
  hindi: { fontFamily: "AnekHi", fontSize: 15, lineHeight: 21 },
};
