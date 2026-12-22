import React, { useCallback, useEffect, useRef, useState } from "react";
import { Platform, Pressable, View } from "react-native";
import * as Picker from "expo-image-picker";
import * as Crypto from "expo-crypto";
import { about, api, ApiError, day, fmt, mealNow, num, Profile } from "./client";
import { ateGrams, firstAmount, toCheck, when } from "./cookAmounts";
import { analysisId, type Clip, clearRecorderCopies, deleteClips, keepClips, MAX_CLIPS, readClips } from "./cookClips";
import { allowance, outcome, room, spell, tooLong, type VideoStatus, words } from "./cookRules";
import {
  Banner,
  Button,
  Field,
  Icon,
  IconButton,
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
  clip?: number | null;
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
// An amount worth confirming, with answers to tap. "line" is its place in the list.
type Question = { line: number; ask: string; options: { label: string; grams: number }[] };
type Result = {
  questions?: Question[];
  provider?: string;
  model?: string;
  // Made up, and not from any video.
  demo?: boolean;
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
// sure: a person has confirmed or typed this amount.
type RowT = { key: string; ingredient: string | null; label: string; grams: string; line?: Line; sure?: boolean };
type Ingredient = { id: string; name: string; aliases: string[] };

const parse = (s: string) => {
  const v = Number(s.replace(",", ".").trim());
  return s.trim() && Number.isFinite(v) && v >= 0 ? v : null;
};
const MAX_SECONDS = 10 * 60; // One clip.
const TIPS = [
  "Keep the pan and your hands in the frame.",
  "Say amounts out loud: “two tablespoons of ghee”.",
  "Show the pack to the camera: “500 grams, using half”.",
  "Use a spoon for oil and a cup or katori for rice and dal.",
  "Stop while it simmers. Record the next step as another clip.",
];
const SHARES = [
  { share: 1, label: "All of it" },
  { share: 0.5, label: "Half" },
  { share: 0.25, label: "A quarter" },
];
const BY_HAND: Result = {
  provider: "manual",
  lines: [],
  totals: {},
  raw_weight_g: 0,
  cooked_weight_g: null,
  servings: null,
  serving_g: null,
  per_serving: null,
  needs_review: 0,
  basis_note: "",
};
const cap = (s: string) => (s ? s[0].toUpperCase() + s.slice(1) : s);

export function Cook({
  profile,
  onDone,
  onSizes,
  onAge,
  onConsent,
}: {
  profile: Profile;
  onDone: (msg: string) => void;
  onSizes?: () => void;
  onAge?: () => void;
  onConsent?: (given: Profile["cook_consent"]) => void;
}) {
  const { c } = useTheme();
  const [stage, setStage] = useState<"start" | "consent" | "working" | "review" | "saved">("start"),
    [status, setStatus] = useState<VideoStatus | null>(null),
    [hint, setHint] = useState(""),
    [clips, setClips] = useState<Clip[]>([]),
    // How many clips the list on screen came from: none for the sample or a list typed by hand.
    [filmed, setFilmed] = useState(0),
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
  const video = !!profile.cook_video;
  // Before there is a list, the server says what it will be. After, the list itself does.
  const demo = stage === "saved" ? !!cook?.demo : stage === "review" ? !!result?.demo : !!profile.cook_demo;
  const say = words(demo);
  const running = useRef(false),
    // One key per logging attempt: a retry after a timeout cannot add the cook twice.
    logKey = useRef(""),
    // The newest status, also for a step that started before it arrived.
    latest = useRef<VideoStatus | null>(null),
    // What the person was about to do when asked for consent.
    next = useRef<(() => void) | null>(null);

  const loadCooks = useCallback(() => {
    api("/cooks")
      .then(setCooks)
      .catch(() => setCooks([]));
  }, []);
  useEffect(loadCooks, [loadCooks]);
  const check = useCallback(async () => {
    const now = await api<VideoStatus>("/cook/status");
    latest.current = now;
    setStatus(now);
    return now;
  }, []);
  useEffect(() => {
    // Offline here is fine: filming still works, and sending asks again.
    if (video && stage === "start") check().catch(() => undefined);
  }, [video, stage, check]);
  useEffect(() => {
    let live = true;
    readClips().then((v) => live && setClips((now) => (now.length ? now : v)));
    return () => {
      live = false;
    };
  }, []);
  const changeClips = (next: Clip[]) => {
    setClips(next);
    keepClips(next);
  };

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

  const accept = (r: Result, from = 0) => {
    setFilmed(from);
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

  /* Nothing is filmed or sent before the person has read who receives it and agreed. */
  const agreed = async (then: () => void) => {
    // Filming works offline once someone has agreed. Sending checks again.
    const now = latest.current || (profile.cook_consent ? null : await check());
    if (now?.reason !== "consent") return true;
    next.current = then;
    setStage("consent");
    return false;
  };

  const allow = async () => {
    let then: (() => void) | null = null;
    await run(async () => {
      try {
        const saved = await api<Pick<Profile, "cook_consent">>("/cook/consent", "PUT", {
          version: latest.current?.notice?.version,
        });
        onConsent?.(saved.cook_consent);
      } catch (e) {
        // The text may have changed meanwhile. Show what is true now.
        await check().catch(() => undefined);
        throw e;
      }
      await check();
      setStage("start");
      then = next.current;
      next.current = null;
    });
    (then as (() => void) | null)?.();
  };

  const notNow = () => {
    next.current = null;
    setStage("start");
  };

  const film = (camera: boolean): Promise<void> =>
    run(async () => {
      if (!(await agreed(() => film(camera)))) return;
      if (camera) {
        const cam = await Picker.requestCameraPermissionsAsync();
        if (!cam.granted) throw Error("Allow camera access to record your cooking.");
      }
      const opts: Picker.ImagePickerOptions = {
        mediaTypes: ["videos"],
        videoMaxDuration: room(clips, latest.current, MAX_SECONDS),
        videoQuality: Picker.UIImagePickerControllerQualityType.Medium,
        allowsMultipleSelection: !camera,
        orderedSelection: true,
        selectionLimit: MAX_CLIPS - clips.length,
      };
      const picked = camera
        ? await Picker.launchCameraAsync(opts)
        : await Picker.launchImageLibraryAsync(opts);
      clearRecorderCopies();
      if (picked.canceled) return;
      const added = picked.assets.map((asset) => {
        const type = asset.mimeType || (Platform.OS === "ios" ? "video/quicktime" : "video/mp4");
        return {
          uri: asset.uri,
          name: asset.fileName || (type === "video/quicktime" ? "cooking.mov" : "cooking.mp4"),
          type,
          seconds: asset.duration ? Math.round(asset.duration / 1000) : null,
          at: Date.now(),
          file: asset.file,
        };
      });
      const all = [...clips, ...added];
      deleteClips(all.slice(MAX_CLIPS));
      changeClips(all.slice(0, MAX_CLIPS));
    });

  const analyze = (): Promise<void> =>
    run(async () => {
      if (!(await agreed(analyze))) return;
      const now = await check();
      const long = now.available ? tooLong(clips, now) : now.message;
      const id = analysisId();
      const ask = () => api<{ state: string; result: Result | null }>("/cook/analyses/" + id);
      const wait = (ms: number) => new Promise((done) => setTimeout(done, ms));
      const form = new FormData();
      for (const clip of clips) {
        if (Platform.OS === "web")
          form.append("video", clip.file || (await (await fetch(clip.uri)).blob()), clip.name);
        else
          form.append("video", { uri: clip.uri, name: clip.name, type: clip.type } as unknown as Blob);
      }
      if (hint.trim()) form.append("hint", hint.trim());
      setStage("working");
      try {
        // An earlier try may have finished after the connection dropped. Its answer is waiting.
        let found = await outcome(ask, wait, 0);
        if (!found) {
          if (long) throw Error(long);
          try {
            found = await api<Result>("/cook/analyze?id=" + id, "POST", form, 6 * 60 * 1000);
          } catch (e) {
            // No answer doesn't mean no analysis. Ask how it ended instead of sending it twice.
            if (!(e instanceof ApiError && (e.status === 0 || e.status === 409))) throw e;
            found = await outcome(ask, wait, 12);
            if (!found) throw e;
          }
        }
        accept(found, clips.length);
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
      source: result?.demo ? "demo" : result?.provider === "manual" ? "manual" : "video",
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
      // Until here the clips stay, so an error or going back never means cooking again.
      if (filmed) {
        deleteClips(clips);
        changeClips([]);
      }
      setCook(saved);
      setEaten(firstAmount(saved));
      logKey.current = "";
      setStage("saved");
      loadCooks();
    });

  const open = (k: any) => {
    setCook(k);
    setEaten(firstAmount(k));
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

  // Also in "Demo ingredients", the names, the buttons, the saved cook and the diary.
  const demoBanner = demo && (
    <Banner
      error
      title="DEMO · No AI is watching"
      text="Whatever you film, you get the same made-up dal. It isn’t recognition, and it says nothing about your food."
    />
  );
  const errorBanner = !!err && <Banner error text={err} onClose={() => setErr("")} />;

  if (stage === "consent" && status?.notice) {
    const { company, kept } = status.notice;
    return (
      <Screen
        title="Before you film"
        back={{ label: "Cook", onPress: notNow }}
        footer={
          <View style={{ gap: space.sm }}>
            <Button kind="filled" label="Allow" busy={busy} onPress={allow} />
            <Button kind="plain" label="Not now" disabled={busy} onPress={notNow} />
          </View>
        }
      >
        {demoBanner}
        <Txt v="title" header>
          {demo ? "Send your cooking videos to the test server?" : "Send your cooking videos to be analyzed?"}
        </Txt>
        <Section footer="You can turn this off at any time under More, Tracking and privacy. Without it you can still list ingredients yourself.">
          <Row title="What is sent" subtitle={`The clips you choose, with picture and sound, when you tap ${say.analyze}.`} />
          <Row title="Who receives it" subtitle={company + "."} />
          <Row title="What it is used for" subtitle={demo ? "To test the upload. The demo list doesn’t come from your video." : "To list the ingredients and amounts in your cook."} />
          <Row title="How long it is kept" subtitle={kept} />
          <Row title="Other people" subtitle="Anyone in the kitchen may be seen or heard. Ask them first." />
        </Section>
        {errorBanner}
      </Screen>
    );
  }

  if (stage === "working")
    return (
      <Screen title="Cook">
        <View style={{ paddingTop: 96, alignItems: "center", gap: space.lg }}>
          <Working text={!demo && clips.length > 1 ? `Watching your ${clips.length} clips…` : say.working} />
          <Txt tone="ink2" center>
            {say.wait}
          </Txt>
        </View>
      </Screen>
    );

  if (stage === "review" && preview) {
    const t = preview.totals;
    const per = preview.per_serving;
    const asks = (result?.questions || [])
      .map((q) => ({ ...q, row: rows.find((r) => r.key === String(q.line)) }))
      .filter((q) => q.row);
    const left = rows.filter((r) => toCheck(r) && !asks.some((q) => q.row === r)).length;
    return (
      <Screen
        title={result?.provider === "manual" ? "Your ingredients" : say.review}
        back={{ label: "Cook", onPress: () => setStage("start") }}
        footer={<Button kind="filled" label={say.save} busy={busy} disabled={!!stale} onPress={save} />}
      >
        {demoBanner}
        <View style={{ gap: space.xs }}>
          <Txt v="title" header>
            {name || "My cook"}
          </Txt>
          <Txt tone="ink2">
            {demo
              ? "To log what you really cooked, go back and tap Add ingredients myself."
              : result?.provider === "manual"
                ? "Add each ingredient below, then its grams."
                : "Found by " + (result?.model || "the AI") + ". Fix anything that looks wrong."}
          </Txt>
        </View>
        {asks.length > 0 && (
          <Section
            header={asks.length === 1 ? "One quick question" : "Two quick questions"}
            footer="Only asked when it could change the calories a lot. Skip it if the guess below looks right."
          >
            {asks.map((q) => (
              <View key={q.line} style={{ padding: space.lg, gap: space.sm }}>
                <Txt v="headline">{q.ask}</Txt>
                <View style={{ flexDirection: "row", flexWrap: "wrap", gap: space.sm }}>
                  {q.options.map((o) => (
                    <Button
                      key={o.label}
                      small
                      kind={q.row!.sure && q.row!.grams === String(o.grams) ? "filled" : "gray"}
                      label={o.label}
                      a11y={o.label + " of " + q.row!.label}
                      onPress={() => setRow(q.row!.key, { grams: String(o.grams), sure: true })}
                    />
                  ))}
                </View>
              </View>
            ))}
          </Section>
        )}
        {left > 0 && (
          <Banner
            title={`${left} ${left === 1 ? "line needs" : "lines need"} a look`}
            text="They’re marked Check. Confirm the ingredient and grams."
          />
        )}
        <Section>
          <Field label="Dish name" value={name} set={setName} />
        </Section>
        <Section
          header={say.ingredients}
          footer={
            demo
              ? "The calories are real USDA values, for made-up ingredients."
              : "Every calorie comes from USDA data for these ingredients."
          }
        >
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
                    {(toCheck(r) ? "Check · " : "") + r.label}
                  </Txt>
                  <Txt v="footnote" tone="ink2">
                    {demo && r.line
                      ? "Made up for the demo. " + (r.line.name || "")
                      : r.ingredient
                      ? [
                          r.line ? when(r.line, filmed) : "",
                          r.line?.name || r.ingredient,
                          r.sure ? "Your entry" : r.line?.basis,
                          r.line && !r.sure ? Math.round(r.line.confidence * 100) + "% sure of amount" : "",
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
                set={(v) => setRow(r.key, { grams: v, sure: true })}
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
        title={say.log}
        back={{ label: "Cook", onPress: () => setStage("start") }}
        footer={<Button kind="filled" label={say.add(meal)} busy={busy} onPress={log} />}
      >
        {demo && (
          <Banner
            error
            title="DEMO · Not your cooking"
            text="Adding this puts made-up calories in your diary. Delete the entry when you’re done testing."
          />
        )}
        <View style={{ gap: space.xs }}>
          <Txt v="title" header>
            {cook.name}
          </Txt>
          <Txt tone="ink2">
            {(cook.servings ? cook.servings + " servings of " + about(cook.portion) + ". " : "") +
              (hide ? "" : fmt(cook.per100?.kcal) + " kcal per 100 g.")}
          </Txt>
        </View>
        <View style={{ gap: space.sm }}>
          <Txt v="headline" header style={{ paddingHorizontal: space.lg }}>
            How much did you eat?
          </Txt>
          <View style={{ flexDirection: "row", gap: space.sm, paddingHorizontal: space.lg }}>
            {SHARES.map(({ share, label }) => (
              <Button
                key={label}
                small
                kind={g === ateGrams(cook.yield_g, share) ? "filled" : "gray"}
                label={label}
                onPress={() => setEaten(String(ateGrams(cook.yield_g, share)))}
              />
            ))}
          </View>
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
    <Screen
      large
      title="Cook"
      subtitle={video ? "Record the pot, get every serving" : "List the pot, get every serving"}
    >
      {errorBanner}
      {video && demoBanner}
      {video && !err && status?.reason && status.reason !== "consent" && (
        <Banner
          text={status.message || ""}
          action={status.reason === "age_unknown" && onAge ? { label: "Add my age", onPress: onAge } : undefined}
        />
      )}
      <Txt tone="ink2">
        {video
          ? say.intro
          : "List what went into the pot. The app totals it from USDA data."}
      </Txt>
      {clips.length > 0 && (
        <Section
          header="Your clips"
          footer={
            !video
              ? "Cooking videos can’t be analyzed right now. Your clips are still here."
              : clips.length < MAX_CLIPS
                ? "Record the next step when you’re back at the pan, or list the ingredients now."
                : `That’s all ${MAX_CLIPS} clips. List the ingredients now.`
          }
        >
          {clips.map((clip, i) => (
            <Row
              key={clip.uri + i}
              title={"Clip " + (i + 1)}
              subtitle={clip.seconds ? spell(clip.seconds) : undefined}
              trailing={
                <IconButton
                  icon="trash"
                  label={"Remove clip " + (i + 1)}
                  disabled={busy}
                  onPress={() => {
                    deleteClips([clip]);
                    changeClips(clips.filter((x) => x !== clip));
                  }}
                />
              }
            />
          ))}
        </Section>
      )}
      <View style={{ gap: space.sm }}>
        {video && clips.length > 0 && (
          <Button kind="filled" icon="sparkle" label={say.analyze} busy={busy} onPress={analyze} />
        )}
        {video && status?.reason !== "age_unknown" && (
          <>
            <Button
              kind={clips.length ? "gray" : "filled"}
              icon="video"
              label={clips.length ? "Record the next step" : "Record my cooking"}
              busy={busy && !clips.length}
              disabled={busy || clips.length >= MAX_CLIPS || !room(clips, status, MAX_SECONDS)}
              onPress={() => film(true)}
            />
            <Button
              icon="photo"
              label="Choose cooking videos"
              disabled={busy || clips.length >= MAX_CLIPS}
              onPress={() => film(false)}
            />
          </>
        )}
        <Button
          kind={video ? "plain" : "filled"}
          label="Add ingredients myself"
          disabled={busy}
          onPress={() => accept({ ...BY_HAND, dish_name: hint.trim() })}
        />
        {video && demo && !clips.length && (
          <Button kind="plain" label="See the demo list without filming" disabled={busy} onPress={sample} />
        )}
      </View>
      {video && (
        <>
          <Txt v="footnote" tone="ink2" center>
            {(status?.available ? allowance(status) + " " : "") +
              `Clips stay on this phone until you tap ${say.analyze}. They’re deleted from it when you save the cook, or after a day.`}
          </Txt>
          <Section header="For the best numbers">
            {TIPS.map((text) => (
              <Row key={text} title={text} />
            ))}
          </Section>
        </>
      )}
      <Section>
        <Field label="Dish name" value={hint} set={setHint} placeholder="Optional" />
        {!!onSizes && (
          <Row title="Your spoon, cup and katori" subtitle="Set once, so every spoon of oil counts right" onPress={onSizes} />
        )}
      </Section>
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
