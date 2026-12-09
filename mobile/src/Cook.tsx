import React, { useCallback, useEffect, useRef, useState } from "react";
import { Platform, Pressable, View } from "react-native";
import * as Picker from "expo-image-picker";
import * as Crypto from "expo-crypto";
import { about, api, day, fmt, mealNow, num, Profile } from "./client";
import {
  Banner,
  Button,
  Field,
  Icon,
  Row,
  Screen,
  SearchField,
  Section,
  Segmented,
  Txt,
  Working,
} from "./ui";
import { space, useTheme } from "./theme";
import { mealName, meals } from "./Logger";

type Line = {
  t: number | null;
  ingredient: string | null;
  name: string;
  label: string;
  grams: number | null;
  basis: string | null;
  evidence: string;
  confidence: number;
  needs_review: boolean;
  warnings: string[];
  nutrients: Record<string, number | null> | null;
};
type Result = {
  provider?: string;
  model?: string;
  dish_name?: string;
  lines: Line[];
  totals: Record<string, number | null>;
  raw_weight_g: number;
  cooked_weight_g: number | null;
  servings: number | null;
  serving_g: number | null;
  per_serving: Record<string, number | null> | null;
  needs_review: number;
  basis_note: string;
};
type RowT = { key: string; ingredient: string | null; label: string; grams: string; line?: Line };
type Ingredient = { id: string; name: string; aliases: string[] };

const parse = (s: string) => {
  const v = Number(s.replace(",", ".").trim());
  return s.trim() && Number.isFinite(v) && v >= 0 ? v : null;
};
const clock = (t: number | null) =>
  t == null ? "" : Math.floor(t / 60) + ":" + String(Math.round(t % 60)).padStart(2, "0");
const MAX_SECONDS = 30 * 60;
const TIPS = [
  "Keep the pan and your hands in the frame.",
  "Say amounts out loud: “two tablespoons of ghee”.",
  "If you use a kitchen scale, keep its screen visible.",
  "Weigh the finished pot for exact servings.",
];
const cap = (s: string) => (s ? s[0].toUpperCase() + s.slice(1) : s);

export function Cook({ profile, onDone }: { profile: Profile; onDone: (msg: string) => void }) {
  const { c } = useTheme();
  const [stage, setStage] = useState<"start" | "working" | "review" | "saved">("start"),
    [hint, setHint] = useState(""),
    [result, setResult] = useState<Result | null>(null),
    [rows, setRows] = useState<RowT[]>([]),
    [name, setName] = useState(""),
    [weight, setWeight] = useState(""),
    [servings, setServings] = useState(""),
    [preview, setPreview] = useState<Result | null>(null),
    [stale, setStale] = useState(""),
    [query, setQuery] = useState(""),
    [found, setFound] = useState<Ingredient[]>([]),
    [cooks, setCooks] = useState<any[]>([]),
    [cook, setCook] = useState<any>(null),
    [eaten, setEaten] = useState(""),
    [meal, setMeal] = useState(mealNow()),
    [err, setErr] = useState(""),
    [busy, setBusy] = useState(false);
  const hide = profile.hide_numbers;
  const running = useRef(false),
    // One key per logging attempt: a retry after a timeout cannot add the cook twice.
    logKey = useRef("");

  const loadCooks = useCallback(() => {
    api("/cooks")
      .then(setCooks)
      .catch(() => setCooks([]));
  }, []);
  useEffect(loadCooks, [loadCooks]);

  const run = async (fn: () => Promise<void>) => {
    if (running.current) return;
    running.current = true;
    setBusy(true);
    setErr("");
    try {
      await fn();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      running.current = false;
      setBusy(false);
    }
  };

  const accept = (r: Result) => {
    setResult(r);
    setPreview(r);
    setName(r.dish_name || "My cook");
    setWeight(r.cooked_weight_g ? String(r.cooked_weight_g) : "");
    setServings(r.servings ? String(r.servings) : "");
    setRows(
      r.lines.map((l, i) => ({
        key: String(i),
        ingredient: l.ingredient,
        label: cap(l.label || l.name),
        grams: l.grams == null ? "" : String(l.grams),
        line: l,
      })),
    );
    setStage("review");
  };

  const analyze = (camera: boolean) =>
    run(async () => {
      if (camera) {
        const cam = await Picker.requestCameraPermissionsAsync();
        if (!cam.granted) throw Error("Allow camera access to record your cooking.");
      }
      const opts: Picker.ImagePickerOptions = {
        mediaTypes: ["videos"],
        videoMaxDuration: MAX_SECONDS,
        videoQuality: Picker.UIImagePickerControllerQualityType.Medium,
      };
      const picked = camera
        ? await Picker.launchCameraAsync(opts)
        : await Picker.launchImageLibraryAsync(opts);
      if (picked.canceled) return;
      const asset = picked.assets[0];
      const form = new FormData();
      const type = asset.mimeType || (Platform.OS === "ios" ? "video/quicktime" : "video/mp4");
      if (Platform.OS === "web") {
        const blob = asset.file || (await (await fetch(asset.uri)).blob());
        form.append("video", blob, asset.fileName || "cooking.mp4");
      } else {
        form.append("video", {
          uri: asset.uri,
          name: asset.fileName || (type === "video/quicktime" ? "cooking.mov" : "cooking.mp4"),
          type,
        } as unknown as Blob);
      }
      if (hint.trim()) form.append("hint", hint.trim());
      setStage("working");
      try {
        accept(await api<Result>("/cook/analyze", "POST", form, 6 * 60 * 1000));
      } catch (e) {
        setStage("start");
        throw e;
      }
    });

  const sample = () => run(async () => accept(await api<Result>("/cook/sample", "POST")));

  const batch = useCallback(() => {
    const missing = rows.find((r) => !r.ingredient || parse(r.grams) === null);
    if (missing)
      throw Error(
        `“${missing.label}” needs ${missing.ingredient ? "grams" : "a matching ingredient"}. Fix it or remove it.`,
      );
    if (!rows.length) throw Error("Add at least one ingredient.");
    const serv = parse(servings);
    return {
      name: name.trim() || "My cook",
      lines: rows.map((r) => ({
        ingredient: r.ingredient,
        grams: parse(r.grams),
        t: r.line?.t ?? null,
        label: r.label,
      })),
      cooked_weight_g: parse(weight) || null,
      servings: serv ? Math.max(1, Math.round(serv)) : null,
      source: result?.provider === "manual" ? "manual" : "video",
    };
  }, [rows, servings, weight, name, result]);

  // Totals follow every edit, so what is saved is what is shown.
  useEffect(() => {
    if (stage !== "review") return;
    let live = true;
    let body: any;
    try {
      body = batch();
      setStale("");
    } catch (e) {
      setStale((e as Error).message);
      return;
    }
    const t = setTimeout(() => {
      api<Result>("/cook/preview", "POST", body)
        .then((r) => live && setPreview(r))
        .catch((e) => live && setStale(e.message));
    }, 350);
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, [stage, batch]);

  const save = () =>
    run(async () => {
      const saved = await api("/cooks", "POST", batch());
      setCook(saved);
      setEaten(String(Math.round(saved.portion)));
      logKey.current = "";
      setStage("saved");
      loadCooks();
    });

  const open = (k: any) => {
    setCook(k);
    setEaten(String(Math.round(k.portion)));
    logKey.current = "";
    setErr("");
    setStage("saved");
  };

  const log = () =>
    run(async () => {
      const g = parse(eaten);
      if (!g) throw Error("Enter how many grams you’re eating.");
      logKey.current ||= Crypto.randomUUID();
      await api("/diary", "POST", {
        id: logKey.current,
        date: day(),
        meal,
        food_id: cook.id,
        grams: g,
        source: "cook",
      });
      logKey.current = "";
      onDone("Added to " + meal);
    });

  const search = (q: string) => {
    setQuery(q);
    if (q.trim().length < 2) return setFound([]);
    api<Ingredient[]>("/ingredients/search?q=" + encodeURIComponent(q.slice(0, 100)))
      .then(setFound)
      .catch(() => setFound([]));
  };

  const setRow = (key: string, patch: Partial<RowT>) =>
    setRows((rs) => rs.map((r) => (r.key === key ? { ...r, ...patch } : r)));

  const errorBanner = !!err && <Banner error text={err} onClose={() => setErr("")} />;

  if (stage === "working")
    return (
      <Screen title="Cook">
        <View style={{ paddingTop: 96, alignItems: "center", gap: space.lg }}>
          <Working text="Watching your video…" />
          <Txt tone="ink2" center>
            A short clip takes under a minute, a full cook longer. Keep the app open.
          </Txt>
        </View>
      </Screen>
    );

  if (stage === "review" && preview) {
    const t = preview.totals;
    const per = preview.per_serving;
    return (
      <Screen
        title="Check ingredients"
        back={{ label: "Cook", onPress: () => setStage("start") }}
        footer={<Button kind="filled" label="Save this cook" busy={busy} disabled={!!stale} onPress={save} />}
      >
        <View style={{ gap: space.xs }}>
          <Txt v="title" header>
            {name || "My cook"}
          </Txt>
          <Txt tone="ink2">
            {result?.provider === "sample"
              ? "Sample timeline. It wasn’t made from a video."
              : "Found by " + (result?.model || "the AI") + ". Fix anything that looks wrong."}
          </Txt>
        </View>
        {preview.needs_review > 0 && (
          <Banner
            title={`${preview.needs_review} ${preview.needs_review === 1 ? "line needs" : "lines need"} a look`}
            text="They’re marked Check. Confirm the ingredient and grams."
          />
        )}
        <Section>
          <Field label="Dish name" value={name} set={setName} />
        </Section>
        <Section header="Ingredients" footer="Every calorie comes from USDA data for these ingredients.">
          {rows.map((r) => (
            <View key={r.key} style={{ paddingVertical: space.sm }}>
              <View
                style={{
                  flexDirection: "row",
                  alignItems: "flex-start",
                  gap: space.md,
                  paddingHorizontal: space.lg,
                }}
              >
                <View style={{ flex: 1, gap: 2 }}>
                  <Txt v="headline">
                    {(r.line?.needs_review ? "Check · " : "") + r.label}
                  </Txt>
                  <Txt v="footnote" tone="ink2">
                    {r.ingredient
                      ? [
                          clock(r.line?.t ?? null),
                          r.line?.name || r.ingredient,
                          r.line?.basis,
                          r.line ? Math.round(r.line.confidence * 100) + "% sure of amount" : "",
                        ]
                          .filter(Boolean)
                          .join(" · ")
                      : "Not matched. Remove it, or add the right ingredient below."}
                  </Txt>
                  {r.line?.warnings?.map((w) => (
                    <Txt key={w} v="footnote" tone="ink2">
                      {w}
                    </Txt>
                  ))}
                </View>
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel={"Remove " + r.label}
                  hitSlop={10}
                  onPress={() => setRows((rs) => rs.filter((x) => x.key !== r.key))}
                  style={{ minWidth: 32, minHeight: 32, alignItems: "center", justifyContent: "center" }}
                >
                  <Icon name="close" size={20} color={c.ink2} />
                </Pressable>
              </View>
              <Field
                numeric
                label={"Grams of " + r.label}
                unit="g"
                value={r.grams}
                set={(v) => setRow(r.key, { grams: v })}
              />
            </View>
          ))}
        </Section>
        <Section header="Add an ingredient">
          <View style={{ padding: space.md }}>
            <SearchField
              label="Search ingredients"
              placeholder="Avocado, lentils, onion…"
              value={query}
              set={search}
            />
          </View>
          {found.slice(0, 6).map((f) => (
            <Row
              key={f.id}
              title={f.aliases[0] ? f.aliases[0][0].toUpperCase() + f.aliases[0].slice(1) : f.name}
              subtitle={f.aliases[0] ? f.name : undefined}
              label={"Add " + (f.aliases[0] || f.name)}
              leading={<Icon name="plus" color={c.accentInk} />}
              chevron={false}
              onPress={() => {
                setRows((rs) => [
                  ...rs,
                  {
                    key: f.id + Date.now(),
                    ingredient: f.id,
                    label: cap(f.aliases[0] || f.name),
                    grams: "",
                  },
                ]);
                setQuery("");
                setFound([]);
              }}
            />
          ))}
        </Section>
        <Section header="The finished pot" footer={preview.basis_note}>
          <Field numeric label="Cooked weight" unit="g" value={weight} set={setWeight} />
          <Field numeric label="Servings" value={servings} set={setServings} />
        </Section>
        <Section header="Whole pot">
          <View style={{ padding: space.lg, gap: space.xs }} accessibilityLiveRegion="polite">
            {stale ? (
              <Txt tone="ink2">{stale}</Txt>
            ) : hide ? (
              <Txt>Numbers are hidden in your settings.</Txt>
            ) : (
              <>
                <Txt v="title">{fmt(t?.kcal)} kcal</Txt>
                <Txt v="subhead" tone="ink2">
                  Protein {num(t?.protein)} g · Carbs {num(t?.carbs)} g · Fat {num(t?.fat)} g
                </Txt>
                {per && (
                  <Txt v="subhead">
                    Per serving, {about(preview.serving_g || 0)}: {fmt(per.kcal)} kcal · protein{" "}
                    {num(per.protein)} g
                  </Txt>
                )}
              </>
            )}
          </View>
        </Section>
        {errorBanner}
      </Screen>
    );
  }

  if (stage === "saved" && cook) {
    const g = parse(eaten);
    return (
      <Screen
        title="Log a cook"
        back={{ label: "Cook", onPress: () => setStage("start") }}
        footer={<Button kind="filled" label={"Add to " + meal} busy={busy} onPress={log} />}
      >
        <View style={{ gap: space.xs }}>
          <Txt v="title" header>
            {cook.name}
          </Txt>
          <Txt tone="ink2">
            {(cook.servings ? cook.servings + " servings of " + about(cook.portion) + ". " : "") +
              (hide ? "" : fmt(cook.per100?.kcal) + " kcal per 100 g.")}
          </Txt>
        </View>
        <Section
          footer={
            !hide && g && cook.per100?.kcal != null
              ? `About ${fmt((cook.per100.kcal * g) / 100)} kcal · protein ${num(((cook.per100.protein ?? 0) * g) / 100)} g`
              : undefined
          }
        >
          <Field numeric label="You’re eating" unit="g" value={eaten} set={setEaten} />
        </Section>
        <View style={{ gap: space.sm }}>
          <Txt v="headline" header style={{ paddingHorizontal: space.lg }}>
            Meal
          </Txt>
          <Segmented
            label="Meal"
            options={meals.map((m) => ({ value: m, label: mealName(m) }))}
            value={meal}
            onChange={setMeal}
          />
        </View>
        <Section>
          <Row
            action
            title="Delete this cook"
            leading={<Icon name="trash" color={c.accentInk} />}
            onPress={() =>
              run(async () => {
                await api("/cooks/" + encodeURIComponent(cook.source_id), "DELETE");
                loadCooks();
                setStage("start");
              })
            }
          />
        </Section>
        {errorBanner}
      </Screen>
    );
  }

  return (
    <Screen large title="Cook" subtitle="Record the pot, get every serving">
      {errorBanner}
      <Txt tone="ink2">
        Record yourself cooking. The AI lists each ingredient as it goes in and how much, then the
        app totals the pot and each serving from USDA data.
      </Txt>
      <Section header="For the best numbers">
        {TIPS.map((text) => (
          <Row key={text} title={text} />
        ))}
      </Section>
      <Section>
        <Field label="Dish name" value={hint} set={setHint} placeholder="Optional" />
      </Section>
      <View style={{ gap: space.sm }}>
        <Button kind="filled" icon="video" label="Record my cooking" busy={busy} onPress={() => analyze(true)} />
        <Button icon="photo" label="Choose a cooking video" disabled={busy} onPress={() => analyze(false)} />
        <Button kind="plain" label="Try the sample timeline" disabled={busy} onPress={sample} />
      </View>
      {cooks.length > 0 && (
        <Section header="My cooks">
          {cooks.slice(0, 12).map((k) => (
            <Row
              key={k.id}
              title={k.name}
              subtitle={
                (k.servings ? k.servings + " servings · " : "") +
                fmt(k.yield_g) +
                " g pot" +
                (hide ? "" : " · " + fmt(k.totals?.kcal) + " kcal")
              }
              label={"Log " + k.name}
              onPress={() => open(k)}
            />
          ))}
        </Section>
      )}
    </Screen>
  );
}
