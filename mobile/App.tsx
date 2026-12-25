import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AppState, BackHandler, Platform, StatusBar, Text, useWindowDimensions, View } from "react-native";
import { SafeAreaProvider, SafeAreaView } from "react-native-safe-area-context";
import { useFonts } from "expo-font";
import * as Crypto from "expo-crypto";
import { File as LocalFile, Paths } from "expo-file-system";
import { shareAsync } from "expo-sharing";
import { AnekDevanagari_400Regular } from "@expo-google-fonts/anek-devanagari/400Regular";
import {
  api,
  current,
  ApiError,
  day,
  dayName,
  fmt,
  Food,
  longDate,
  num,
  Profile,
  sb,
  shift,
  UNREACHABLE,
} from "./src/client";
import { type Ahead, drop, loaded, put, withAhead } from "./src/ahead";
import { resendIfDropped } from "./src/resend";
import { canRememberDiary, closeDiarySession, isDiaryRemembered, openDiarySession, rememberDiary } from "./src/diarySession";
import { loadToday, restLoader, type SavedMeal } from "./src/startup";
import { readFoodCache, writeFoodCache } from "./src/foodCache";
import { Library } from "./src/tracker/Library";
import {
  Banner,
  Button,
  ChromeContext,
  Empty,
  Field,
  Icon,
  IconButton,
  Meter,
  NumberPadToolbar,
  Row,
  Screen,
  Section,
  Segmented,
  Sheet,
  SwitchRow,
  TabBar,
  TABS,
  ThemeProvider,
  Tiles,
  Txt,
  WeekBars,
  Working,
} from "./src/ui";
import { space, useTheme } from "./src/theme";
import { UserGuide } from "./src/UserGuide";
import { TodayDashboard } from "./src/TodayDashboard";
import { Micronutrients } from "./src/Micronutrients";
import { listedTotal } from "./src/micros";
import { forgetSteps } from "./src/TodaySteps";
import { MacroCards, MealCard, SCAN_BG, ScanCTA, StatCard } from "./src/premium";
import { Calibration, Setup } from "./src/Setup";
import { Logger, mealName, meals, type NewEntry } from "./src/Logger";
import { Addons, openAddons } from "./src/Addons";
import { Cook } from "./src/Cook";
import { forgetClips, sweepClips } from "./src/cookClips";

const DIETS: Record<string, string> = {
  vegetarian: "Vegetarian",
  eggetarian: "Eggetarian",
  Jain: "Jain",
  "non-vegetarian": "Non-vegetarian",
};
// Which tab stays highlighted while a screen opened from it is showing.
const SECTION_OF: Record<string, string> = {
  Log: "Diary",
  Nutrition: "Diary",
  Micronutrients: "Diary",
  Exercise: "Diary",
  SaveMeal: "Diary",
  Cook: "More",
  Ideas: "More",
  Meals: "More",
  MyFoods: "More",
  Calibration: "More",
  Targets: "More",
  Library: "More",
  Connections: "More",
  PhotoPlus: "Diary",
  Voice: "Diary",
};
const GLASS_ML = 250;
const EXERCISES = ["Walking", "Running", "Cycling", "Yoga", "Gym workout", "Cricket", "Badminton", "Dancing", "Swimming"];
type DayData = {
  entries: any[];
  totals: Record<string, number | null>;
  exercise: any[];
  exercise_kcal: number;
  water_ml: number;
  day_goals?: { kcal?: number };
  activity?: { provider: string; steps: number | null; active_kcal: number | null };
};
// A new food whose save failed, kept so it can be sent again under the same ID.
type Unsaved = { body: NewEntry; shown: any; text: string };
const EMPTY_DAY: DayData = { entries: [], totals: {}, exercise: [], exercise_kcal: 0, water_ml: 0 };

/* Goal − Food + Exercise = Remaining, the MyFitnessPal line. */
function Budget({ goal, food, exercise, hidden }: { goal: number; food: number | null; exercise: number; hidden: boolean }) {
  const { c } = useTheme();
  const { fontScale } = useWindowDimensions();
  if (hidden)
    return (
      <Section>
        <Row title="Numbers are hidden" subtitle="Turn them back on in More." />
      </Section>
    );
  const left = food == null ? null : goal + exercise - food;
  const parts: [string, string, boolean][] = [
    ["Goal", fmt(goal), false],
    ["Food", fmt(food), false],
    ["Exercise", fmt(exercise), false],
    [left != null && left < 0 ? "Over" : "Remaining", fmt(left == null ? null : Math.abs(left)), true],
  ];
  const ops = ["−", "+", "="];
  const column = fontScale > 1.4;
  return (
    <Section header="Calories remaining">
      <View
        accessible
        accessibilityLabel={`Goal ${fmt(goal)} minus food ${fmt(food)} plus exercise ${fmt(exercise)} equals ${parts[3][0].toLowerCase()} ${parts[3][1]} kilocalories`}
        style={{
          flexDirection: column ? "column" : "row",
          alignItems: column ? "stretch" : "center",
          paddingHorizontal: space.md,
          paddingVertical: space.md,
          gap: column ? space.xs : 0,
        }}
      >
        {parts.map(([label, value, strong], i) => (
          <React.Fragment key={label}>
            <View style={{ flex: column ? undefined : 1, alignItems: column ? "flex-start" : "center", flexDirection: column ? "row" : "column", justifyContent: "space-between" }}>
              <Txt
                v={strong ? "headline" : "body"}
                max={1.3}
                style={{ fontVariant: ["tabular-nums"], color: strong ? c.accentInk : c.ink, fontWeight: strong ? "700" : "500" }}
              >
                {value}
              </Txt>
              <Txt v="caption" tone="ink2" max={1.3}>
                {label}
              </Txt>
            </View>
            {!column && i < 3 && (
              <Txt tone="ink3" style={{ paddingHorizontal: 2, paddingBottom: 14 }}>
                {ops[i]}
              </Txt>
            )}
          </React.Fragment>
        ))}
      </View>
    </Section>
  );
}

function Tracker() {
  const { c, dark } = useTheme();
  const [screen, screenSet] = useState("loading"),
    [remembered, setRemembered] = useState(false),
    [firstGuide, setFirstGuide] = useState(false),
    [p, profile] = useState<Profile | null>(null),
    [foods, setFoods] = useState<Food[]>([]),
    [date, setDate] = useState(day()),
    [stored, setDay] = useState<DayData>(EMPTY_DAY),
    [ahead, setAhead] = useState<Ahead<any>[]>([]),
    [unsaved, setUnsaved] = useState<Unsaved[]>([]),
    [ideas, setIdeas] = useState<any>(null),
    [limit, minutes] = useState("60"),
    // null until loaded: saved meals arrive after Today.
    [saved, setSaved] = useState<SavedMeal[] | null>(null),
    [mine, setMine] = useState<Food[] | null>(null),
    [week, setWeek] = useState<any[] | null>(null),
    [weights, setWeights] = useState<any[]>([]),
    [err, error] = useState(""),
    [note, notice] = useState(""),
    [food, setFood] = useState<Food | undefined>(),
    [edit, setEdit] = useState<any>(),
    [start, logStart] = useState("search"),
    [logMeal, setLogMeal] = useState<string | undefined>(),
    [logSession, setLogSession] = useState(0),
    [w, weight] = useState(""),
    [sel, select] = useState("lunch"),
    [name, setName] = useState(""),
    [ex, setEx] = useState<Record<string, string>>({}),
    [allergy, allergies] = useState(""),
    [adding, setAdding] = useState(false),
    [immersive, setImmersive] = useState(false),
    [logged7, setLogged7] = useState<Set<string>>(new Set()),
    [menuMeal, setMenuMeal] = useState(""),
    [deleting, confirmDelete] = useState(false),
    [busy, working] = useState(false);
  // The day as loaded, plus entries added since (see src/ahead.ts).
  const d = useMemo(() => withAhead(stored, date, ahead), [stored, date, ahead]);
  const opening = useRef(false),
    running = useRef(false),
    mealKey = useRef(""),
    copyKey = useRef(""),
    exKey = useRef("");
  const tabbed = Boolean(p?.onboarded && !["setup", "Guide", "loading", "disconnected"].includes(screen));
  const activeTab = SECTION_OF[screen] || screen;
  const nav = (s: string) => {
    error("");
    notice("");
    confirmDelete(false);
    screenSet(s);
  };
  const run = async (fn: () => Promise<void>) => {
    if (running.current) return;
    running.current = true;
    working(true);
    error("");
    try {
      await fn();
    } catch (e) {
      error((e as Error).message);
    } finally {
      running.current = false;
      working(false);
    }
  };
  // Only the newest load may update the screen, so a slow older reply can't show the wrong day.
  const seq = useRef(0);
  const showDay = useCallback((n: number, v: DayData, on: string) => {
    if (n !== seq.current) return;
    setDay(v);
    setDate(on);
    setAhead((l) => loaded(l, n));
    setUnsaved((l) => l.filter((u) => !v.entries.some((e) => e.id === u.body.id)));
  }, []);
  const loadDay = useCallback(async (on: string) => {
    const n = ++seq.current;
    showDay(n, await api<DayData>("/diary?date=" + on), on);
  }, [showDay]);
  // Saved meals and the food list load after Today's data (see src/startup.ts).
  const [rest] = useState(() =>
    restLoader(api, (r) => {
      if (r.saved) setSaved(r.saved);
      if (r.foods) {
        setFoods(r.foods);
        writeFoodCache(r.foods);
      }
    }),
  );
  const refresh = useCallback(
    async (on: string) => {
      const n = ++seq.current;
      const [pr, v, wl] = await loadToday<Profile, DayData, any[]>(api, on);
      showDay(n, v, on);
      profile(pr);
      allergies(pr.allergies.join(", "));
      setWeights(wl);
      return pr;
    },
    [showDay],
  );
  const boot = useCallback(async () => {
    if (opening.current) return;
    opening.current = true;
    screenSet("loading");
    error("");
    try {
      if (!(await openDiarySession())) {
        screenSet("setup");
        return;
      }
      const cachedFoods = await readFoodCache();
      if (cachedFoods.length) setFoods(cachedFoods);
      // Today's data only. Saved meals and the food list follow once Today is on screen.
      const pr = await refresh(day());
      setRemembered(isDiaryRemembered());
      if (pr.onboarded) {
        setFirstGuide(false);
        screenSet("Today");
      } else {
        // Record the first presentation before opening the tour, including a launch closed mid-guide.
        const visit = await api<{ show_guide: boolean }>("/profile/first-visit", "POST");
        profile({ ...pr, onboarded: true });
        setFirstGuide(visit.show_guide);
        screenSet(visit.show_guide ? "Guide" : "Today");
      }
      // Not awaited. If it fails, the screens that list saved meals ask again and say so.
      rest.ensure().catch(() => undefined);
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) {
        await closeDiarySession();
        profile(null);
        screenSet("setup");
      } else {
        error((e as Error).message);
        screenSet("disconnected");
      }
    } finally {
      opening.current = false;
    }
  }, [refresh, rest]);
  useEffect(() => {
    boot();
  }, [boot]);
  useEffect(() => {
    void sweepClips();
  }, []);
  // Keep Today current across midnight; a selected historical diary stays on its date.
  useEffect(() => {
    if (!p) return;
    const reload = () =>
      refresh(screen === "Today" ? day() : date).then(
        // The connection is back, so an earlier message that it was gone no longer applies.
        () => error((v) => (v === UNREACHABLE ? "" : v)),
        (e) => error(e.message),
      );
    const sub = AppState.addEventListener("change", (s) => {
      if (s === "active") void reload();
    });
    const midnight = new Date();
    midnight.setHours(24, 0, 0, 100);
    const timer = screen === "Today" ? setTimeout(reload, midnight.getTime() - Date.now()) : undefined;
    return () => { sub.remove(); clearTimeout(timer); };
  }, [p, screen, date, refresh]);
  useEffect(() => {
    let live = true;
    if (screen === "Ideas") {
      setIdeas(null);
      api("/suggestions?date=" + day() + "&minutes=" + limit)
        .then((v) => live && setIdeas(v))
        .catch((e) => live && error(e.message));
    }
    if (screen === "Progress") {
      setWeek(null);
      Promise.all([api("/progress?date=" + day()), api("/weights")])
        .then(([v, wl]) => {
          if (live) {
            setWeek(v);
            setWeights(wl);
          }
        })
        .catch((e) => live && error(e.message));
    }
    if (screen === "Today") {
      api<any[]>("/progress?date=" + day())
        .then((v) => live && setLogged7(new Set(v.filter((x) => x.entries.length).map((x) => x.date))))
        .catch(() => undefined);
    }
    if (screen === "MyFoods") {
      setMine(null);
      api<Food[]>("/foods/mine")
        .then((v) => live && setMine(v))
        .catch((e) => live && error(e.message));
    }
    return () => {
      live = false;
    };
  }, [screen, limit, d.entries.length]);
  // These screens list saved meals: join the load still running, or ask again if it failed.
  useEffect(() => {
    if (p && saved === null && (screen === "More" || screen === "Meals"))
      rest.ensure().catch((e) => error(e.message));
  }, [p, saved, screen, rest]);
  /* Go to a screen with fresh data for a day, then say what happened. Entries the server has just
     saved show at once; reloading the day behind them can't undo that, so its failure isn't news. */
  const show = async (s: string, on: string, msg = "", saved: any[] = []) => {
    nav(s);
    if (saved.length) {
      const n = seq.current;
      setAhead((l) => saved.reduce((list, e) => put(list, e, n), l));
      notice(msg);
      refresh(on).catch(() => undefined);
      return;
    }
    await refresh(on);
    notice(msg);
  };
  /* Show a new entry at once and save it behind the screen. The server's copy then replaces it. If
     the save fails, the entry comes off again and can be resent under the same ID, never twice. */
  const addEntry = async (body: NewEntry, shown: any) => {
    const owner = current()?.user_id;
    const before = seq.current;
    setUnsaved((l) => l.filter((u) => u.body.id !== body.id));
    setAhead((l) => put(l, shown));
    try {
      const entry = await resendIfDropped(() => api("/diary", "POST", body));
      if (current()?.user_id !== owner) return;
      const n = seq.current;
      setAhead((l) => put(l, entry, n));
      notice("Added " + shown.name + " to " + mealName(body.meal));
      // Unless another day is being opened, whose load this would replace.
      if (n === before) refresh(body.date).catch(() => undefined);
    } catch (e) {
      if (current()?.user_id !== owner) return;
      setAhead((l) => drop(l, body.id));
      setUnsaved((l) => [...l, { body, shown, text: shown.name + " isn’t saved yet. " + (e as Error).message }]);
    }
  };
  /* Opening an entry or saving a meal from it needs the server's copy. */
  const needSaved = (ids: string[]) => {
    if (ahead.some((a) => a.saved === undefined && ids.includes(a.entry.id)))
      throw Error("Still saving. Try again in a moment.");
  };
  const log = (s = "search", f?: Food, e?: any, meal?: string) => {
    setLogSession((n) => n + 1);
    setEdit(e);
    setFood(f);
    logStart(s);
    setLogMeal(meal);
    nav("Log");
  };
  const prefs = async (data: Partial<Profile>) => {
    profile(await api("/profile", "PUT", data));
  };
  const clear = () => {
    profile(null);
    setFoods([]);
    setDay(EMPTY_DAY);
    setAhead([]);
    setUnsaved([]);
    setDate(day());
    rest.cancel();
    setSaved(null);
    setWeek(null);
    setWeights([]);
    setIdeas(null);
    setEdit(undefined);
    setFood(undefined);
    weight("");
    setName("");
    allergies("");
    mealKey.current = "";
    nav("setup");
  };
  const logSaved = async (id: string, meal: string) => {
    mealKey.current ||= Crypto.randomUUID();
    const r = await api<any[]>("/saved-meals/" + id + "/log", "POST", {
      id: mealKey.current,
      date,
      meal,
    });
    mealKey.current = "";
    await show("Diary", date, "Added to " + mealName(meal), r);
  };
  const copyYesterday = async (meal: string) => {
    copyKey.current ||= Crypto.randomUUID();
    const r = await api<any[]>("/diary/copy", "POST", {
      id: copyKey.current,
      from_date: shift(date, -1),
      to_date: date,
      meal,
    });
    copyKey.current = "";
    await show("Diary", date, `Copied ${r.length} ${r.length === 1 ? "item" : "items"} to ${mealName(meal)}`, r);
  };
  const setWater = async (ml: number) => {
    const r = await api<any>("/water", "PUT", { date, ml: Math.max(0, ml) });
    setDay((v) => ({ ...v, water_ml: r.water_ml }));
  };
  const reopen = async (id: string) => {
    needSaved([id]);
    const e = await api("/diary/" + id);
    // Cooks, quick adds and package labels are not in the dish list, so ask for the exact food.
    const f =
      foods.find((x) => x.id === e.food_id) ||
      (await api<Food>(
        "/foods/item/" + encodeURIComponent(e.food_id) + "?diary_entry_id=" + encodeURIComponent(id),
      ));
    log("portion", f, e);
  };
  const exportData = async () => {
    const data = await api("/account/export");
    const text = JSON.stringify(data, null, 2);
    if (Platform.OS === "web") {
      const url = URL.createObjectURL(new Blob([text], { type: "application/json" }));
      const a = document.createElement("a");
      a.href = url;
      a.download = "calorie-tracker-export.json";
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 2000);
    } else {
      const file = new LocalFile(
        Paths.cache,
        "calorie-tracker-export-" + Crypto.randomUUID() + ".json",
      );
      try {
        file.create();
        file.write(text);
        await shareAsync(file.uri, {
          mimeType: "application/json",
          dialogTitle: "Export AI Calorie Tracker data",
        });
      } finally {
        if (file.exists) file.delete();
      }
    }
  };
  // Tabs always respond at once; the day's data reloads behind them.
  const tab = (k: string) => {
    if (k === "Add") return setAdding(true);
    nav(k);
    if (k === "Today" || k === "Diary")
      refresh(k === "Today" ? day() : date).catch((e) => error(e.message));
  };
  useEffect(() => {
    if (Platform.OS !== "android" || !tabbed || screen === "Today") return;
    const listener = BackHandler.addEventListener("hardwareBackPress", () => {
      tab(SECTION_OF[screen] || "Today");
      return true;
    });
    return () => listener.remove();
  });
  const alerts = (
    <>
      {!!note && <Banner text={note} onClose={() => notice("")} />}
      {!!err && <Banner error text={err} onClose={() => error("")} />}
      {unsaved.map((u) => (
        <Banner
          key={u.body.id}
          error
          text={u.text}
          action={{ label: "Try again", onPress: () => void addEntry(u.body, u.shown) }}
          onClose={() => setUnsaved((l) => l.filter((v) => v !== u))}
        />
      ))}
    </>
  );
  const hide = !!p?.hide_numbers;
  const goal = d.day_goals?.kcal ?? p?.targets?.kcal ?? 0;
  const eaten = d.totals.kcal ?? (d.entries.length ? null : 0);
  const mealKcal = (m: string) => {
    const rows = d.entries.filter((e) => e.meal === m);
    return rows.some((e) => e.nutrients.kcal == null) ? null : rows.reduce((t, e) => t + e.nutrients.kcal, 0);
  };
  const water = (
    <Row
      title={num(d.water_ml) + " ml"}
      subtitle={(() => {
        const g = +(d.water_ml / GLASS_ML).toFixed(1);
        return `${g} ${g === 1 ? "glass" : "glasses"} of ${GLASS_ML} ml`;
      })()}
      leading={<Icon name="water" color={c.accentInk} weight={2} />}
      trailing={
        <View style={{ flexDirection: "row", gap: space.sm }}>
          <IconButton
            icon="minus"
            label={"Remove a glass of water"}
            disabled={busy || d.water_ml <= 0}
            onPress={() => run(() => setWater(d.water_ml - GLASS_ML))}
          />
          <IconButton
            icon="plus"
            label={"Add a glass of water"}
            disabled={busy}
            onPress={() => run(() => setWater(d.water_ml + GLASS_ML))}
          />
        </View>
      }
    />
  );
  let body: React.ReactNode = null;

  if (screen === "loading")
    body = (
      <Screen>
        <View style={{ paddingTop: 120, alignItems: "center" }}>
          <Working text="Opening your diary…" />
        </View>
      </Screen>
    );
  else if (screen === "disconnected")
    body = (
      <Screen footer={<Button kind="filled" label="Try again" onPress={boot} />}>
        <Empty
          title="Couldn’t open the diary"
          text={err || "The diary service didn’t answer. Check the connection, then try again."}
        />
      </Screen>
    );
  else if (screen === "setup")
    body = sb ? <Setup signInOnly done={boot} /> : (
      <Screen title="Your diary">
        <Button kind="filled" label="Start a new local diary" onPress={boot} />
      </Screen>
    );
  else if (p && screen === "Guide")
    body = <UserGuide finish={() => nav(firstGuide ? "Today" : "More")} />;
  else if (p && screen === "Today") {
    const latest = weights[0];
    const glasses = +(d.water_ml / GLASS_ML).toFixed(1);
    body = (
      <Screen>
        {alerts}
        {date === day() ? (
          <TodayDashboard
            today={date}
            syncedActivity={d.activity}
            logged={logged7}
            goal={goal}
            food={eaten}
            nutrients={{ protein: d.totals.protein, carbs: d.totals.carbs, fiber: d.totals.fiber }}
            exercise={d.exercise_kcal}
            minutes={d.exercise.reduce((total, entry) => total + entry.minutes, 0)}
            hidden={hide}
            onDay={(on) => run(() => show("Diary", on))}
            onExercise={() => nav("Exercise")}
            onIdeas={() => nav("Ideas")}
            action={p.cook_video ? <Button kind="filled" icon="video" label={p.cook_demo ? "Record my cooking (demo)" : "Record my cooking"} onPress={() => nav("Cook")} /> : undefined}
          />
        ) : <Working text="Loading today’s diary…" />}
        <MacroCards totals={d.totals} goals={goal ? p.targets : null} hidden={hide} />
        <ScanCTA onPress={() => log("scan")} />
        <Tiles
          items={[
            { icon: "search", label: "Search food", onPress: () => log("search") },
            { icon: "barcode", label: "Barcode", onPress: () => log("barcode") },
            { icon: "bolt", label: "Quick add", onPress: () => log("quick") },
          ]}
        />
        <View style={{ gap: space.sm }}>
          <Txt v="title2" header style={{ paddingHorizontal: space.xs }}>
            Meals
          </Txt>
          {meals.map((m) => {
            const rows = d.entries.filter((e) => e.meal === m);
            const sum = (k: string) => rows.reduce((t, e) => t + (e.nutrients[k] || 0), 0);
            return (
              <MealCard
                key={m}
                title={mealName(m)}
                items={rows.map((e) => e.name)}
                kcal={mealKcal(m)}
                macros={{ carbs: sum("carbs"), protein: sum("protein"), fat: sum("fat") }}
                hidden={hide}
                onPress={() => run(() => show("Diary", day()))}
                onAdd={() => log("search", undefined, undefined, m)}
              />
            );
          })}
        </View>
        <View style={{ flexDirection: "row", gap: space.sm }}>
          <StatCard
            icon="water"
            title="Water"
            value={num(d.water_ml) + " ml"}
            detail={`${glasses} ${glasses === 1 ? "glass" : "glasses"}`}
            action={
              <View style={{ flexDirection: "row", gap: space.sm }}>
                <IconButton
                  icon="minus"
                  label="Remove a glass of water"
                  disabled={busy || d.water_ml <= 0}
                  onPress={() => run(() => setWater(d.water_ml - GLASS_ML))}
                />
                <IconButton
                  icon="plus"
                  label="Add a glass of water"
                  disabled={busy}
                  onPress={() => run(() => setWater(d.water_ml + GLASS_ML))}
                />
              </View>
            }
          />
        </View>
        <StatCard
          icon="scale"
          title="Weight"
          value={latest && !hide ? Number(latest.weight_kg).toFixed(1) + " kg" : latest ? "Logged" : "—"}
          detail={latest ? "Last logged " + dayName(latest.date) : "Tap to log your weight"}
          onPress={() => nav("Progress")}
        />
      </Screen>
    );
  } else if (p && screen === "Diary") {
    body = (
      <Screen large title="Diary">
        <View
          style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between" }}
        >
          <IconButton
            icon="back"
            label="Previous day"
            disabled={busy}
            onPress={() => run(() => loadDay(shift(date, -1)))}
          />
          <View style={{ alignItems: "center", flex: 1 }}>
            <Txt v="headline" center live>
              {dayName(date)}
            </Txt>
            {date !== day() && (
              <Button small kind="plain" center label="Go to today" onPress={() => run(() => loadDay(day()))} />
            )}
          </View>
          <IconButton
            icon="chevron"
            label="Next day"
            disabled={busy}
            onPress={() => run(() => loadDay(shift(date, 1)))}
          />
        </View>
        {alerts}
        {(goal > 0 || hide) && <Budget goal={goal} food={eaten} exercise={d.exercise_kcal} hidden={hide} />}
        {meals.map((m) => {
          const rows = d.entries.filter((e) => e.meal === m);
          const k = mealKcal(m);
          return (
            <Section
              key={m}
              header={mealName(m) + (rows.length && !hide ? " · " + fmt(k) + " kcal" : "")}
              accessory={
                <IconButton icon="more" label={"More for " + mealName(m)} onPress={() => setMenuMeal(m)} />
              }
            >
              {rows.map((e) => (
                <Row
                  key={e.id}
                  title={e.name}
                  subtitle={e.basis === "Quick add" ? "Quick add" : num(e.grams) + " g"}
                  value={hide ? undefined : fmt(e.nutrients.kcal)}
                  label={
                    e.name +
                    ", " +
                    (e.basis === "Quick add" ? "quick add" : num(e.grams) + " g") +
                    (hide ? "" : ", " + num(e.nutrients.kcal) + " kcal")
                  }
                  onPress={() => run(() => reopen(e.id))}
                />
              ))}
              <Row
                action
                title="Add food"
                label={"Add food to " + mealName(m)}
                leading={<Icon name="plus" color={c.accentInk} weight={2.2} />}
                onPress={() => log("search", undefined, undefined, m)}
              />
            </Section>
          );
        })}
        <Section
          header={"Exercise" + (d.exercise.length && !hide ? " · " + fmt(d.exercise_kcal) + " kcal" : "")}
          footer={d.exercise.length ? "Calories burned are added to the day’s goal." : undefined}
        >
          {d.exercise.map((x) => (
            <Row
              key={x.id}
              title={x.name}
              subtitle={num(x.minutes) + " min"}
              value={hide ? undefined : fmt(x.kcal)}
              trailing={
                <IconButton
                  icon="trash"
                  label={"Remove " + x.name}
                  disabled={busy}
                  onPress={() =>
                    run(async () => {
                      await api("/exercise/" + x.id, "DELETE");
                      await loadDay(date);
                    })
                  }
                />
              }
            />
          ))}
          <Row
            action
            title="Add exercise"
            leading={<Icon name="plus" color={c.accentInk} weight={2.2} />}
            onPress={() => nav("Exercise")}
          />
        </Section>
        <Section header="Water">{water}</Section>
        <Section>
          <Row title="Nutrition" subtitle="Calories, macros and nutrients for the day" onPress={() => nav("Nutrition")} />
        </Section>
        <Txt v="footnote" tone="ink2" center>
          Tap an entry to change the amount or remove it.
        </Txt>
      </Screen>
    );
  } else if (p && screen === "Micronutrients") {
    body = (
      <Micronutrients
        date={date}
        hide={hide}
        changed={d.entries.map((e: any) => e.id + e.grams + e.oil + e.food_id).join()}
        back={{ label: "Nutrition", onPress: () => nav("Nutrition") }}
      />
    );
  } else if (p && screen === "Nutrition") {
    const t = d.totals;
    const energy = 4 * (t.protein || 0) + 4 * (t.carbs || 0) + 9 * (t.fat || 0);
    // One food that leaves a nutrient out shouldn't hide what the others list.
    const listed = (k: string, unit: string) => {
      if (t[k] != null) return num(t[k]) + " " + unit;
      const some = listedTotal(d.entries, k);
      return some == null ? "Unknown" : "at least " + num(some) + " " + unit;
    };
    body = (
      <Screen title="Nutrition" back={{ label: "Diary", onPress: () => nav("Diary") }}>
        <Txt v="headline" center>
          {dayName(date)}
        </Txt>
        {hide ? (
          <Empty title="Numbers are hidden" text="Turn them back on in More to see the day’s nutrition." />
        ) : (
          <>
            <Section header="Calories" footer={goal > 0 && d.exercise_kcal ? "The goal includes " + fmt(d.exercise_kcal) + " kcal of exercise." : undefined}>
              {goal > 0 && <Row title="Goal" value={fmt(goal + d.exercise_kcal) + " kcal"} />}
              <Row title="Food" value={fmt(eaten) + " kcal"} />
              {meals.map((m) => {
                const k = mealKcal(m);
                return (
                  <Row
                    key={m}
                    title={"   " + mealName(m)}
                    value={
                      fmt(k) + " kcal" + (eaten && k != null ? " · " + Math.round((k / eaten) * 100) + "%" : "")
                    }
                  />
                );
              })}
              {goal > 0 && <Row
                title={eaten != null && eaten > goal + d.exercise_kcal ? "Over" : "Remaining"}
                value={fmt(eaten == null ? null : Math.abs(goal + d.exercise_kcal - eaten)) + " kcal"}
              />}
            </Section>
            <Section header="Macros" footer="Percent is each macro’s share of the energy from protein, carbs and fat.">
              {(
                [
                  ["carbs", "Carbohydrate", 4],
                  ["fat", "Fat", 9],
                  ["protein", "Protein", 4],
                ] as const
              ).map(([k, l, per]) => (
                <View key={k} style={{ paddingHorizontal: space.lg, paddingVertical: space.md, gap: space.sm }}>
                  <View style={{ flexDirection: "row", justifyContent: "space-between", gap: space.md }}>
                    <Txt>
                      {l}
                      {energy && t[k] != null ? (
                        <Txt tone="ink2"> · {Math.round(((t[k] as number) * per * 100) / energy)}%</Txt>
                      ) : null}
                    </Txt>
                    <Txt tone="ink2" style={{ fontVariant: ["tabular-nums"] }}>
                      {num(t[k])}
                      {p.targets?.[k] ? " of " + num(p.targets[k]) : ""} g
                    </Txt>
                  </View>
                  <Meter value={t[k] ?? null} goal={p.targets?.[k] || 0} />
                </View>
              ))}
            </Section>
            <Section header="Nutrients" footer="Totals from logged foods. “At least” means some of them don’t list it. Many recipes leave out added salt, so sodium is often higher.">
              <Row title="Fibre" value={listed("fiber", "g")} />
              <Row title="Sugars" value={listed("sugar", "g")} />
              <Row title="Sodium" value={listed("sodium", "mg")} />
              <Row title="Micronutrients" subtitle="Vitamins, minerals and daily limits" onPress={() => nav("Micronutrients")} />
            </Section>
          </>
        )}
      </Screen>
    );
  } else if (p && screen === "Exercise") {
    body = (
      <Screen
        title="Add exercise"
        back={{ label: "Diary", onPress: () => nav("Diary") }}
        footer={
          <Button
            kind="filled"
            label="Add exercise"
            busy={busy}
            onPress={() =>
              run(async () => {
                const mins = Number(ex.minutes),
                  kcal = Number(ex.kcal);
                if (!(ex.name || "").trim()) throw Error("Enter the exercise.");
                if (!ex.minutes || !(mins > 0)) throw Error("Enter how many minutes.");
                if (!ex.kcal || !(kcal >= 0)) throw Error("Enter the calories burned.");
                exKey.current ||= Crypto.randomUUID();
                await api("/exercise", "POST", {
                  id: exKey.current,
                  date,
                  name: ex.name.trim(),
                  minutes: mins,
                  kcal,
                });
                exKey.current = "";
                setEx({});
                await show("Diary", date, "Added " + ex.name.trim());
              })
            }
          />
        }
      >
        {alerts}
        <View style={{ flexDirection: "row", flexWrap: "wrap", gap: space.sm }}>
          {EXERCISES.map((v) => (
            <Button
              key={v}
              small
              kind={ex.name === v ? "filled" : "gray"}
              label={v}
              onPress={() => setEx((s) => ({ ...s, name: v }))}
            />
          ))}
        </View>
        <Section footer={"Use the calories from your watch, phone or the machine. They’re added to " + (date === day() ? "today’s" : "the day’s") + " goal, as in MyFitnessPal."}>
          <Field label="Exercise" stacked value={ex.name || ""} placeholder="Evening walk" set={(v) => setEx((s) => ({ ...s, name: v }))} />
          <Field label="Minutes" numeric unit="min" value={ex.minutes || ""} set={(v) => setEx((s) => ({ ...s, minutes: v }))} />
          <Field label="Calories burned" numeric unit="kcal" value={ex.kcal || ""} set={(v) => setEx((s) => ({ ...s, kcal: v }))} />
        </Section>
      </Screen>
    );
  } else if (p && screen === "Log")
    body = (
      <Logger
        key={logSession}
        initial={food}
        edit={edit}
        profile={p}
        start={start}
        meal={logMeal}
        date={date}
        allFoods={foods}
        savedMeals={saved}
        loadSavedMeals={rest.ensure}
        onLogSaved={(id, m) => run(() => logSaved(id, m))}
        onAdd={(body, shown) => {
          nav("Diary");
          void addEntry(body, shown);
        }}
        onLogged={(entry) => {
          const n = seq.current;
          setAhead((l) => put(l, entry, n));
        }}
        onDone={(s, entry) => run(() => show("Diary", date, s, entry ? [entry] : []))}
        onImmersive={setImmersive}
      />
    );
  else if (p && screen === "Cook")
    body = (
      <Cook
        profile={p}
        onDone={(s) => run(() => show("Diary", day(), s))}
        onSizes={() => nav("Calibration")}
        onAge={() => nav("Targets")}
        onConsent={(cook_consent) => profile({ ...p, cook_consent })}
      />
    );
  else if (p && screen === "Ideas")
    body = (
      <Screen
        title="Meal ideas"
        back={{ label: "More", onPress: () => nav("More") }}
      >
        <Txt tone="ink2">
          {DIETS[p.diet] + (p.allergies.length ? " · no " + p.allergies.join(", ") : "")}
        </Txt>
        {alerts}
        <Segmented
          label="Cooking time"
          options={[
            { value: "15", label: "15 min" },
            { value: "30", label: "30 min" },
            { value: "60", label: "1 hour" },
          ]}
          value={limit}
          onChange={minutes}
        />
        {!ideas ? (
          <Working text="Finding dishes that fit what’s left today…" />
        ) : !ideas.items.length ? (
          <Empty
            title="No ideas for now"
            text={ideas.reason || "Nothing fits these filters and what’s left of today’s target."}
          />
        ) : (
          <Section
            footer={
              (ideas.items.some((f: Food) => f.review !== "dietitian reviewed")
                ? "These recipes are awaiting dietitian review. "
                : "") + ideas.note
            }
          >
            {ideas.items.map((f: Food) => (
              <Row
                key={f.id}
                title={f.name}
                subtitle={
                  f.minutes +
                  " min" +
                  (hide ? "" : " · " + fmt(f.nutrients?.kcal) + " kcal")
                }
                onPress={() => {
                  setDate(day());
                  log("portion", f);
                }}
              />
            ))}
          </Section>
        )}
      </Screen>
    );
  else if (p && screen === "SaveMeal") {
    const items = d.entries.filter((e) => e.meal === sel);
    body = (
      <Screen
        title="Save as a meal"
        back={{ label: "Diary", onPress: () => nav("Diary") }}
        footer={
          <Button
            kind="filled"
            label="Save meal"
            busy={busy}
            disabled={!items.length || !name.trim()}
            onPress={() =>
              run(async () => {
                needSaved(items.map((e) => e.id));
                await api("/saved-meals", "POST", {
                  id: Crypto.randomUUID(),
                  entries: items.map((e) => e.id),
                  name: name.trim(),
                });
                const updatedSaved = await api<SavedMeal[]>("/saved-meals").catch(() => null);
                if (updatedSaved) setSaved(updatedSaved);
                setName("");
                await show("Diary", date, "Saved “" + name.trim() + "”. Find it under My meals when you add food.");
              })
            }
          />
        }
      >
        {alerts}
        <Txt tone="ink2">
          Keep these foods, portions and oil together, then add them again in one tap from My meals.
        </Txt>
        <Segmented
          label="Meal"
          options={meals.map((m) => ({ value: m, label: mealName(m) }))}
          value={sel}
          onChange={select}
        />
        <Section header="In this meal">
          {items.length ? (
            items.map((e) => (
              <Row key={e.id} title={e.name} value={num(e.grams) + " g"} />
            ))
          ) : (
            <Row title={"Nothing logged for " + mealName(sel) + " on this day"} />
          )}
        </Section>
        <Section>
          <Field label="Name" value={name} set={setName} placeholder="Weekday lunch" />
        </Section>
      </Screen>
    );
  } else if (p && screen === "Library")
    body = <Library back={() => nav("More")} select={(f) => log("portion", f)} />;
  else if (p && ["Connections","PhotoPlus","Voice"].includes(screen))
    body = <Addons key={screen} mode={screen} date={date} onAge={() => nav("Targets")} onVoiceConsent={(voice_consent) => profile({ ...p, voice_consent })} back={() => run(() => show("Diary",date))} done={() => run(() => show("Diary",date,"Foods added"))}/>;
  else if (p && screen === "More")
    body = (
      <Screen large title="More">
        {alerts}
        <Section><Row title="User guide" onPress={() => { setFirstGuide(false); nav("Guide"); }} /></Section>
        <Section header="Add-ons">
          <Row title="Meal planner, grocery list and more" onPress={() => run(() => openAddons(date,"plan"))} chevron/>
          <Row title="Health connections" subtitle="Fitbit, Apple Health and Android Health Connect" onPress={() => nav("Connections")} chevron/>
          <Row title="Premium meal scan" onPress={() => nav("PhotoPlus")} chevron/>
          <Row title="Voice log" onPress={() => nav("Voice")} chevron/>
          <Row
            title={!p.cook_video ? "Home cooking" : p.cook_demo ? "Record my cooking (demo)" : "Record my cooking"}
            subtitle={!p.cook_video ? "List what went in the pot" : p.cook_demo ? "Try the screens; no AI looks at the video" : "Film the pot; the app lists what went in"}
            leading={<Icon name="cook" color={c.accentInk} weight={2} />}
            onPress={() => nav("Cook")}
          />
          <Row
            title="Meal ideas"
            subtitle="Dishes that fit what’s left today"
            leading={<Icon name="ideas" color={c.accentInk} weight={2} />}
            onPress={() => nav("Ideas")}
          />
        </Section>
        <Section header="My lists">
          <Row title="Food library" subtitle="Browse foods by USDA food group" onPress={() => nav("Library")} />
          <Row title="My foods" onPress={() => nav("MyFoods")} />
          <Row title="Saved meals" value={saved ? String(saved.length) : undefined} onPress={() => nav("Meals")} />
        </Section>
        <Section header="Goals">
          <Row
            title="Diet and calorie goal"
            value={DIETS[p.diet] + (p.targets?.kcal && !hide ? " · " + fmt(p.targets.kcal) : "")}
            onPress={() => nav("Targets")}
          />
          <Row
            title="Katori and roti sizes"
            value={p.portions.katori + " g · " + p.portions.roti + " g"}
            onPress={() => nav("Calibration")}
          />
        </Section>
        <Section
          header="Allergies"
          footer="Ideas can screen for milk, wheat, egg, fish, peanut, tree nut, soy, sesame, shellfish and mustard. Always check the label."
        >
          <Field
            label="Exclude"
            value={allergy}
            set={allergies}
            placeholder="milk, peanut"
          />
          <Row
            action
            title="Save allergies"
            onPress={() =>
              run(async () => {
                await prefs({
                  allergies: allergy
                    .split(",")
                    .map((v) => v.trim())
                    .filter(Boolean),
                });
                notice("Allergies saved");
              })
            }
          />
        </Section>
        <Section header="Chai quick-add">
          <SwitchRow
            label="Milk in quick-add chai"
            value={p.chai_milk}
            set={(v) => run(() => prefs({ chai_milk: v }))}
          />
          <SwitchRow
            label="Sugar in quick-add chai"
            value={p.chai_sugar}
            set={(v) => run(() => prefs({ chai_sugar: v }))}
          />
        </Section>
        <Section header="Tracking and privacy">
          {canRememberDiary && (
            <SwitchRow
              label="Remember this diary in this browser"
              detail="Use this on a personal device to reopen your diary after closing the tab."
              value={remembered}
              set={(value) => run(async () => {
                rememberDiary(value);
                setRemembered(isDiaryRemembered());
              })}
            />
          )}
          <SwitchRow
            label="Hide calorie and macro numbers"
            detail="Keep logging meals without seeing figures."
            value={p.hide_numbers}
            set={(v) => run(() => prefs({ hide_numbers: v }))}
          />
          <SwitchRow
            label="Share confirmed photos for training"
            detail="Off by default. Turning it off removes shared photos from storage and future training. Models already trained may keep their effect."
            value={p.share_photos}
            set={(v) => run(() => prefs({ share_photos: v }))}
          />
          <SwitchRow
            label="Remember my dishes from photos"
            detail="Private to this account. Turning it off deletes its fingerprints."
            value={p.memory}
            set={(v) => run(() => prefs({ memory: v }))}
          />
          {!!p.cook_consent && (
            <SwitchRow
              label="Analyze my cooking videos"
              detail="Turning it off stops uploads and deletes clips waiting on this phone. You’re asked again before the next one."
              value
              set={() =>
                run(async () => {
                  await api("/cook/consent", "DELETE");
                  await forgetClips();
                  profile({ ...p, cook_consent: undefined });
                })
              }
            />
          )}
          {!!p.voice_consent && (
            <SwitchRow
              label="Voice entries with AI"
              detail="Turning it off stops sending your voice and words to ElevenLabs and Anthropic. You’re asked again before the next one."
              value
              set={() =>
                run(async () => {
                  await api("/voice/consent", "DELETE");
                  profile({ ...p, voice_consent: undefined });
                })
              }
            />
          )}
        </Section>
        <Section header="Your data">
          <Row action title="Export my data" onPress={() => run(exportData)} />
          <Row
            action
            title="Sign out"
            onPress={() =>
              run(async () => {
                await forgetClips();
                await closeDiarySession();
                clear();
              })
            }
          />
          <Row
            action
            title="Delete account"
            onPress={() => confirmDelete(true)}
          />
        </Section>
        {deleting && (
          <Section
            header="Delete your account?"
            footer="This removes your diary, photos, personal memory and the step counts saved on this device. You can’t undo this."
          >
            <Row
              action
              title="Delete account permanently"
              leading={<Icon name="trash" color={c.accentInk} />}
              onPress={() =>
                run(async () => {
                  const owner = current()?.user_id;
                  await api("/account", "DELETE");
                  if (owner) await forgetSteps(owner).catch(() => undefined);
                  await forgetClips();
                  await closeDiarySession();
                  clear();
                })
              }
            />
            <Row action title="Keep my account" onPress={() => confirmDelete(false)} />
          </Section>
        )}
        <Txt v="footnote" tone="ink2">
          Food values from USDA FoodData Central. Packaged food data from Open Food Facts
          (ODbL). Recipes are awaiting dietitian review. Not medical advice.
        </Txt>
      </Screen>
    );
  else if (p && screen === "MyFoods")
    body = (
      <Screen
        title="My foods"
        back={{ label: "More", onPress: () => nav("More") }}
        footer={<Button kind="filled" icon="plus" label="Create a food" onPress={() => log("create")} />}
      >
        {alerts}
        {!mine ? (
          <Working text="Loading your foods…" />
        ) : !mine.length ? (
          <Empty
            title="No foods of your own yet"
            text="Create a food for something that isn’t in the list, like a family recipe or a local brand. Package labels you enter after a barcode scan appear here too."
          />
        ) : (
          <Section footer="Removing a food keeps it in past diary entries.">
            {mine.map((f) => (
              <Row
                key={f.id}
                title={f.name}
                subtitle={(f.serving_label || "1 " + f.unit) + ", " + num(f.default_g) + " g" + (hide ? "" : " · " + fmt(f.serving_kcal) + " kcal")}
                trailing={
                  <IconButton
                    icon="trash"
                    label={"Remove " + f.name}
                    disabled={busy}
                    onPress={() =>
                      run(async () => {
                        await api("/foods/mine/" + encodeURIComponent(f.id), "DELETE");
                        setMine(await api<Food[]>("/foods/mine"));
                      })
                    }
                  />
                }
              />
            ))}
          </Section>
        )}
      </Screen>
    );
  else if (p && screen === "Meals")
    body = (
      <Screen title="Saved meals" back={{ label: "More", onPress: () => nav("More") }}>
        {alerts}
        {!saved ? (
          <Working text="Loading saved meals…" />
        ) : !saved.length ? (
          <Empty
            title="No saved meals yet"
            text="In the Diary, tap More next to a meal and choose Save as a meal."
          />
        ) : (
          <Section footer="Add a saved meal from My meals when you add food.">
            {saved.map((m) => (
              <Row
                key={m.id}
                title={m.name}
                trailing={
                  <Button
                    small
                    kind="plain"
                    label="Remove"
                    a11y={"Remove " + m.name}
                    onPress={() =>
                      run(async () => {
                        await api("/saved-meals/" + m.id, "DELETE");
                        setSaved(await api("/saved-meals"));
                      })
                    }
                  />
                }
              />
            ))}
          </Section>
        )}
      </Screen>
    );
  else if (p && screen === "Calibration")
    body = (
      <Calibration
        initial={p.portions}
        back={{ label: "More", onPress: () => nav("More") }}
        done={() => run(() => show("More", date, "Kitchen sizes saved"))}
      />
    );
  else if (p && screen === "Targets")
    body = (
      <Setup
        signed
        initial={p}
        back={{ label: "More", onPress: () => nav("More") }}
        done={() => run(() => show("More", date, "Goals saved"))}
      />
    );
  else if (p && screen === "Progress")
    body = (
      <Screen large title="Progress">
        {alerts}
        <Section header="Weight">
          <Field numeric label="Today" unit="kg" value={w} set={weight} />
          <Row
            action
            title="Log weight"
            onPress={() =>
              run(async () => {
                const kg = Number(w);
                if (!w.trim() || !Number.isFinite(kg))
                  throw Error("Enter your weight in kilograms.");
                await api("/weights", "PUT", { date: day(), kg });
                setWeights(await api("/weights"));
                weight("");
                notice("Weight logged");
              })
            }
          />
          {weights.slice(0, 10).map((v) => (
            <Row
              key={v.date}
              title={longDate(v.date)}
              value={hide ? "Logged" : Number(v.weight_kg).toFixed(1) + " kg"}
            />
          ))}
        </Section>
        {!week ? (
          <Working text="Loading the week…" />
        ) : (
          <>
            <Section
              header="Calories, last seven days"
              footer={
                hide
                  ? "Bars show days with meals logged."
                  : goal
                    ? "Dashed line: your daily goal of " + fmt(goal) + " kcal, before exercise."
                    : undefined
              }
            >
              <WeekBars
                days={week.map((v) => ({
                  date: v.date,
                  kcal: v.totals.kcal,
                  count: v.entries.length,
                }))}
                target={goal}
                hidden={hide}
              />
            </Section>
            <Section>
              {[...week].reverse().map((v) => (
                <Row
                  key={v.date}
                  title={longDate(v.date)}
                  value={
                    hide
                      ? v.entries.length
                        ? "Logged"
                        : "—"
                      : v.entries.length
                        ? fmt(v.totals.kcal) + " kcal" + (v.exercise_kcal ? " · −" + fmt(v.exercise_kcal) : "")
                        : "—"
                  }
                  onPress={() => run(() => show("Diary", v.date))}
                />
              ))}
            </Section>
          </>
        )}
      </Screen>
    );

  const menuRows = d.entries.filter((e) => e.meal === menuMeal);
  return (
    <SafeAreaView
      edges={["top", "left", "right"]}
      style={{
        flex: 1,
        backgroundColor: immersive && screen === "Log" ? SCAN_BG : c.bg,
      }}
    >
      <StatusBar barStyle={dark || (immersive && screen === "Log") ? "light-content" : "dark-content"} />
      <ChromeContext.Provider value={{ tabBar: tabbed }}>
        <View style={{ flex: 1 }}>{body}</View>
      </ChromeContext.Provider>
      <NumberPadToolbar />
      {tabbed && !(immersive && screen === "Log") && (
        <TabBar
          active={TABS.some((t) => t.key === activeTab) ? activeTab : "Today"}
          onSelect={tab}
        />
      )}
      <Sheet
        visible={adding}
        title={"Add to " + dayName(date).toLowerCase().replace(/^\w/, (s) => s.toUpperCase())}
        onClose={() => setAdding(false)}
        actions={[
          ...(p?.cook_video ? [{ label: p.cook_demo ? "Record my cooking (demo)" : "Record my cooking", icon: "video" as const, detail: p.cook_demo ? "Try the screens. No AI looks at the video" : "Film it. The app lists what went in", onPress: () => nav("Cook") }] : []),
          { label: "Log food", icon: "search", onPress: () => log("search") },
          { label: "Premium meal scan", icon: "scan", onPress: () => nav("PhotoPlus") },
          { label: "Voice log", icon: "search", onPress: () => nav("Voice") },
          { label: "Plan meals and add-ons", icon: "bookmark", onPress: () => run(() => openAddons(date,"plan")) },
          { label: "Health connections", icon: "steps", onPress: () => nav("Connections") },
          { label: "Scan a meal", icon: "scan", detail: "Point the camera at one dish", onPress: () => log("scan") },
          { label: "Barcode scan", icon: "barcode", onPress: () => log("barcode") },
          { label: "Quick add", icon: "bolt", detail: "Calories without a food", onPress: () => log("quick") },
          { label: "Exercise", icon: "flame", onPress: () => nav("Exercise") },
          { label: "Water", icon: "water", detail: "Add a " + GLASS_ML + " ml glass", onPress: () => run(() => setWater(d.water_ml + GLASS_ML).then(() => notice("Added a glass of water"))) },
          { label: "Weight", icon: "scale", onPress: () => nav("Progress") },
          ...(p?.cook_video ? [] : [{ label: "Home cooking", icon: "cook" as const, detail: "List what went in the pot", onPress: () => nav("Cook") }]),
        ]}
      />
      <Sheet
        visible={!!menuMeal}
        title={menuMeal ? mealName(menuMeal) : ""}
        onClose={() => setMenuMeal("")}
        actions={[
          { label: "Quick add", icon: "bolt", onPress: () => log("quick", undefined, undefined, menuMeal) },
          {
            label: "Copy from yesterday",
            icon: "copy",
            detail: "Everything logged for " + (menuMeal ? mealName(menuMeal) : "") + " the day before",
            onPress: () => {
              const m = menuMeal;
              run(() => copyYesterday(m));
            },
          },
          ...(menuRows.length
            ? [
                {
                  label: "Save as a meal",
                  icon: "bookmark",
                  onPress: () => {
                    select(menuMeal);
                    nav("SaveMeal");
                  },
                },
              ]
            : []),
        ]}
      />
    </SafeAreaView>
  );
}

export default function App() {
  const [loaded, err] = useFonts({
    // Inter (SIL Open Font License, docs/licenses/Inter-OFL.txt), vendored so no install is needed.
    Inter: require("./assets/fonts/Inter_400Regular.ttf"),
    InterMedium: require("./assets/fonts/Inter_500Medium.ttf"),
    InterSemi: require("./assets/fonts/Inter_600SemiBold.ttf"),
    InterBold: require("./assets/fonts/Inter_700Bold.ttf"),
    AnekHi: AnekDevanagari_400Regular,
  });
  return (
    <SafeAreaProvider>
      <ThemeProvider>
        {loaded || err ? (
          <Tracker />
        ) : (
          <Text accessibilityLiveRegion="polite" style={{ padding: space.xl }}>
            Opening fitbuds…
          </Text>
        )}
      </ThemeProvider>
    </SafeAreaProvider>
  );
}
