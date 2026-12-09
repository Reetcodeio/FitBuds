import React, { useEffect, useRef, useState } from "react";
import { Platform, View } from "react-native";
import * as Crypto from "expo-crypto";
import * as Picker from "expo-image-picker";
import * as Browser from "expo-web-browser";
import { File as LocalFile } from "expo-file-system";
import { requireOptionalNativeModule } from "expo-modules-core";
import { api, base } from "./client";
import { attach, preparePhoto, meals, mealName } from "./Logger";
import { Screen, Section, Row, Button, Field, Segmented, Txt } from "./ui";

type Device = {
  requestHealth(): Promise<boolean>;
  daily(day: string): Promise<{ steps?: number; active_kcal?: number }>;
  classifyPhoto(uri: string): Promise<string[]>;
  dictate(): Promise<string>;
};
const device = requireOptionalNativeModule("FitBudsDevice") as Device | null;
const platform = Platform.OS === "ios" ? "apple" : "android";
type Match = { id: string; name: string; source: string; default_g: number };
type Group = { label: string; options: Match[]; grams?: number | null };
type Review = Group & { key: string; selected: string; weight: string };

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
}: {
  mode: string;
  date: string;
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
  const [meal, setMeal] = useState("lunch");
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
  function review(items: Group[]) {
    setGroups(
      items.map((item) => ({
        ...item,
        key: Crypto.randomUUID(),
        selected: "",
        weight: String(item.grams ?? ""),
      })),
    );
    if (!items.length)
      say("No foods could be identified. Enter a food name to search.");
  }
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
          subtitle={o.source}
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
          : mode === "Voice"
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
          {mode !== "Voice" && (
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
          <Section header="Find foods">
            <Field
              label="Foods or spoken meal"
              value={words}
              set={setWords}
              placeholder="150 g rice and 80 g beans"
            />
            {mode === "Voice" && !!device && (
              <Button
                label="Dictate meal"
                busy={busy}
                onPress={() =>
                  run(async () => {
                    const text = await device.dictate();
                    setWords(text);
                    review(
                      (await api("/capture/voice", "POST", { text })).items,
                    );
                  })
                }
              />
            )}
            <Button
              label="Find matches"
              busy={busy}
              onPress={() =>
                run(async () =>
                  review(
                    (await api("/capture/voice", "POST", { text: words }))
                      .items,
                  ),
                )
              }
            />
          </Section>
          {itemRows}
          {!!groups.length && (
            <View>
              <Segmented
                label="Meal"
                value={meal}
                onChange={setMeal}
                options={meals.map((m) => ({ value: m, label: mealName(m) }))}
              />
              <Button
                kind="filled"
                label="Log selected foods"
                busy={busy}
                onPress={() =>
                  run(async () => {
                    const entries = groups
                      .filter((g) => g.selected)
                      .map((g) => ({
                        id: g.key,
                        date,
                        meal,
                        food_id: g.selected,
                        grams: Number(g.weight),
                        source: mode === "Voice" ? "search" : "scan",
                      }));
                    if (
                      !entries.length ||
                      entries.some((e) => !(e.grams > 0 && e.grams <= 5000))
                    )
                      throw Error(
                        "Choose a match and enter grams for each selected food.",
                      );
                    await api("/capture/log", "POST", { entries });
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
