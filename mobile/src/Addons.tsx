import React, { useEffect, useRef, useState } from "react";
import { Platform, View } from "react-native";
import * as Crypto from "expo-crypto";
import * as Picker from "expo-image-picker";
import * as Browser from "expo-web-browser";
import { File as LocalFile } from "expo-file-system";
import { requireOptionalNativeModule } from "expo-modules-core";
import { api, base, mealNow, type Profile } from "./client";
import { attach, preparePhoto, meals, mealName } from "./Logger";
import { Banner, Screen, Section, Row, Button, Field, Segmented, Txt } from "./ui";
import { space } from "./theme";
import {
  amountNote,
  type Answer,
  CHANGED,
  credit,
  firstChoice,
  type Heard,
  heard,
  matchesWords,
  mealFrom,
  QUIET_SECONDS,
  type Review,
  STOP_PAUSE_MS,
  toSave,
} from "./voiceEntry";
import { offersAi, type Reviewed, voiceFlow, type VoiceStatus } from "./voiceAi";

type Device = {
  requestHealth(): Promise<boolean>;
  daily(day: string): Promise<{ steps?: number; active_kcal?: number }>;
  classifyPhoto(uri: string): Promise<string[]>;
  dictate(): Promise<string>;
  // Newer iPhone builds: listening that can be stopped, with the words as they are heard.
  listen?(quietSeconds: number): Promise<string>;
  stopListening?(): Promise<void>;
  // Records one clip for the server. It resolves when the clip ends and rejects if it was cancelled.
  recordClip?(quietSeconds: number, longestSeconds: number): Promise<{ uri: string }>;
  stopClip?(): Promise<void>;
  cancelClip?(): Promise<void>;
  deleteClips?(): Promise<void>;
  addListener?(event: "onHeard" | "onRecording", fn: (e: { text: string }) => void): { remove(): void };
};
const device = requireOptionalNativeModule("FitBudsDevice") as Device | null;
const platform = Platform.OS === "ios" ? "apple" : "android";
type Group = Heard;

export async function openAddons(date: string, tab = "diary") {
  const { code } = await api<{ code: string }>("/addons/open", "POST");
  const url =
    base +
    "/addons/#" +
    new URLSearchParams({ join: code, day: date, tab }).toString();
  if (Platform.OS === "web") window.location.assign(url);
  else await Browser.openBrowserAsync(url);
}

export function Addons({
  mode,
  date,
  back,
  done,
  onAge,
  onVoiceConsent,
}: {
  mode: string;
  date: string;
  onAge?: () => void;
  onVoiceConsent?: (given: Profile["voice_consent"]) => void;
  back: () => void;
  done: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const running = useRef(false);
  const [message, say] = useState("");
  const [state, setState] = useState<any>(null);
  const [access, setAccess] = useState<any>(null);
  const [groups, setGroups] = useState<Review[]>([]);
  const [words, setWords] = useState("");
  const voice = mode === "Voice";
  const usualMeal = () => (voice ? mealNow() : "lunch");
  const [meal, setMeal] = useState(usualMeal);
  const [listening, setListening] = useState(false);
  // The words as the phone hears them, before they are read.
  const [live, setLive] = useState("");
  // The words the foods on screen were read from, who heard and read them, and whether a meal was
  // said. Null when the foods came from a photo.
  const [read, setRead] = useState<{ text: string; by: "phone" | "typed" | "ai"; engine?: string; ai?: boolean; hearer?: string; dropped?: number; review?: Reviewed; meal: boolean } | null>(null);
  // The words on screen now, also for a request that started before they changed.
  const shown = useRef("");
  // Voice with AI. null: not offered here, so only plain rules are.
  const [status, setStatus] = useState<VoiceStatus | null>(null);
  const [asked, setAsked] = useState(!voice);
  const [rules, setRules] = useState(false);
  const ai = voice && !rules && offersAi(status);
  const [phase, setPhase] = useState<"" | "starting" | "recording" | "hearing" | "reading">("");
  const [flow] = useState(() =>
    voiceFlow({
      newId: () => Crypto.randomUUID(),
      words: () => shown.current,
      transcribe: async (uri, id) => {
        const form = new FormData();
        if (Platform.OS === "web") form.append("clip", await (await fetch(uri)).blob(), "entry.wav");
        else form.append("clip", { uri, name: "entry.wav", type: "audio/wav" } as unknown as Blob);
        return api("/voice/transcribe?id=" + id, "POST", form, 75000);
      },
      interpret: (id, text) => api("/voice/interpret", "POST", { id, text }, 60000),
      deleteClips: () => void device?.deleteClips?.().catch(() => undefined),
    }),
  );
  const check = async () => setStatus(await api<VoiceStatus>("/voice/status"));
  const closing = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [photoMode, setPhotoMode] = useState<"device" | "server" | "cloud">(
    device ? "device" : "server",
  );
  const cloud = photoMode === "cloud";
  const reload = async () => setState(await api("/health-links?day=" + date));
  useEffect(() => {
    let mounted = true;
    Promise.all([api("/addons/status"), api("/health-links?day=" + date)])
      .then(([a, s]) => {
        if (mounted) {
          setAccess(a);
          setState(s);
        }
      })
      .catch((e) => {
        if (mounted) say(e.message);
      });
    return () => {
      mounted = false;
    };
  }, [date]);
  useEffect(() => {
    // An older server, or no connection: plain rules, as before.
    if (voice) check().catch(() => undefined).finally(() => setAsked(true));
  }, [voice]);
  async function run(fn: () => Promise<void>) {
    if (running.current) return;
    running.current = true;
    setBusy(true);
    say("");
    try {
      await fn();
    } catch (e) {
      say((e as Error).message);
    } finally {
      running.current = false;
      setBusy(false);
    }
  }
  function review(items: Group[], from: typeof read = null) {
    say(""); // New matches: whatever was said about the old ones is over.
    setRead(from);
    setGroups(
      items.map((item) => ({
        ...item,
        key: Crypto.randomUUID(),
        selected: firstChoice(item),
        weight: String(item.grams ?? ""),
      })),
    );
    if (!items.length)
      say("No foods could be identified. Enter a food name to search.");
  }
  /* The only way the words change. Foods and a meal read from the old words go with them. */
  function edit(text: string) {
    shown.current = text;
    setWords(text);
    if (!read || matchesWords(read.text, text)) return;
    if (groups.length) say(CHANGED);
    discard();
  }
  function discard() {
    if (read?.meal) setMeal(usualMeal());
    setGroups([]);
    setRead(null);
  }
  /* Ask the AI to read the words. Nothing is saved here either. */
  async function findWithAi(text: string, by: "typed" | "ai", hearer?: string) {
    setPhase("reading");
    try {
      const got = await flow.read(text);
      const said = mealFrom(got.meal, meals, "");
      if (said) setMeal(said);
      review(got.items, { text, by, hearer, engine: got.engine, ai: got.ai, dropped: got.dropped, review: got.review, meal: !!said });
    } finally {
      setPhase("");
      check().catch(() => undefined);
    }
  }
  async function sendClip() {
    setPhase("hearing");
    try {
      const { text, engine } = await flow.hear();
      edit(text);
      await findWithAi(text, "ai", engine);
    } finally {
      setPhase("");
    }
  }
  const record = () =>
    run(async () => {
      // A new recording replaces the old proposals and the old clip.
      discard();
      flow.drop();
      setPhase("starting");
      const sub = device?.addListener?.("onRecording", () => setPhase("recording"));
      try {
        flow.recorded((await device!.recordClip!(QUIET_SECONDS, status?.clip_seconds ?? 60)).uri);
      } finally {
        sub?.remove();
        setPhase("");
      }
      await sendClip();
    });
  const allow = () =>
    run(async () => {
      try {
        const given = await api<Pick<Profile, "voice_consent">>("/voice/consent", "PUT", { version: status?.notice?.version });
        onVoiceConsent?.(given.voice_consent);
      } finally {
        // Also if the wording changed meanwhile: show what is true now.
        await check();
      }
    });
  /* Ask the server's rules to read the words. Nothing is saved: the list is shown to be checked. */
  async function find(text: string, by: "phone" | "typed") {
    const got = await api<Answer>("/capture/voice", "POST", { text });
    // Edited while the answer was on its way: it is for words no longer shown.
    if (!matchesWords(text, shown.current)) throw Error(CHANGED);
    const said = mealFrom(got.meal, meals, "");
    if (said) setMeal(said);
    review(got.items, { text, by, engine: got.engine, meal: !!said });
  }
  const stopListening = () => {
    if (closing.current) clearTimeout(closing.current);
    closing.current = null;
    void device?.stopListening?.().catch(() => undefined);
  };
  const listen = () =>
    run(async () => {
      setLive("");
      setListening(true);
      const sub = device?.addListener?.("onHeard", (e) => {
        const now = heard(e.text);
        setLive(now.text);
        if (closing.current) clearTimeout(closing.current);
        closing.current = now.stop ? setTimeout(stopListening, STOP_PAUSE_MS) : null;
      });
      try {
        const { text } = heard(await device!.listen!(QUIET_SECONDS));
        if (!text) throw Error("Nothing was heard. Try again, or type the foods.");
        edit(text);
        await find(text, "phone");
      } finally {
        sub?.remove();
        if (closing.current) clearTimeout(closing.current);
        closing.current = null;
        setListening(false);
        setLive("");
      }
    });
  // Leaving the screen switches the microphone off, drops what is on its way and deletes the clip.
  useEffect(
    () => () => {
      stopListening();
      flow.cancel();
      void (async () => {
        await device?.cancelClip?.();
        await device?.deleteClips?.();
      })().catch(() => undefined);
    },
    [flow],
  );
  function change(key: string, update: Partial<Review>) {
    setGroups((prev) =>
      prev.map((g) => (g.key === key ? { ...g, ...update } : g)),
    );
  }
  async function image(camera: boolean) {
    if (camera && !(await Picker.requestCameraPermissionsAsync()).granted)
      throw Error("Camera permission is required.");
    const received = await (
      camera ? Picker.launchCameraAsync : Picker.launchImageLibraryAsync
    )({ mediaTypes: ["images"], quality: 0.85 });
    if (received.canceled) return;
    const image = await preparePhoto(received.assets[0]);
    try {
      if (photoMode === "device" && device) {
        const labels = await device.classifyPhoto(image.uri);
        if (!labels.length) {
          review([]);
          return;
        }
        review((await api("/capture/device", "POST", { labels })).items);
      } else {
        const form = new FormData();
        await attach(form, image);
        form.append("allow_cloud", String(cloud));
        review((await api("/capture/photo", "POST", form, 48000)).items);
      }
    } finally {
      if (cloud) setPhotoMode(device ? "device" : "server");
      if (Platform.OS === "ios" && image.uri !== received.assets[0].uri) {
        const temp = new LocalFile(image.uri);
        if (temp.exists) temp.delete();
      }
    }
  }
  const itemRows = groups.map((g) => (
    <Section key={g.key} header={g.label}>
      {g.options.map((o) => (
        <Row
          key={o.id}
          title={o.name}
          subtitle={o.source + (g.suggested === o.id ? " · Suggested" : "")}
          selected={g.selected === o.id}
          role="radio"
          onPress={() =>
            change(g.key, {
              selected: o.id,
              weight: g.grams ? String(g.grams) : String(o.default_g),
            })
          }
        />
      ))}
      {!g.options.length && <Txt>No catalog match. Search by name below.</Txt>}
      {g.sure === false && (
        <View style={{ paddingHorizontal: space.lg, paddingTop: space.sm }}>
          <Txt v="footnote" tone="ink2">
            Not certain. Check the food and the grams.
          </Txt>
        </View>
      )}
      {voice && !!g.selected && !!amountNote(g) && (
        <View style={{ paddingHorizontal: space.lg, paddingTop: space.sm }}>
          <Txt v="footnote" tone="ink2">
            {amountNote(g)}
          </Txt>
        </View>
      )}
      {!!g.selected && (
        <Field
          label={"Grams of " + g.label}
          numeric
          value={g.weight}
          set={(v) => change(g.key, { weight: v })}
        />
      )}
      <Button
        small
        kind="plain"
        label="Remove this item"
        onPress={() => setGroups((gs) => gs.filter((v) => v.key !== g.key))}
      />
    </Section>
  ));
  const connections = mode === "Connections";
  return (
    <Screen
      title={
        connections
          ? "Connections"
          : voice
            ? "Voice log"
            : "Premium meal scan"
      }
      back={{ label: "Diary", onPress: back }}
    >
      {!!message && <Txt live>{message}</Txt>}
      {connections ? (
        <>
          <Section
            header="Daily activity"
            footer="Only one selected source contributes to a day. You can revoke permission in your device settings."
          >
            <Row title="Selected source" value={state?.provider || "manual"} />
            <Row title="Steps" value={String(state?.steps ?? "—")} />
            {!access?.hide_numbers && (
              <Row
                title="Active energy"
                value={
                  state?.active_kcal == null
                    ? "—"
                    : Math.round(state.active_kcal) + " kcal"
                }
              />
            )}
          </Section>
          {Platform.OS !== "web" && (
            <Section
              header={
                platform === "apple" ? "Apple Health" : "Android Health Connect"
              }
            >
              <Button
                label="Allow steps and active energy"
                busy={busy}
                onPress={() =>
                  run(async () => {
                    if (!device)
                      throw Error(
                        "Install the r7 native build to use device permissions.",
                      );
                    if (!(await device.requestHealth()))
                      throw Error("Permission was not granted.");
                    say(
                      "Permission request completed. Sync the diary date to read available totals.",
                    );
                  })
                }
              />
              <Button
                label={"Sync " + date}
                busy={busy}
                onPress={() =>
                  run(async () => {
                    if (!device)
                      throw Error("Install the r7 native build to sync.");
                    const v = await device.daily(date);
                    await api("/health-links/device/" + platform, "PUT", {
                      day: date,
                      steps: v.steps ?? null,
                      active_kcal: v.active_kcal ?? null,
                    });
                    await reload();
                    say(
                      v.steps == null && v.active_kcal == null
                        ? "No readable data for this date."
                        : "Daily activity synced.",
                    );
                  })
                }
              />
              <Button
                label="Remove imported device data"
                onPress={() =>
                  run(async () => {
                    await api("/health-links/" + platform, "DELETE");
                    await reload();
                  })
                }
              />
            </Section>
          )}
          <Section header="Fitbit through Google Health">
            <Button
              label={
                state?.fitbit_connected ? "Reconnect Fitbit" : "Connect Fitbit"
              }
              busy={busy}
              onPress={() =>
                run(async () => {
                  const v = await api("/health-links/fitbit/connect", "POST");
                  await Browser.openBrowserAsync(v.url);
                  await reload();
                })
              }
            />
            <Button
              label="Sync Fitbit"
              busy={busy}
              onPress={() =>
                run(async () => {
                  await api(
                    "/health-links/fitbit/sync?day=" + date,
                    "POST",
                    undefined,
                    45000,
                  );
                  await api("/health-links/primary/fitbit", "PUT");
                  await reload();
                  say("Fitbit synced.");
                })
              }
            />
            {state?.fitbit_connected && (
              <Button
                label="Disconnect Fitbit"
                onPress={() =>
                  run(async () => {
                    await api("/health-links/fitbit", "DELETE");
                    await reload();
                  })
                }
              />
            )}
            <Button
              label="Send selected foods to Fitbit"
              onPress={() => run(() => openAddons(date, "activity"))}
            />
            <Button
              label="Use manual steps"
              onPress={() =>
                run(async () => {
                  await api("/health-links/primary/manual", "PUT");
                  await reload();
                })
              }
            />
          </Section>
        </>
      ) : (
        <>
          {!voice && (
            <Section
              header="Suggest foods from a photo"
              footer={
                cloud
                  ? "The selected photo is sent to Google Gemini. You choose the foods and portions."
                  : photoMode === "device"
                    ? "Your phone analyzes the image. FitBuds matches suggested names to the catalog."
                    : "Your selected photo goes to the FitBuds server for food suggestions. You choose the foods and portions."
              }
            >
              {!!device && photoMode !== "device" && (
                <Button
                  label="Use phone recognition"
                  onPress={() => setPhotoMode("device")}
                />
              )}
              {access?.local_model && photoMode !== "server" && (
                <Button
                  label="Use FitBuds food model"
                  onPress={() => setPhotoMode("server")}
                />
              )}
              {access?.cloud_photo && (
                <Button
                  label={
                    cloud
                      ? "Use FitBuds recognition"
                      : "Use Google Gemini for this photo"
                  }
                  onPress={() => setPhotoMode(cloud ? "server" : "cloud")}
                />
              )}
              <Button
                kind="filled"
                label="Take meal photo"
                busy={busy}
                onPress={() => run(() => image(true))}
              />
              <Button
                label="Choose meal photo"
                busy={busy}
                onPress={() => run(() => image(false))}
              />
            </Section>
          )}
          {ai && status?.reason === "consent" && !!status.notice && (
            <Section header="Send your voice entries to AI?" footer={status.notice.phone + " " + status.notice.server}>
              {status.notice.companies.map((x) => (
                <React.Fragment key={x.company}>
                  <Row title={x.company + " receives"} subtitle={x.receives} />
                  <Row title="How long it is kept" subtitle={x.kept} />
                </React.Fragment>
              ))}
              <Row title="Your choice" subtitle="Turn it off at any time under More, Tracking and privacy. Without it, plain rules read what you type or dictate." />
              <Button kind="filled" label="Allow" busy={busy} onPress={allow} />
            </Section>
          )}
          {ai && !!status?.reason && status.reason !== "consent" && !!status.message && (
            <Banner
              text={status.message}
              action={status.reason === "age_unknown" && onAge ? { label: "Add my age", onPress: onAge } : undefined}
            />
          )}
          <Section header="Find foods">
            <Field
              label="Foods or spoken meal"
              value={words}
              set={edit}
              placeholder="150 g rice and 80 g beans"
            />
            {ai && !!phase && (
              <View style={{ paddingHorizontal: space.lg, paddingVertical: space.md, gap: space.sm }}>
                <Txt live>
                  {
                    {
                      starting: "Waiting for the microphone…",
                      recording: "Recording. Say the food, its grams and the meal, such as “150 grams of rice to lunch”.",
                      hearing: "Writing down what you said…",
                      reading: "Finding the foods…",
                    }[phase]
                  }
                </Txt>
                {phase === "recording" && (
                  <Txt v="footnote" tone="ink2">
                    {`It also stops and sends after ${QUIET_SECONDS} seconds of silence, or ${status?.clip_seconds ?? 60} seconds in all.`}
                  </Txt>
                )}
              </View>
            )}
            {ai && phase === "recording" && (
              <Button kind="filled" label="Stop and send" onPress={() => void device?.stopClip?.().catch(() => undefined)} />
            )}
            {ai && !!phase && (
              <Button
                kind="plain"
                label={phase === "recording" ? "Discard recording" : "Cancel"}
                onPress={() => {
                  if (phase === "starting" || phase === "recording") void device?.cancelClip?.().catch(() => undefined);
                  else flow.cancel();
                }}
              />
            )}
            {ai && !phase && !!status?.available && !!device?.recordClip && (
              <Button kind="filled" label="Record an entry" busy={busy} onPress={record} />
            )}
            {ai && !phase && !!status?.available && flow.waiting() && (
              <Button label="Send the recording again" busy={busy} onPress={() => run(sendClip)} />
            )}
            {ai && !phase && !!status?.available && (
              <Button label="Find matches" busy={busy} onPress={() => run(() => findWithAi(words, "typed"))} />
            )}
            {voice && asked && !phase && !listening && offersAi(status) && (
              <Button
                kind="plain"
                label={rules ? "Use AI instead" : "Use plain rules instead"}
                disabled={busy}
                onPress={() => {
                  discard();
                  flow.drop();
                  say("");
                  setRules(!rules);
                }}
              />
            )}
            {voice && !ai && !!device?.listen && listening && (
              <>
                <Txt live>
                  {live
                    ? "Heard: " + live
                    : "Listening… Say the food, its grams and the meal, such as “150 grams of rice to lunch”."}
                </Txt>
                <Button kind="filled" label="Stop listening" onPress={stopListening} />
                <Txt v="footnote" tone="ink2">
                  {`It also stops when you say “stop listening”, or after ${QUIET_SECONDS} seconds with nothing new heard.`}
                </Txt>
              </>
            )}
            {voice && !ai && asked && !!device?.listen && !listening && (
              <Button kind="filled" label="Start listening" busy={busy} onPress={listen} />
            )}
            {voice && !ai && asked && !!device && !device.listen && (
              <Button
                label="Dictate meal"
                busy={busy}
                onPress={() =>
                  run(async () => {
                    const { text } = heard(await device.dictate());
                    edit(text);
                    await find(text, "phone");
                  })
                }
              />
            )}
            {!ai && asked && !listening && (
              <Button label="Find matches" busy={busy} onPress={() => run(() => find(words, "typed"))} />
            )}
          </Section>
          {voice && !!read && !!groups.length && (
            <Txt v="footnote" tone="ink2">
              {credit(read.by, read.engine, read.ai, read.hearer) +
                (read.dropped ? " Part of the answer didn’t match your words and was left out." : "")}
            </Txt>
          )}
          {itemRows}
          {!!groups.length && (
            <View>
              {voice && !!read && !read.meal && (
                <Txt v="footnote" tone="ink2">
                  No meal was heard. Choose one.
                </Txt>
              )}
              <Segmented
                label="Meal"
                value={meal}
                onChange={setMeal}
                options={meals.map((m) => ({ value: m, label: mealName(m) }))}
              />
              <Button
                kind="filled"
                label={voice ? "Add to " + meal : "Log selected foods"}
                busy={busy}
                onPress={() =>
                  run(async () => {
                    // The only place a spoken entry is saved: after the person has checked it.
                    if (!matchesWords(read?.text, shown.current)) throw Error(CHANGED);
                    const { entries, error } = toSave(groups, date, meal, voice ? "search" : "scan");
                    if (!entries) throw Error(error);
                    await api("/capture/log", "POST", { entries, ...(read?.review && { review: read.review }) });
                    done();
                  })
                }
              />
            </View>
          )}
        </>
      )}
    </Screen>
  );
}
