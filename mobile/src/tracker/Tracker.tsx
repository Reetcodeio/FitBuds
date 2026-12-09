import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  AppState,
  BackHandler,
  Image,
  Platform,
  Pressable,
  StyleSheet,
  View,
} from "react-native";
import { SafeAreaProvider, SafeAreaView } from "react-native-safe-area-context";
import { useFonts } from "expo-font";
import * as Crypto from "expo-crypto";
import LegacyApp from "../../App";
import {
  api,
  ApiError,
  current,
  day,
  dayName,
  fmt,
  Food,
  longDate,
  Profile,
  restore,
  sb,
  oauth,
  shift,
  sign,
  signout,
  startLocal,
} from "../client";
import {
  Banner,
  Button,
  Field,
  Icon,
  IconButton,
  Row,
  Screen,
  Section,
  SwitchRow,
  ThemeProvider,
  Txt,
  Working,
} from "../ui";
import { useTheme } from "../theme";
import { Library } from "./Library";
import { Setup } from "../Setup";
import { Logger } from "../Logger";
import { Action, Diary, Entry, Overview, Tap } from "./Overview";

type Tab = "Today" | "Diary" | "Progress" | "More";
type Page = Tab | Action | "tools" | "portion";
const tabs: Tab[] = ["Today", "Diary", "Progress", "More"];
const meals = ["breakfast", "lunch", "dinner", "snacks"];
const rememberKey = "tracker.remember.local";
const webLocal =
  Platform.OS === "web" &&
  !sb &&
  typeof window !== "undefined" &&
  ["localhost", "127.0.0.1", "[::1]"].includes(window.location.hostname);
type Data = {
  p: Profile;
  d: Diary;
  foods: Food[];
  saved: { id: string; name: string }[];
};
const nameOf = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
const errorText = (err: unknown) =>
  err instanceof Error ? err.message : "Couldn’t complete that action.";
function Landing() {
  const { c, appearance, setAppearance } = useTheme();
  const [date, setDate] = useState(day),
    [page, setPage] = useState<Page>("Today"),
    [data, update] = useState<Data | null>(null);
  const [auth, setAuth] = useState(false),
    [email, setEmail] = useState(""),
    [pass, setPass] = useState("");
  const [err, setErr] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);
  const [remember, setRemember] = useState(false),
    [meal, setMeal] = useState<string>(),
    [food, setFood] = useState<Food>(),
    [edit, setEdit] = useState<Entry>();
  const [ideas, setIdeas] = useState<Food[] | null>(null),
    [reason, setReason] = useState(""),
    [week, setWeek] = useState<
      { date: string; entries: Entry[]; totals: Diary["totals"] }[] | null
    >(null);
  const [exercise, setExercise] = useState(""),
    [minutes, setMinutes] = useState(""),
    [kcal, setKcal] = useState("");
  const [logKey, setLogKey] = useState(0);
  const seq = useRef(0),
    lock = useRef(false),
    acquiring = useRef<Promise<unknown> | null>(null),
    operationId = useRef(""),
    today = useRef(day());
  const nav = (to: Page) => {
    setErr("");
    setNotice("");
    setPage(to);
  };
  const reload = useCallback(async (on: string) => {
    const n = ++seq.current;
    const [p, d, foods, saved] = await Promise.all([
      api<Profile>("/profile"),
      api<Diary>("/diary?date=" + on),
      api<Food[]>("/foods/search"),
      api<Data["saved"]>("/saved-meals"),
    ]);
    if (n !== seq.current) return;
    update({ p, d, foods, saved });
    setDate(on);
  }, []);
  const run = async (fn: () => Promise<void>) => {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    setErr("");
    try {
      await fn();
    } catch (e) {
      setErr(errorText(e));
    } finally {
      setBusy(false);
      lock.current = false;
    }
  };
  const open = useCallback(
    async (recoverRemembered: boolean) => {
      setErr("");
      try {
        if (
          webLocal &&
          recoverRemembered &&
          !sessionStorage.getItem("tracker.dev")
        ) {
          const stored = localStorage.getItem(rememberKey);
          if (stored) sessionStorage.setItem("tracker.dev", stored);
        }
        let session = await restore();
        if (!session && sb) {
          setAuth(true);
          update(null);
          return;
        }
        if (!session) {
          acquiring.current ??= startLocal().finally(() => {
            acquiring.current = null;
          });
          await acquiring.current;
          session = current();
        }
        if (!session) throw Error("Couldn’t open your diary.");
        const p = await api<Profile>("/profile");
        if (!p.onboarded) await api("/profile", "PUT", { onboarded: true });
        if (webLocal)
          setRemember(
            localStorage.getItem(rememberKey) ===
              sessionStorage.getItem("tracker.dev"),
          );
        setAuth(false);
        await reload(day());
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) {
          if (webLocal) localStorage.removeItem(rememberKey);
          await signout();
          update(null);
        }
        setErr(errorText(e));
      }
    },
    [reload],
  );
  useEffect(() => {
    void open(true);
  }, [open]);
  useEffect(() => {
    let alive = true;
    if (page === "ideas" && data) {
      setIdeas(null);
      setReason("");
      api("/suggestions?date=" + date + "&minutes=60")
        .then((v) => {
          if (alive) {
            setIdeas(v.items);
            setReason(v.reason || "");
          }
        })
        .catch((e) => alive && setErr(errorText(e)));
    }
    if (page === "Progress" && data) {
      setWeek(null);
      api("/progress?date=" + date)
        .then((v) => alive && setWeek(v))
        .catch((e) => alive && setErr(errorText(e)));
    }
    return () => {
      alive = false;
    };
  }, [page, date, data]);
  useEffect(() => {
    const sub = AppState.addEventListener("change", (state) => {
      if (state !== "active" || !data || page === "tools") return;
      const next = day(),
        previous = today.current;
      today.current = next;
      const selected = date === previous && page === "Today" ? next : date;
      reload(selected).catch((e) => setErr(errorText(e)));
    });
    return () => sub.remove();
  }, [date, page, data, reload]);
  useEffect(() => {
    if (!webLocal || page !== "tools") return;
    const previous = sessionStorage.getItem("tracker.dev");
    const forgetSignedOutDiary = () => {
      if (
        previous &&
        localStorage.getItem(rememberKey) === previous &&
        sessionStorage.getItem("tracker.dev") !== previous
      )
        localStorage.removeItem(rememberKey);
    };
    window.addEventListener("pagehide", forgetSignedOutDiary);
    return () => {
      window.removeEventListener("pagehide", forgetSignedOutDiary);
      forgetSignedOutDiary();
    };
  }, [page]);
  useEffect(() => {
    if (!data || page !== "Today" || date !== day()) return;
    const next = new Date();
    next.setHours(24, 0, 0, 100);
    const timer = setTimeout(() => {
      today.current = day();
      reload(day()).catch((e) => setErr(errorText(e)));
    }, next.getTime() - Date.now());
    return () => clearTimeout(timer);
  }, [date, page, data, reload]);
  const back = () => {
    if (page === "tools") {
      nav("Today");
      update(null);
      void open(false);
    } else if (page !== "Today") {
      nav("Today");
      void reload(day()).catch((e) => setErr(errorText(e)));
    }
  };
  useEffect(() => {
    const sub = BackHandler.addEventListener("hardwareBackPress", () => {
      if (page === "Today") return false;
      back();
      return true;
    });
    return () => sub.remove();
  });
  const start = (target: Action, forMeal?: string) => {
    setFood(undefined);
    setEdit(undefined);
    setMeal(forMeal);
    setLogKey((k) => k + 1);
    operationId.current = "";
    if (target === "exercise") {
      setExercise("");
      setMinutes("");
      setKcal("");
    }
    nav(target);
  };
  const openEntry = (e: Entry) =>
    run(async () => {
      const f = await api<Food>(
        "/foods/item/" + encodeURIComponent(e.food_id) + "?diary_entry_id=" + encodeURIComponent(e.id),
      );
      const details = await api("/diary/" + e.id);
      setFood(f);
      setEdit(details);
      setLogKey((k) => k + 1);
      nav("portion");
    });
  const complete = async (msg: string) => {
    await reload(date);
    nav("Diary");
    setNotice(msg);
  };
  const alerts = (
    <>
      {!!err && <Banner error text={err} onClose={() => setErr("")} />}
      {!!notice && <Banner text={notice} onClose={() => setNotice("")} />}
    </>
  );
  const backBar = (
    <View style={[s.back, { borderColor: c.separator }]}>
      <Button
        small
        kind="plain"
        label="Back to tracker"
        icon="back"
        onPress={back}
      />
    </View>
  );
  if (page === "tools")
    return (
      <View style={s.full}>
        {backBar}
        <LegacyApp />
      </View>
    );
  if (auth)
    return (
      <Screen title="Your tracker">
        <Txt header v="largeTitle">
          Sign in to your diary
        </Txt>
        <Field email label="Email" value={email} set={setEmail} />
        <Field secure label="Password" value={pass} set={setPass} />
        <Button
          kind="filled"
          label="Sign in"
          busy={busy}
          onPress={() =>
            run(async () => {
              await sign(email, pass, false);
              await open(false);
            })
          }
        />
        <Button
          label="Create account"
          disabled={busy}
          onPress={() =>
            run(async () => {
              await sign(email, pass, true);
              await open(false);
            })
          }
        />
        {Platform.OS !== "web" &&
          (["apple", "google"] as const).map((provider) => (
            <Button
              key={provider}
              label={"Continue with " + nameOf(provider)}
              disabled={busy}
              onPress={() =>
                run(async () => {
                  if (await oauth(provider)) await open(false);
                })
              }
            />
          ))}
        {alerts}
      </Screen>
    );
  if (!data)
    return (
      <Screen>
        {err ? (
          <>
            <Banner error text={err} />
            <Button label="Try again" onPress={() => open(true)} />
          </>
        ) : (
          <Working text="Opening your tracker…" />
        )}
      </Screen>
    );
  const { p, d } = data;
  if (["search", "barcode", "quick", "scan", "portion"].includes(page))
    return (
      <View style={s.full}>
        {backBar}
        {!!err && <Banner error text={err} />}
        <Logger
          key={logKey}
          profile={p}
          date={date}
          initial={food}
          edit={edit}
          meal={meal}
          start={page}
          allFoods={data.foods}
          savedMeals={data.saved}
          onDone={(msg) => run(() => complete(msg))}
          onLogSaved={(id, m) =>
            run(async () => {
              operationId.current ||= Crypto.randomUUID();
              await api("/saved-meals/" + id + "/log", "POST", {
                id: operationId.current,
                date,
                meal: m,
              });
              operationId.current = "";
              await complete("Added to " + nameOf(m));
            })
          }
        />
      </View>
    );
  if (page === "library")
    return (
      <Library
        back={back}
        select={(f) => {
          setMeal(undefined);
          setFood(f);
          setEdit(undefined);
          setLogKey((k) => k + 1);
          nav("portion");
        }}
      />
    );
  if (page === "goals")
    return (
      <View style={s.full}>
        {backBar}
        <Setup
          signed
          initial={p}
          done={() =>
            run(async () => {
              await reload(date);
              nav("Today");
              setNotice("Daily goals saved");
            })
          }
          back={{ label: "Tracker", onPress: back }}
        />
        {!!err && <Banner error text={err} />}
      </View>
    );
  const changeDay = (offset: number) => run(() => reload(shift(date, offset)));
  const header = (
    <View style={s.heading}>
      <Image
        source={require("../../assets/fitbuds-mark.png")}
        accessible={false}
        style={{ width: 44, height: 44, borderRadius: 12, marginRight: 3 }}
      />
      <View style={{ flex: 1 }}>
        <Txt v="footnote" tone="ink2">
          fitbuds · {longDate(date)}
        </Txt>
        <Txt v="largeTitle" header>
          {page === "Today" ? dayName(date) : page}
        </Txt>
      </View>
      <IconButton
        icon="back"
        label="Previous day"
        disabled={busy}
        onPress={() => changeDay(-1)}
      />
      <IconButton
        icon="chevron"
        label="Next day"
        disabled={busy}
        onPress={() => changeDay(1)}
      />
    </View>
  );
  if (page === "exercise")
    return (
      <Screen title="Exercise" back={{ label: "Tracker", onPress: back }}>
        <Section header={dayName(date)}>
          <Field
            label="Activity"
            value={exercise}
            set={setExercise}
            placeholder="Walking"
          />
          <Field label="Minutes" numeric value={minutes} set={setMinutes} />
          <Field
            label="Calories burned"
            numeric
            unit="kcal"
            value={kcal}
            set={setKcal}
          />
        </Section>
        <Button
          label="Save exercise"
          kind="filled"
          busy={busy}
          onPress={() =>
            run(async () => {
              if (
                !exercise.trim() ||
                !minutes.trim() ||
                !kcal.trim() ||
                !(Number(minutes) > 0) ||
                !Number.isFinite(Number(kcal)) ||
                Number(kcal) < 0
              )
                throw Error("Enter an activity, minutes and calories burned.");
              operationId.current ||= Crypto.randomUUID();
              await api("/exercise", "POST", {
                id: operationId.current,
                date,
                name: exercise.trim(),
                minutes: Number(minutes),
                kcal: Number(kcal),
              });
              await reload(date);
              nav("Today");
              setNotice("Exercise saved");
            })
          }
        />
        {alerts}
      </Screen>
    );
  if (page === "ideas")
    return (
      <Screen title="Meal ideas" back={{ label: "Tracker", onPress: back }}>
        {alerts}
        {ideas === null ? (
          !err && <Working text="Finding meal ideas…" />
        ) : ideas.length ? (
          <Section footer="Recipe nutrition is estimated. Check your own ingredients and portions.">
            {ideas.map((f) => (
              <Row
                key={f.id}
                title={f.name}
                subtitle={
                  f.minutes +
                  " min" +
                  (p.hide_numbers
                    ? ""
                    : " · " + fmt(f.nutrients?.kcal) + " kcal")
                }
                onPress={() => {
                  setFood(f);
                  setEdit(undefined);
                  setMeal(undefined);
                  setLogKey((k) => k + 1);
                  nav("portion");
                }}
              />
            ))}
          </Section>
        ) : (
          <>
            <Txt>{reason || "No meals fit your preferences for this day."}</Txt>
            {!p.targets?.kcal && (
              <Button label="Set daily goals" onPress={() => start("goals")} />
            )}
            <Button label="Browse foods" onPress={() => start("search")} />
          </>
        )}
      </Screen>
    );
  const navigateTab = (t: Tab) => {
    nav(t);
    if (t === "Today") run(() => reload(day()));
  };
  return (
    <View style={s.full}>
      <Screen>
        {alerts}
        {page === "Today" && (
          <>
            {header}
            <Overview
              p={p}
              d={d}
              date={date}
              uid={current()!.user_id}
              action={start}
              busy={busy}
              water={() =>
                run(async () => {
                  await api("/water", "PUT", {
                    date,
                    ml: Math.min(10000, d.water_ml + 250),
                  });
                  await reload(date);
                  setNotice("Water logged");
                })
              }
            />
          </>
        )}
        {page === "Diary" && (
          <>
            {header}
            {meals.map((m) => (
              <Section
                key={m}
                header={nameOf(m)}
                accessory={
                  <IconButton
                    icon="plus"
                    label={"Add food to " + nameOf(m)}
                    onPress={() => start("search", m)}
                  />
                }
              >
                {d.entries.filter((e) => e.meal === m).length ? (
                  d.entries
                    .filter((e) => e.meal === m)
                    .map((e) => (
                      <Row
                        key={e.id}
                        title={e.name}
                        value={
                          p.hide_numbers
                            ? undefined
                            : fmt(e.nutrients.kcal) + " kcal"
                        }
                        onPress={() => openEntry(e)}
                      />
                    ))
                ) : (
                  <Row title="Add food" onPress={() => start("search", m)} />
                )}
              </Section>
            ))}
            <Tap icon="bolt" label="Quick add" onPress={() => start("quick")} />
          </>
        )}
        {page === "Progress" && (
          <>
            {header}
            <Section header="Last seven days">
              {week === null ? (
                <Working text="Loading progress…" />
              ) : (
                week.map((v) => (
                  <Row
                    key={v.date}
                    title={dayName(v.date)}
                    subtitle={
                      v.entries.length +
                      " " +
                      (v.entries.length === 1 ? "entry" : "entries")
                    }
                    value={
                      p.hide_numbers
                        ? undefined
                        : fmt(v.entries.length ? v.totals.kcal : 0) + " kcal"
                    }
                    onPress={() =>
                      run(async () => {
                        await reload(v.date);
                        nav("Diary");
                      })
                    }
                  />
                ))
              )}
            </Section>
          </>
        )}
        {page === "More" && (
          <>
            <Txt v="largeTitle" header>
              More
            </Txt>
            <Section header="Diary tools">
              <Row title="Daily goals" onPress={() => start("goals")} />
              <Row title="Meal ideas" onPress={() => start("ideas")} />
              <Row
                title="Food library"
                subtitle="Browse foods by USDA food group"
                onPress={() => start("library")}
              />
              <Row title="Scan a dish" onPress={() => start("scan")} />
              <Row
                title="Full dashboard and tools"
                subtitle="Kitchen sizes, saved meals, weight, cooking, export and account settings"
                onPress={() => nav("tools")}
              />
            </Section>
            <Section header="Appearance" footer="System follows your iPhone setting.">
              <Row title="System" role="radio" selected={appearance === "system"} onPress={() => run(() => setAppearance("system"))} />
              <Row title="Light" role="radio" selected={appearance === "light"} onPress={() => run(() => setAppearance("light"))} />
              <Row title="Dark" role="radio" selected={appearance === "dark"} onPress={() => run(() => setAppearance("dark"))} />
            </Section>
            <Section header="Preferences">
              <SwitchRow
                label="Hide calorie and macro numbers"
                value={p.hide_numbers}
                set={(v) =>
                  run(async () => {
                    await api("/profile", "PUT", { hide_numbers: v });
                    await reload(date);
                  })
                }
              />
              {webLocal && (
                <SwitchRow
                  label="Remember this diary in this browser"
                  detail="Use only on a personal device. Closing this tab otherwise ends access to a local diary."
                  value={remember}
                  set={(v) =>
                    run(async () => {
                      const token = sessionStorage.getItem("tracker.dev");
                      if (v && token) localStorage.setItem(rememberKey, token);
                      else localStorage.removeItem(rememberKey);
                      setRemember(v);
                    })
                  }
                />
              )}
            </Section>
          </>
        )}
      </Screen>
      <View
        style={[
          s.tabs,
          { backgroundColor: c.surface, borderColor: c.separator },
        ]}
        accessibilityRole="tablist"
      >
        {tabs.map((t, i) => (
          <Pressable
            key={t}
            accessibilityRole="tab"
            accessibilityState={{ selected: page === t }}
            accessibilityLabel={t}
            onPress={() => navigateTab(t)}
            style={s.tab}
          >
            <Icon
              name={["today", "diary", "progress", "more"][i]}
              color={page === t ? c.accentInk : c.ink2}
            />
            <Txt v="caption" tone={page === t ? "accent" : "ink2"}>
              {t}
            </Txt>
          </Pressable>
        ))}
      </View>
    </View>
  );
}

export default function Tracker() {
  const [loaded, error] = useFonts({
    Inter: require("../../assets/fonts/Inter_400Regular.ttf"),
    InterMedium: require("../../assets/fonts/Inter_500Medium.ttf"),
    InterSemi: require("../../assets/fonts/Inter_600SemiBold.ttf"),
    InterBold: require("../../assets/fonts/Inter_700Bold.ttf"),
  });
  return (
    <SafeAreaProvider>
      <ThemeProvider>
        <SafeAreaView style={s.full}>
          {loaded || error ? <Landing /> : <Working text="Loading tracker…" />}
        </SafeAreaView>
      </ThemeProvider>
    </SafeAreaProvider>
  );
}
const s = StyleSheet.create({
  full: { flex: 1 },
  heading: { flexDirection: "row", alignItems: "center", gap: 6 },
  back: {
    borderBottomWidth: StyleSheet.hairlineWidth,
    alignItems: "flex-start",
    paddingHorizontal: 8,
  },
  tabs: {
    flexDirection: "row",
    justifyContent: "center",
    borderTopWidth: StyleSheet.hairlineWidth,
  },
  tab: {
    alignItems: "center",
    justifyContent: "center",
    flex: 1,
    maxWidth: 160,
    minHeight: 58,
    gap: 2,
  },
});
