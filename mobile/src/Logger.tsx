import React, { useCallback, useEffect, useRef, useState } from "react";
import { AppState, Image, Linking, Platform, ScrollView, StyleSheet, useWindowDimensions, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import * as Picker from "expo-image-picker";
import { File as CacheFile } from "expo-file-system";
import { ImageManipulator, SaveFormat } from "expo-image-manipulator";
import { CameraView, useCameraPermissions } from "expo-camera";
import * as Crypto from "expo-crypto";
import { photoVision, suggestFromDevice } from "./deviceFoodPhoto";
import { isRetail, type LookupIssue, lookupIssue, retailDigits } from "./barcode";
import { BarcodeStatus } from "./BarcodeStatus";
import { PortionMicros } from "./Micronutrients";
import { afterPause, matching, PAUSE_MS, searchIssue, splitPackaged } from "./foodSearch";
import { api, ApiError, day, fmt, Food, longDate, mealNow, num, Profile, sb } from "./client";
import {
  Banner,
  Button,
  ChoiceList,
  Empty,
  Field,
  Icon,
  IconButton,
  Row,
  Screen,
  Section,
  Segmented,
  Tiles,
  Txt,
  Working,
} from "./ui";
import { space, useTheme } from "./theme";
import {
  ChipRow,
  ConfirmPill,
  GlassButton,
  Grid,
  MatchChip,
  ModeSwitch,
  SCAN_BG,
  ScanFrame,
  SearchBar,
  Shutter,
  StatusPill,
} from "./premium";
import publicCatalog from "../assets/catalog.json";

export const meals = ["breakfast", "lunch", "dinner", "snacks"];
export const mealName = (m: string) => m[0].toUpperCase() + m.slice(1);
const mealOptions = meals.map((m) => ({ value: m, label: mealName(m) }));
const cap = (s: string) => s[0].toUpperCase() + s.slice(1);

export type NewEntry = { id: string; date: string; meal: string };
type ReadCode = { data: string; type: string };
// A glass, a can, a small bottle and a large bottle.
const WATER_AMOUNTS = [250, 330, 500, 750];

type Asset = { uri: string; mimeType?: string | null; file?: File };
export async function preparePhoto(asset: Picker.ImagePickerAsset): Promise<Asset> {
  if (Platform.OS !== "ios") return asset;
  const context = ImageManipulator.manipulate(asset.uri);
  try {
    if (Math.max(asset.width, asset.height) > 1600) {
      context.resize(asset.width >= asset.height ? { width: 1600 } : { height: 1600 });
    }
    const rendered = await context.renderAsync();
    try {
      const jpeg = await rendered.saveAsync({ format: SaveFormat.JPEG, compress: 0.82 });
      return { uri: jpeg.uri, mimeType: "image/jpeg" };
    } finally {
      rendered.release();
    }
  } finally {
    context.release();
  }
}
export async function attach(form: FormData, image: Asset) {
  if (Platform.OS === "web") {
    const blob = image.file || (await (await fetch(image.uri)).blob());
    form.append("photo", blob, "dish.jpg");
  } else
    form.append("photo", {
      uri: image.uri,
      name: "dish.jpg",
      type: image.mimeType || "image/jpeg",
    } as unknown as Blob);
}

/* Serving sizes a food can be logged in. As in MyFitnessPal, the amount is a serving
   size times a number of servings. Grams are always offered for weighed portions. */
export type Size = { key: string; label: string; g: number };
export function sizes(f: Food): Size[] {
  if (f.kind === "quick") return [{ key: f.unit, label: "1 serving", g: f.default_g }];
  const base = f.serving_label || "1 " + f.unit;
  const out = [{ key: f.unit, label: `${base} (${num(f.default_g)} g)`, g: f.default_g }];
  if (f.kind === "dish") out.push({ key: "ladle", label: "1 ladle (75 g)", g: 75 });
  out.push({ key: "grams", label: "Grams", g: 1 });
  return out;
}
export const servingText = (f: Food) =>
  f.kind === "quick" ? "1 serving" : (f.serving_label || "1 " + f.unit) + ", " + num(f.default_g) + " g";
/* 1.5 → "1½", 0.5 → "½", 1.33 → "1.33" */
export function amount(v: number) {
  if (!Number.isFinite(v)) return "—";
  const whole = Math.floor(v + 1e-9),
    rest = v - whole;
  if (Math.abs(rest) < 0.01) return String(whole);
  if (Math.abs(rest - 0.5) < 0.01) return (whole ? whole : "") + "½";
  return String(+v.toFixed(2));
}
const decimal = (s: string) => {
  const t = s.trim();
  if (!t) return null;
  const v = Number(t);
  return Number.isFinite(v) && v >= 0 ? v : NaN;
};
const LABEL_FIELDS = [
  ["kcal", "Calories", "kcal"],
  ["protein", "Protein", "g"],
  ["carbs", "Carbohydrate", "g"],
  ["fat", "Fat", "g"],
  ["fiber", "Fibre", "g"],
  ["sugar", "Sugars", "g"],
  ["sodium", "Sodium", "mg"],
] as const;
const OFFLINE =
  "You’re offline. Search by name now, or try again when you’re connected.";
const SLOW_PHOTO =
  "The photo took too long to check. Try again, search by name, or type the barcode.";

export function Logger({
  profile,
  initial,
  edit,
  onAdd,
  onLogged,
  onDone,
  start = "search",
  meal: startMeal,
  date,
  allFoods,
  savedMeals,
  loadSavedMeals,
  onLogSaved,
  onImmersive,
}: {
  profile: Profile;
  initial?: Food;
  edit?: any;
  // Takes over saving a new entry: what to send, and the same entry as the diary shows it.
  onAdd?: (body: NewEntry, shown: any) => void;
  // An entry the server has saved while this screen stays open.
  onLogged?: (entry: any) => void;
  onDone: (msg: string, saved?: any) => void;
  start?: string;
  meal?: string;
  date: string;
  allFoods: Food[];
  // null until loaded: saved meals arrive after Today.
  savedMeals: { id: string; name: string }[] | null;
  // Joins the load already running, or asks again if it failed.
  loadSavedMeals?: () => Promise<void>;
  onLogSaved: (id: string, meal: string) => void;
  onImmersive?: (on: boolean) => void;
}) {
  const { c, reduceMotion } = useTheme();
  const { width: screenW, height: screenH } = useWindowDimensions();
  const insets = useSafeAreaInsets();
  const quickEdit = !!edit && initial?.kind === "quick";
  const [stage, setStage] = useState(
      quickEdit ? "quick" : initial ? "portion" : start === "barcode" ? "scan" : start,
    ),
    [mode, setMode] = useState(start === "barcode" ? "barcode" : "food"),
    [phase, setPhase] = useState<"live" | "analyzing" | "result">("live"),
    [chosen, setChosen] = useState(0),
    [torch, setTorch] = useState(false),
    [step, setStep] = useState(0),
    [from, setFrom] = useState(initial ? "outside" : "search"),
    [f, setF] = useState<Food | undefined>(initial),
    [scan, setScan] = useState<any>(),
    [img, setImg] = useState<Asset | undefined>(),
    [sample, setSample] = useState(false),
    [q, query] = useState(""),
    [searching, setSearching] = useState(true),
    [group, setGroup] = useState(""),
    [foods, found] = useState<Food[]>([]),
    [mine, setMine] = useState<Food[] | null>(null),
    [tab, setTab] = useState("All"),
    [added, setAdded] = useState<Record<string, boolean>>({}),
    [note, setNote] = useState(""),
    [busy, setBusy] = useState(false),
    [err, error] = useState(""),
    // Why the last food search failed, or "". Counting attempts lets Try again ask once more.
    [searchFailed, setSearchFailed] = useState(""),
    [attempt, setAttempt] = useState(0),
    // My meals or My foods didn't load. Kept apart from the message, which can be dismissed.
    [listFailed, setListFailed] = useState(false),
    [meal, setMeal] = useState<string>(edit?.meal || startMeal || mealNow()),
    [size, setSize] = useState(
      edit?.source === "weighed" ? "grams" : initial?.unit || "serving",
    ),
    [servings, setServings] = useState(() => {
      if (!edit) return "1";
      if (edit.source === "weighed") return String(edit.grams);
      return String(+(edit.grams / (initial?.default_g || edit.grams)).toFixed(2));
    }),
    [oil, setOil] = useState(edit?.oil || "normal"),
    [preview, show] = useState<any>(),
    [previewErr, pErr] = useState(""),
    [nonce, retry] = useState(0),
    [entryId, setEntryId] = useState(edit?.id || Crypto.randomUUID()),
    [source, setSource] = useState(edit?.source || "search"),
    [milk, setMilk] = useState(edit?.milk ?? profile.chai_milk),
    [sugar, setSugar] = useState(edit?.sugar ?? profile.chai_sugar),
    [code, setCode] = useState(""),
    [symbology, setSymbology] = useState(""),
    [looking, setLooking] = useState(false),
    [issue, setIssue] = useState<LookupIssue | null>(null),
    [cameraReady, setCameraReady] = useState(false),
    [cameraIssue, setCameraIssue] = useState(""),
    [waterName, setWaterName] = useState(""),
    [waterMl, setWaterMl] = useState(""),
    [waterBack, setWaterBack] = useState("scan"),
    [name, setName] = useState(""),
    [serv, setServ] = useState("100"),
    [label, setLabel] = useState<Record<string, string>>({}),
    [quickVals, setQuick] = useState<Record<string, string>>(() =>
      quickEdit
        ? {
            name: initial!.name === "Quick add" ? "" : initial!.name,
            ...Object.fromEntries(
              ["kcal", "protein", "carbs", "fat"].map((k) => [
                k,
                initial!.per100?.[k] ? String(+(initial!.per100[k] as number).toFixed(1)) : "",
              ]),
            ),
          }
        : {},
    ),
    [made, setMade] = useState<Record<string, string>>({ serving_label: "1 serving" }),
    [permit, askPermit, refreshPermit] = useCameraPermissions(),
    [ingredients, details] = useState(false);
  const cam = useRef<CameraView>(null);
  const waterKey = useRef(""),
    permissionAsked = useRef(false),
    working = useRef(false),
    mounted = useRef(true),
    // The scan feedback already sent for this scan, so a retried save never resends it.
    feedback = useRef(""),
    // The barcode camera reports the same code many times a second. Read it once.
    reading = useRef(false),
    // Counts lookups, so an answer to a cancelled or replaced one is ignored.
    lookups = useRef(0),
    // The code the label form was last opened for.
    labelFor = useRef(""),
    // Idempotency keys: a retried quick add or new food never creates a second one.
    quickKey = useRef<string>(edit?.id || Crypto.randomUUID()),
    // The same for one-tap adds, by food and meal, until the server confirms each.
    logKeys = useRef<Record<string, string>>({}),
    madeKey = useRef<string>(Crypto.randomUUID());
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  useEffect(() => {
    if (Platform.OS !== "ios" || !img) return;
    return () => {
      const copy = new CacheFile(img.uri);
      if (copy.exists) copy.delete();
    };
  }, [img]);
  const stopLookup = () => {
    lookups.current++;
    setLooking(false);
  };
  const go = (s: string) => {
    error("");
    // Leaving the Barcode screen ends its lookup.
    stopLookup();
    if (s === "scan") setIssue(null);
    setStage(s);
  };
  const run = async (fn: () => Promise<void>) => {
    if (working.current) return;
    working.current = true;
    error("");
    setBusy(true);
    try {
      await fn();
    } catch (e) {
      error((e as Error).message);
    } finally {
      working.current = false;
      setBusy(false);
    }
  };
  const choose = (food: Food, via: string) => {
    setFrom(stage);
    setF(food);
    setSize(food.unit);
    setServings("1");
    setOil("normal");
    setSource(via);
    setEntryId(edit?.id || Crypto.randomUUID());
    details(false);
    // Found or labelled now, so an earlier "not listed" no longer holds.
    setIssue(null);
    go("portion");
  };
  const publicItems = useCallback(
    () =>
      publicCatalog.map((v) => ({
        ...v,
        default_g:
          v.unit === "katori"
            ? profile.portions.katori
            : v.unit === "roti"
              ? profile.portions.roti
              : v.portion,
      })),
    [profile.portions],
  );
  const get = (key: string) =>
    allFoods.find((v) => v.id === key) || publicItems().find((v) => v.id === key);
  // The offline fallback uses the newest list, but a list that arrives later doesn't search again.
  const offlineFoods = useRef(allFoods);
  useEffect(() => {
    offlineFoods.current = allFoods;
  }, [allFoods]);
  const blank = !q.trim() && !group;
  // Today loads the food list in the background. Reuse it when opening Add food
  // instead of making the same hosted search request again.
  useEffect(() => {
    if (stage !== "search" || tab !== "All" || !allFoods.length) return;
    if (!blank) {
      // The list arrived after the typing: show its matches until the server answers.
      found((v) => (v.length ? v : matching(allFoods, q, group)));
      return;
    }
    found(allFoods);
    setSearchFailed("");
    setSearching(false);
  }, [q, group, blank, stage, tab, allFoods]);
  useEffect(() => {
    if (stage !== "search" || tab !== "All" || (blank && offlineFoods.current.length)) return;
    setSearching(true);
    found(matching(offlineFoods.current, q, group));
    return afterPause(
      () =>
        api<Food[]>(
          "/foods/search?q=" +
            encodeURIComponent(q) +
            (group ? "&group=" + encodeURIComponent(group) : ""),
        ),
      (list) => {
        found(list);
        setSearchFailed("");
        setSearching(false);
      },
      (e) => {
        setSearchFailed(e instanceof ApiError ? searchIssue(e.status, e.timedOut) : searchIssue(500));
        found(matching(sb ? offlineFoods.current : (publicItems() as unknown as Food[]), q, group));
        setSearching(false);
      },
      q.trim() ? PAUSE_MS : 0,
    );
  }, [q, group, blank, stage, tab, publicItems, attempt]);
  useEffect(() => {
    if (stage !== "search" || tab !== "My meals" || savedMeals || !loadSavedMeals) return;
    let active = true;
    setListFailed(false);
    loadSavedMeals().catch((e) => { if (active) { setListFailed(true); error(e.message); } });
    return () => {
      active = false;
    };
  }, [stage, tab, savedMeals, loadSavedMeals, attempt]);
  useEffect(() => {
    if (stage !== "search" || tab !== "My foods" || mine) return;
    let active = true;
    setListFailed(false);
    api<Food[]>("/foods/mine")
      .then((v) => active && setMine(v))
      .catch((e) => { if (active) { setListFailed(true); error(e.message); } });
    return () => {
      active = false;
    };
  }, [stage, tab, mine, attempt]);
  const startWater = (name: string, back: string) => {
    waterKey.current = Crypto.randomUUID();
    setWaterName(name);
    setWaterMl("");
    setWaterBack(back);
    go("water");
  };
  const recognize = async (asset: Asset) => {
    // Android food mode: classify on the phone when the native module is present.
    if (mode === "food" && photoVision) {
      try {
        return await suggestFromDevice(photoVision, asset.uri);
      } catch (e) {
        if (e instanceof ApiError && e.status === 0) throw Error(e.timedOut ? SLOW_PHOTO : OFFLINE);
        throw e;
      }
    }
    const form = new FormData();
    await attach(form, asset);
    try {
      if (mode === "barcode") {
        const result = await api<{ codes: ReadCode[] }>("/scanner/barcode-photo", "POST", form);
        return { route: "barcodes", codes: result.codes };
      }
      return await api("/recognize", "POST", form);
    } catch (e) {
      if (e instanceof ApiError && e.status === 0) throw Error(e.timedOut ? SLOW_PHOTO : OFFLINE);
      throw e;
    }
  };
  /* Show the scan animation while the photo is checked: at least 1.5 s, so the steps
     can be read, and none of it with Reduce Motion. */
  const analyze = async (get: () => Promise<any>) => {
    setScan(null);
    setPhase("analyzing");
    setStep(0);
    const t0 = Date.now();
    let s: any;
    try {
      s = await get();
    } catch (e) {
      setPhase("result");
      throw e;
    }
    const wait = reduceMotion ? 0 : Math.max(0, 1500 - (Date.now() - t0));
    if (wait) await new Promise((r) => setTimeout(r, wait));
    if (!mounted.current) return;
    feedback.current = "";
    setScan(s);
    setChosen(0);
    setPhase("result");
    if (s.route === "water") {
      startWater("Possible drinking water", "scan");
      return;
    }
    if (s.route === "barcodes" && s.codes.length === 1) {
      void lookup(s.codes[0].data, s.codes[0].type);
      return;
    }
    if (s.route === "group") {
      setGroup(s.group);
      setFrom("scan");
      setTab("All");
      go("search");
    }
  };
  const takeAsset = async (asset: Asset) => {
    if (!mounted.current) {
      if (Platform.OS === "ios") new CacheFile(asset.uri).delete();
      return;
    }
    setImg(asset);
    setSample(false);
    await analyze(() => recognize(asset));
  };
  const fromLibrary = async () => {
    const result = await Picker.launchImageLibraryAsync({
      mediaTypes: ["images"],
      quality: Platform.OS === "ios" ? 1 : 0.75,
      exif: false,
    });
    if (result.canceled) return;
    setImg(undefined);
    await takeAsset(await preparePhoto(result.assets[0]));
  };
  const capture = async () => {
    if (!cameraReady || !cam.current) throw Error("The camera isn’t ready yet. Try again in a moment.");
    const shot = await cam.current.takePictureAsync({ quality: 0.85 });
    if (!shot) return;
    setTorch(false);
    await takeAsset(
      await preparePhoto({ uri: shot.uri, width: shot.width, height: shot.height } as Picker.ImagePickerAsset),
    );
  };
  const loadSample = async (scenario = "dish") => {
    setSample(true);
    setImg(undefined);
    await analyze(() => api("/dev/sample?scenario=" + scenario, "POST"));
  };
  const retake = () => {
    setImg(undefined);
    setSample(false);
    setScan(null);
    setTorch(false);
    setCameraIssue("");
    if (img || sample || stage !== "scan" || cameraIssue) setCameraReady(false);
    reading.current = false;
    setPhase("live");
    error("");
  };
  // The full-screen scanner hides the tab bar.
  useEffect(() => {
    onImmersive?.(stage === "scan");
  }, [stage, onImmersive]);
  useEffect(() => () => onImmersive?.(false), [onImmersive]);
  // Ask for the camera when the scanner opens, once.
  useEffect(() => {
    if (stage === "scan" && Platform.OS !== "web" && permit && !permit.granted && permit.canAskAgain && !permissionAsked.current) {
      permissionAsked.current = true;
      askPermit().catch((e) => error(e.message));
    }
  }, [stage, permit, askPermit]);
  useEffect(() => {
    if (stage !== "scan") {
      setCameraReady(false);
      reading.current = false;
      return;
    }
    if (Platform.OS === "web") return;
    const listener = AppState.addEventListener("change", (state) => {
      if (state === "active") refreshPermit().catch((e) => error(e.message));
    });
    return () => listener.remove();
  }, [stage, refreshPermit]);
  useEffect(() => {
    if (phase !== "analyzing") return;
    const id = setInterval(() => setStep((k) => Math.min(k + 1, 2)), 520);
    return () => clearInterval(id);
  }, [phase]);
  const sizeList = f ? sizes(f) : [];
  const sz = sizeList.find((s) => s.key === size) || sizeList[0];
  const count = Number(servings.replace(",", "."));
  const grams = sz && servings.trim() && Number.isFinite(count) && count > 0 ? +(count * sz.g).toFixed(1) : 0;
  const payload = {
    food_id: f?.id,
    grams,
    oil,
    source: size === "grams" ? "weighed" : source === "weighed" ? "search" : source,
    milk,
    sugar,
    scan_id: scan?.id || edit?.scan_id || null,
  };
  const data = JSON.stringify({ ...payload, diary_entry_id: edit?.id });
  const badAmount = !grams || grams > 5000;
  useEffect(() => {
    if (stage !== "portion" || !f) return;
    let active = true;
    show(null);
    pErr("");
    if (badAmount) {
      pErr(grams > 5000 ? "That’s more than 5 kg. Check the number of servings." : "Enter the number of servings.");
      return;
    }
    const t = setTimeout(() => {
      api("/nutrition/preview", "POST", JSON.parse(data))
        .then((r) => active && show(r))
        .catch((e) => active && pErr(e.message));
    }, 150);
    return () => {
      active = false;
      clearTimeout(t);
    };
  }, [data, stage, f, nonce, badAmount, grams]);
  const save = async () => {
    if (!preview || !f) return;
    const key = scan?.id ? scan.id + "/" + f.id : "";
    if (key && feedback.current !== key) {
      const form = new FormData();
      form.append("food_id", f.id);
      if (profile.memory || profile.share_photos) {
        form.append("proof", scan.ticket);
        if (sample) form.append("sample_photo", "true");
        else if (img) await attach(form, img);
      }
      try {
        await api("/scans/" + scan.id + "/feedback", "POST", form);
      } catch (e) {
        // Feedback improves recognition but must never block logging the meal.
        // 409: this scan already recorded another dish; 422: the photo proof expired.
        if (!(e instanceof ApiError && [409, 422].includes(e.status))) throw e;
      }
      feedback.current = key;
    }
    const b = { ...payload, id: entryId, date: edit?.date || date, meal };
    if (!edit && onAdd) {
      setImg(undefined);
      // The preview is the server's own calculation for exactly this food and amount.
      onAdd(b, { ...b, ...preview });
      return;
    }
    const saved = await api("/diary" + (edit ? "/" + entryId : ""), edit ? "PATCH" : "POST", b);
    setImg(undefined);
    onDone(edit ? "Saved " + f.name : "Added " + f.name + " to " + mealName(meal), saved);
  };
  /* One tap on + logs the default serving, like MyFitnessPal's quick log in search. */
  const quickLog = (v: Food) =>
    run(async () => {
      const key = meal + "/" + v.id;
      logKeys.current[key] ||= Crypto.randomUUID();
      const saved = await api("/diary", "POST", {
        id: logKeys.current[key],
        date,
        meal,
        food_id: v.id,
        grams: v.default_g,
        source: "search",
        milk: profile.chai_milk,
        sugar: profile.chai_sugar,
      });
      delete logKeys.current[key];
      onLogged?.(saved);
      setAdded((a) => ({ ...a, [v.id]: true }));
      setNote("Added " + v.name + " to " + mealName(meal) + ".");
    });
  const remove = () =>
    run(async () => {
      await api("/diary/" + edit.id, "DELETE");
      onDone("Removed " + (edit.name || "the entry"));
    });
  const saveQuick = async () => {
    const vals = Object.fromEntries(
      ["kcal", "protein", "carbs", "fat"].map((k) => [k, decimal(quickVals[k] || "")]),
    );
    if (Object.values(vals).some((v) => Number.isNaN(v)))
      throw Error("Use numbers only, for example 250 or 12.5.");
    if (!vals.kcal && !vals.protein && !vals.carbs && !vals.fat)
      throw Error("Enter the calories, or the protein, carbs and fat.");
    const id = quickKey.current;
    const r = await api<any>("/diary/quick" + (quickEdit ? "/" + id : ""), quickEdit ? "PUT" : "POST", {
      id,
      date: edit?.date || date,
      meal,
      name: (quickVals.name || "").trim(),
      ...vals,
    });
    onDone(
      (quickEdit ? "Saved quick add, " : "Quick-added ") +
        fmt(r.nutrients.kcal) +
        " kcal" +
        (quickEdit ? "" : " to " + mealName(meal)),
      r,
    );
  };
  const saveMade = async () => {
    const g = decimal(made.serving_g || "");
    if (!(made.name || "").trim()) throw Error("Enter the food name.");
    if (!g) throw Error("Enter the weight of one serving in grams.");
    const nutrients = Object.fromEntries(
      LABEL_FIELDS.map(([k]) => [k, decimal(made[k] || "")]),
    );
    if (Object.values(nutrients).some((v) => Number.isNaN(v)))
      throw Error("Use numbers only, for example 250 or 12.5.");
    if (nutrients.kcal == null) throw Error("Enter the calories in one serving.");
    const food = await api<Food>("/foods/mine", "POST", {
      id: madeKey.current,
      name: made.name.trim(),
      brand: (made.brand || "").trim(),
      serving_label: (made.serving_label || "").trim() || "1 serving",
      serving_g: g,
      nutrients,
    });
    madeKey.current = Crypto.randomUUID();
    setMade({ serving_label: "1 serving" });
    setMine(null);
    choose(food, "search");
  };
  /* Look a code up from the Barcode screen, which says what is happening and why it failed. Not under
     run(): the person can cancel, and an answer that arrives after that is ignored. */
  const lookup = async (raw: string, type = "") => {
    const value = retailDigits(raw);
    go("digits");
    setCode(value);
    setSymbology(type);
    if (!isRetail(value)) {
      setIssue(lookupIssue(422, "A product has an 8, 12, 13 or 14 digit barcode. Include any leading zeros."));
      return;
    }
    const mine = ++lookups.current;
    setIssue(null);
    setLooking(true);
    try {
      const item = await api("/foods/barcode/" + value + "?hydration=true&symbology=" + encodeURIComponent(type));
      if (mine !== lookups.current || !mounted.current) return;
      if (item.kind === "water") startWater(item.name, "digits");
      else choose(item, "barcode");
    } catch (e) {
      if (mine !== lookups.current || !mounted.current) return;
      setLooking(false);
      const { status, message, timedOut } = e instanceof ApiError ? e : { status: 500, message: "", timedOut: false };
      setIssue(lookupIssue(status, message, timedOut, value));
    }
  };
  /* Keep what was typed when coming back to the same package, and start empty for another one. */
  const openLabel = () => {
    const value = retailDigits(code);
    if (labelFor.current !== value) {
      labelFor.current = value;
      setName("");
      setServ("100");
      setLabel({});
    }
    setCode(value);
    go("label");
  };
  const groups = [
    ...new Set((allFoods.length ? allFoods : publicItems()).map((v) => v.group)),
  ].sort();
  const browse = (gr = "") => {
    query("");
    setGroup(gr);
    setTab("All");
    go("search");
  };
  const openScanner = (m: string) => {
    setMode(m);
    retake();
    go("scan");
  };
  const tryAgain = () => {
    error("");
    setAttempt((n) => n + 1);
  };
  const errorBanner = !!err && (
    <Banner
      error
      text={err}
      action={err === OFFLINE ? { label: "Search by name", onPress: () => browse() } : undefined}
      onClose={() => error("")}
    />
  );
  const toSearch = { label: "Add food", onPress: () => go("search") };
  const hide = profile.hide_numbers;
  const onDay = date === day() ? "" : " · " + longDate(date);
  const foodRow = (v: Food, showSource = false) => {
    const kcal = hide || v.serving_kcal == null ? "" : fmt(v.serving_kcal) + " kcal";
    return (
      <Row
        key={v.id}
        title={v.name}
        subtitle={(showSource ? v.source + " · " : "") + servingText(v) + (kcal ? " · " + kcal : "")}
        chevron={false}
        label={[v.name, servingText(v), kcal].filter(Boolean).join(", ")}
        onPress={() => choose(v, scan?.id ? "scan" : "search")}
        trailing={
          <IconButton
            icon="plus"
            label={"Add " + v.name + " to " + meal}
            done={!!added[v.id]}
            disabled={busy}
            onPress={() => quickLog(v)}
          />
        }
      />
    );
  };

  /* ---------- Add food: search first, like MyFitnessPal ---------- */
  if (stage === "search") {
    const browsing = !q.trim() && !group;
    const visible = browsing ? foods.filter((v) => v.recent || v.favorite) : foods;
    const shown = visible.slice(0, 60);
    const sections = splitPackaged(shown);
    return (
      <Screen
        title={group || "Add food"}
        back={
          from === "scan" && scan
            ? { label: "Scanner", onPress: () => go("scan") }
            : group
              ? { label: "Add food", onPress: () => setGroup("") }
              : { label: "Diary", onPress: () => onDone("") }
        }
      >
        <View style={{ gap: space.sm }}>
          <Segmented label="Meal" options={mealOptions} value={meal} onChange={setMeal} />
          {!!onDay && (
            <Txt v="footnote" tone="ink2" center>
              Logging to {longDate(date)}
            </Txt>
          )}
        </View>
        <SearchBar
          label="Search for a food"
          placeholder="Avocado toast, dal, salmon…"
          value={q}
          set={(v) => {
            query(v);
            setTab("All");
          }}
          actions={[{ icon: "barcode", label: "Scan a barcode", onPress: () => openScanner("barcode") }]}
        />
        {/* Other ways to log, out of the way of the results once typing starts. */}
        {!q.trim() && <Tiles
          items={[
            { icon: "scan", label: "Scan meal", onPress: () => openScanner("food") },
            { icon: "barcode", label: "Barcode", onPress: () => openScanner("barcode") },
            { icon: "bolt", label: "Quick add", onPress: () => go("quick") },
          ]}
        />}
        {!!note && <Banner text={note} onClose={() => setNote("")} />}
        {errorBanner}
        <Segmented
          label="Show"
          options={["All", "My meals", "My foods"]}
          value={tab}
          onChange={setTab}
        />
        {tab === "My meals" ? (
          !savedMeals ? (
            listFailed ? <Button label="Try again" onPress={tryAgain} /> : <Working text="Loading your meals…" />
          ) : savedMeals.length ? (
            <Section footer="Save a meal from the Diary: tap More next to Breakfast, Lunch, Dinner or Snacks.">
              {savedMeals.map((m) => (
                <Row
                  key={m.id}
                  title={m.name}
                  chevron={false}
                  trailing={
                    <IconButton
                      icon="plus"
                      label={"Add " + m.name + " to " + meal}
                      done={!!added["meal-" + m.id]}
                      onPress={() => {
                        setAdded((a) => ({ ...a, ["meal-" + m.id]: true }));
                        onLogSaved(m.id, meal);
                      }}
                    />
                  }
                />
              ))}
            </Section>
          ) : (
            <Empty
              title="No saved meals yet"
              text="Log a meal you eat often, then in the Diary tap More next to it and choose Save as a meal."
            />
          )
        ) : tab === "My foods" ? (
          <>
            <Section>
              <Row
                action
                title="Create a food"
                leading={<Icon name="plus" color={c.accentInk} weight={2.2} />}
                onPress={() => go("create")}
              />
            </Section>
            {!mine ? (
              listFailed ? <Button label="Try again" onPress={tryAgain} /> : <Working text="Loading your foods…" />
            ) : mine.length ? (
              <Section footer="Foods you created and package labels you entered.">{mine.map((v) => foodRow(v))}</Section>
            ) : (
              <Empty
                title="No foods of your own yet"
                text="Create a food for something you eat that isn’t in the list, like a family recipe or a local brand."
              />
            )}
          </>
        ) : (
          <>
            <ChipRow label="Food groups" options={groups} value={group} onChange={setGroup} />
            {!!searchFailed && !searching && (
              <Banner text={searchFailed} action={{ label: "Try again", onPress: tryAgain }} />
            )}
            {searching && (!browsing || !foods.length) && (
              <Working text={shown.length ? "Searching for more…" : "Searching…"} />
            )}
            {!shown.length ? searching ? null : searchFailed ? (
              // Not "No matches": the full list wasn't searched.
              <Txt tone="ink2" center>
                {q.trim() ? "Nothing saved on this phone matches “" + q.trim() + "”." : "No foods are saved on this phone yet."}
              </Txt>
            ) : (
              browsing ? (
                <Empty
                  title="Search for a food"
                  text="Search by food name or browse the food groups. Foods you log show up here next time."
                />
              ) : (
                <>
                <Empty
                  title="No matches"
                  text={(q.trim() ? "Nothing in the list for “" + q.trim() + "”. " : "") + "Try another name or spelling, or log it another way."}
                />
                <Section>
                  {!!q.trim() && (
                    <Row
                      title={"Create “" + q.trim() + "”"}
                      onPress={() => { setMade((m) => ({ ...m, name: q.trim() })); go("create"); }}
                    />
                  )}
                  <Row title="Scan its barcode" onPress={() => openScanner("barcode")} />
                  <Row title="Quick add calories" onPress={() => go("quick")} />
                </Section>
                </>
              )
            ) : (
              <>
              {!!sections.local.length && (
              <Section
                header={browsing ? "History" : undefined}
                footer={
                  visible.length > shown.length
                    ? `Showing ${shown.length} of ${visible.length}. Type more to narrow the list.`
                    : undefined
                }
              >
                {sections.local.map((v) => foodRow(v))}
              </Section>
              )}
              {!!sections.packaged.length && <Section header="More foods from the bundled catalog" footer="Check the product and serving before logging. Open Food Facts records are from its contributors (ODbL).">
                {sections.packaged.map((v) => foodRow(v, true))}
              </Section>}
              </>
            )}
          </>
        )}
      </Screen>
    );
  }

  /* ---------- The scanner: full screen, food or barcode ---------- */
  if (stage === "scan") {
    const native = Platform.OS !== "web";
    const still = !!img || sample;
    const live = native && !!permit?.granted && !cameraIssue && !still;
    const frameW = Math.max(120, Math.min(screenW - 56, 380));
    // Leave room for the status pill above and the controls below on short phones.
    const frameH = Math.max(
      120,
      Math.min(mode === "barcode" ? Math.round(frameW * 0.56) : Math.round(frameW * 1.02), screenH - 400),
    );
    const matches = (scan?.matches || [])
      .map((v: any) => ({ v, food: (v.food as Food | undefined) || get(v.id) }))
      .filter((x: any) => x.food) as { v: any; food: Food }[];
    const pickMatch = matches[Math.min(chosen, Math.max(0, matches.length - 1))];
    const codes: ReadCode[] = scan?.codes || [];
    const status = phase === "analyzing"
      ? (mode === "barcode" ? ["Reading the bars…", "Checking the code…", "Reading the picture…"] : ["Checking the photo…", "Looking for food or a label…", "Finding suggestions…"])[step]
      : phase === "result"
        // Without an answer the photo was not checked, which isn't the same as finding nothing.
        ? !scan ? "Couldn’t check this photo"
          : mode === "barcode" ? (codes.length ? "Choose the package code" : "No barcode found. Try closer, or type it")
          : scan?.water_candidate ? "Is this drinking water?"
          : matches.length ? "Which food is this?"
          : scan?.search_term ? "Possible match: " + scan.search_term
          : scan?.route === "nonfood" ? "This doesn’t look like food" : "No confident food match"
        : mode === "barcode" ? "Fit the full barcode in the frame" : "Frame one food or drink";
    return (
      <View style={{ flex: 1, backgroundColor: SCAN_BG }}>
        {still ? (
          <Image
            source={sample ? require("../assets/dal-sample.jpg") : { uri: img?.uri }}
            style={[StyleSheet.absoluteFill, { width: "100%", height: "100%" }]}
            resizeMode="cover"
            accessibilityLabel="Photo being scanned"
          />
        ) : live ? (
          <CameraView
            key={mode}
            ref={cam}
            onCameraReady={() => setCameraReady(true)}
            onMountError={(event) => {
              setCameraReady(false);
              setCameraIssue(event.message || "Couldn’t open the camera.");
            }}
            style={StyleSheet.absoluteFill}
            facing="back"
            enableTorch={torch}
            barcodeScannerSettings={
              mode === "barcode" ? { barcodeTypes: ["ean13", "ean8", "upc_a", "upc_e", "itf14", "code128"] } : undefined
            }
            onBarcodeScanned={
              mode === "barcode"
                ? (r) => {
                    if (!isRetail(retailDigits(r.data)) || reading.current || working.current) return;
                    // Stays set until the scanner opens again.
                    reading.current = true;
                    void lookup(r.data, r.type);
                  }
                : undefined
            }
          />
        ) : null}
        <View style={[StyleSheet.absoluteFill, { backgroundColor: "rgba(14,13,12,0.42)" }]} />
        <View
          style={{
            flexDirection: "row",
            justifyContent: "space-between",
            paddingHorizontal: space.lg,
            paddingTop: space.sm,
          }}
        >
          <GlassButton
            icon="back"
            label="Close scanner"
            disabled={busy}
            onPress={() => {
              setTorch(false);
              retake();
              go("search");
            }}
          />
          {live && (
            <GlassButton
              icon="torch"
              label={torch ? "Turn off the light" : "Turn on the light"}
              active={torch}
              onPress={() => setTorch(!torch)}
            />
          )}
        </View>
        <View style={{ flex: 1, alignItems: "center", justifyContent: "center", gap: space.lg }}>
          <StatusPill text={status} busy={phase === "analyzing"} />
          <View style={{ width: frameW, height: frameH, alignItems: "center", justifyContent: "center" }}>
            {mode === "food" && <Grid width={frameW} height={frameH} />}
            {!still && !live && (
              <Txt center style={{ color: "#D9D4D1", paddingHorizontal: space.xl }}>
                {native
                  ? cameraIssue || "Allow camera access to scan, or choose a photo from your library."
                  : "The camera preview isn’t available here. Choose a photo from your library" +
                    (mode === "barcode" ? " or type the barcode digits." : ".")}
              </Txt>
            )}
            <View style={StyleSheet.absoluteFill}>
              <ScanFrame width={frameW} height={frameH} active={phase !== "result" && (live || still)} />
            </View>
          </View>
        </View>
        <View
          style={{
            paddingHorizontal: space.lg,
            paddingBottom: space.lg + insets.bottom,
            gap: space.md,
            width: "100%",
            maxWidth: 640,
            alignSelf: "center",
          }}
        >
          {errorBanner}
          {native && phase === "live" && !!permit && !permit.granted && (
            <Button label={permit.canAskAgain ? "Allow camera" : "Open camera settings"} onPress={() =>
              run(async () => { if (permit.canAskAgain) await askPermit(); else await Linking.openSettings(); })} />
          )}
          {cameraIssue && <Button label="Retry camera" onPress={retake} />}
          {phase === "result" && codes.map((item) => (
            <Button key={item.data} label={"Look up " + item.data} disabled={busy} onPress={() => void lookup(item.data, item.type)} />
          ))}
          {phase === "result" && mode === "food" && scan?.water_candidate && (
            <Button label="Yes, this is drinking water" disabled={busy}
              onPress={() => startWater("Drinking water", "scan")} />
          )}
          {phase === "result" && matches.length > 0 && (
            <ScrollView
              horizontal
              showsHorizontalScrollIndicator={false}
              contentContainerStyle={{ gap: space.sm }}
              accessibilityLabel="Possible dishes"
            >
              {matches.map((x, i) => (
                <MatchChip
                  key={x.v.id}
                  name={x.food.name}
                  detail={
                    (hide || x.food.serving_kcal == null ? "" : fmt(x.food.serving_kcal) + " kcal · ") +
                    (x.v.evidence || (hide ? "suggested" : Math.round(x.v.score * 100) + "% match"))
                  }
                  label={x.food.name + ", " + (x.v.evidence || (hide ? "suggested match" : Math.round(x.v.score * 100) + "% match"))}
                  selected={x === pickMatch}
                  onPress={() => setChosen(i)}
                />
              ))}
            </ScrollView>
          )}
          {phase === "live" && (
            <ModeSwitch
              options={[
                { value: "food", label: "Food" },
                { value: "barcode", label: "Barcode" },
              ]}
              value={mode}
              onChange={(v) => {
                if (busy || v === mode) return;
                retake();
                setCameraReady(false);
                setMode(v);
              }}
            />
          )}
          <View style={{ flexDirection: "row", alignItems: "center", gap: space.md }}>
            <GlassButton
              icon="photo"
              label="Choose from library"
              disabled={busy || phase === "analyzing"}
              onPress={() => run(fromLibrary)}
            />
            {phase === "analyzing" ? (
              <ConfirmPill label="Scanning…" busy />
            ) : phase === "result" ? (
              mode === "barcode" ? (
                <ConfirmPill label="Type the barcode" icon="barcode" onPress={() => go("digits")} />
              ) : pickMatch ? (
                <ConfirmPill label={"Log " + pickMatch.food.name} onPress={() => choose(pickMatch.food, "scan")} />
              ) : scan?.group ? (
                <ConfirmPill label={"Browse " + scan.group} icon="chevron" onPress={() => browse(scan.group)} />
              ) : (
                <ConfirmPill label={scan?.search_term ? "Search for " + scan.search_term : "Search by name"} icon="search"
                  onPress={() => { browse(); query(scan?.search_term || ""); }} />
              )
            ) : mode === "barcode" ? (
              <ConfirmPill label="Type the barcode" icon="barcode" onPress={() => go("digits")} />
            ) : (
              <View style={{ flex: 1, alignItems: "center" }}>
                <Shutter onPress={() => run(capture)} disabled={!live || !cameraReady || busy} />
              </View>
            )}
            {phase === "result" ? (
              <GlassButton icon="camera" label="Retake" onPress={retake} />
            ) : !sb && mode === "food" ? (
              <GlassButton
                icon="sparkle"
                label="Try sample photo"
                disabled={busy || phase === "analyzing"}
                onPress={() => run(() => loadSample())}
              />
            ) : mode === "food" ? (
              <View style={{ width: 48 }} />
            ) : null}
          </View>
          {phase === "result" && pickMatch && (
            <Button small label="Search for another food" onPress={() => browse()} />
          )}
        </View>
      </View>
    );
  }

  if (stage === "water") {
    const ml = /^\d{1,5}$/.test(waterMl.trim()) ? Number(waterMl) : 0;
    const valid = ml >= 1 && ml <= 10000;
    return (
      <Screen title="Drinking water" back={{ label: "Back", onPress: () => go(waterBack) }}
        footer={<Button kind="filled" label={valid ? `Add ${ml} ml to diary` : "Add water to diary"} busy={busy} disabled={!valid}
          onPress={() => run(async () => {
            await api("/water/add", "POST", { id: waterKey.current, date, ml });
            onDone("Added " + ml + " ml of drinking water");
          })} />}>
        {waterName !== "Drinking water" && <Txt v="headline">{waterName}</Txt>}
        <Txt>Confirm this was plain drinking water. Enter how much you drank on {longDate(date)}.</Txt>
        <View style={{ flexDirection: "row", flexWrap: "wrap", gap: space.sm }}>
          {WATER_AMOUNTS.map((v) => (
            <Button key={v} small kind={waterMl === String(v) ? "filled" : "gray"} label={v + " ml"}
              a11y={`Use ${v} ml`} onPress={() => setWaterMl(String(v))} />
          ))}
        </View>
        <Section footer={waterMl.trim() && !valid ? "Enter whole millilitres, from 1 to 10,000." : "Pick a common amount or type your own."}>
          <Field label="Amount you drank" numeric unit="ml" value={waterMl} set={setWaterMl} />
        </Section>
        <Button label="Choose a different drink" onPress={() => browse()} />
        {errorBanner}
      </Screen>
    );
  }

  /* ---------- Serving size × number of servings, then add ---------- */
  if (stage === "portion" && f) {
    const back =
      from === "outside"
        ? { label: "Diary", onPress: () => onDone("") }
        : from === "scan"
          ? { label: "Scanner", onPress: () => go("scan") }
          : from === "digits" || from === "label"
            ? { label: "Barcode", onPress: () => go("digits") }
            : toSearch;
    const n = preview?.nutrients;
    const energy = n ? 4 * (n.protein || 0) + 4 * (n.carbs || 0) + 9 * (n.fat || 0) : 0;
    const share = (k: string, per: number) =>
      energy > 0 && n?.[k] != null ? " (" + Math.round(((n[k] * per) / energy) * 100) + "%)" : "";
    return (
      <Screen
        title={edit ? "Edit entry" : "Add food"}
        back={back}
        footer={
          <Button
            kind="filled"
            label={edit ? "Save changes" : "Add to " + mealName(meal)}
            busy={busy}
            disabled={!preview || badAmount}
            onPress={() => run(save)}
          />
        }
      >
        <View style={{ gap: 2 }}>
          <Txt v="title" header>
            {f.name}
          </Txt>
          <Txt v="footnote" tone="ink2">
            {cap(f.review)} · {f.source}
          </Txt>
          {!edit && source === "barcode" && !!code && (
            <Txt v="footnote" tone="ink2">
              {f.id.startsWith("label-") ? "Your saved label for barcode " : "Found for barcode "}{code}
            </Txt>
          )}
          {f.stale && (
            <Txt v="footnote" tone="ink2">
              Saved copy from an earlier lookup. Compare it with the package.
            </Txt>
          )}
        </View>
        {sizeList.length > 1 && (
          <ChoiceList
            label="Serving size"
            header="Serving size"
            options={sizeList.map((s) => ({ value: s.key, label: s.label }))}
            value={sz?.key || ""}
            onChange={(v) => {
              const next = sizeList.find((s) => s.key === v);
              if (!next) return;
              // Keep the same amount when the size changes.
              if (grams) setServings(String(+(grams / next.g).toFixed(next.g === 1 ? 1 : 2)));
              setSize(v);
            }}
          />
        )}
        <Section
          header={size === "grams" ? "Amount" : "Number of servings"}
          footer={
            grams && size !== "grams" ? `${amount(count)} × ${sz?.label} = ${grams} g` : undefined
          }
        >
          <Field
            label={size === "grams" ? "Weight" : "Servings"}
            numeric
            unit={size === "grams" ? "g" : undefined}
            value={servings}
            set={setServings}
          />
          {size !== "grams" && (
            <View style={{ flexDirection: "row", gap: space.sm, paddingHorizontal: space.lg, paddingBottom: space.md }}>
              {["0.5", "1", "1.5", "2"].map((v) => (
                <Button
                  key={v}
                  small
                  kind={Number(servings) === Number(v) ? "filled" : "gray"}
                  label={amount(Number(v))}
                  a11y={amount(Number(v)) + " servings"}
                  onPress={() => setServings(v)}
                />
              ))}
            </View>
          )}
        </Section>
        <View style={{ gap: space.sm }}>
          <Txt v="headline" header style={{ paddingHorizontal: space.lg }}>
            Meal
          </Txt>
          <Segmented label="Meal" options={mealOptions} value={meal} onChange={setMeal} />
          {!!onDay && !edit && (
            <Txt v="footnote" tone="ink2" center>
              Logging to {longDate(date)}
            </Txt>
          )}
        </View>
        {f.oil && (
          <View style={{ gap: space.sm }}>
            <Txt v="headline" header style={{ paddingHorizontal: space.lg }}>
              Oil or ghee
            </Txt>
            <Segmented
              label="Oil or ghee"
              options={[
                { value: "less", label: "Less" },
                { value: "normal", label: "Normal" },
                { value: "more", label: "More" },
              ]}
              value={oil}
              onChange={setOil}
            />
          </View>
        )}
        {f.id === "chai" && (
          <View style={{ gap: space.sm }}>
            <Segmented
              label="Milk"
              value={milk ? "milk" : "black"}
              options={[
                { value: "milk", label: "With milk" },
                { value: "black", label: "Black" },
              ]}
              onChange={(v) => setMilk(v === "milk")}
            />
            <Segmented
              label="Sugar"
              value={sugar ? "sugar" : "none"}
              options={[
                { value: "sugar", label: "With sugar" },
                { value: "none", label: "Unsweetened" },
              ]}
              onChange={(v) => setSugar(v === "sugar")}
            />
          </View>
        )}
        <Section header="Nutrition">
          <View style={{ padding: space.lg, gap: space.sm }} accessibilityLiveRegion="polite">
            {preview ? (
              <>
                <Txt v="subhead" tone="ink2">
                  {preview.basis} · {grams} g
                </Txt>
                {!hide && (
                  <>
                    <Txt v="title">{fmt(n.kcal)} kcal</Txt>
                    <Txt v="subhead" tone="ink2">
                      Carbs {num(n.carbs)} g{share("carbs", 4)} · Fat {num(n.fat)} g{share("fat", 9)} ·
                      Protein {num(n.protein)} g{share("protein", 4)}
                    </Txt>
                  </>
                )}
              </>
            ) : previewErr ? (
              <>
                <Txt>{previewErr}</Txt>
                {!badAmount && (
                  <Button kind="plain" label="Retry" onPress={() => retry(nonce + 1)} />
                )}
              </>
            ) : (
              <Working text="Calculating…" />
            )}
          </View>
          {!!f.basis_note && (
            <View style={{ padding: space.lg }}>
              <Txt v="footnote" tone="ink2">
                {f.basis_note}
              </Txt>
            </View>
          )}
          {f.kind === "food" && !!f.usda_name && (
            <View style={{ padding: space.lg, gap: space.xs }}>
              <Txt v="subhead">{f.usda_name}</Txt>
              <Txt v="footnote" tone="ink2">
                FDC {f.fdc_id} · 1 {f.unit} = {num(f.default_g)} g. {f.portion_basis}
              </Txt>
              {!!f.notes && (
                <Txt v="footnote" tone="ink2">
                  {f.notes}
                </Txt>
              )}
            </View>
          )}
          {Object.keys(f.ingredients || {}).length > 0 && (
            <Row
              action
              title={ingredients ? "Hide ingredients" : "See ingredients"}
              onPress={() => details(!ingredients)}
            />
          )}
          {ingredients && (
            <View style={{ padding: space.lg, gap: space.sm }}>
              <Txt v="subhead">
                {Object.entries(f.ingredients || {})
                  .map(([k, v]) => k.replace(/_/g, " ").replace(/ proxy$/, "") + " " + v + " g")
                  .join(", ")}
              </Txt>
              {!!f.notes && (
                <Txt v="footnote" tone="ink2">
                  {f.notes}
                </Txt>
              )}
              {!!f.method && (
                <Txt v="footnote" tone="ink2">
                  {f.method}
                </Txt>
              )}
            </View>
          )}
        </Section>
        {!hide && <PortionMicros request={badAmount ? "" : data} grams={String(grams)} />}
        <Section>
          <Row
            title={f.favorite ? "Remove from favorites" : "Add to favorites"}
            leading={<Icon name="star" filled={!!f.favorite} color={f.favorite ? c.accentInk : c.ink2} />}
            chevron={false}
            onPress={() =>
              run(async () => {
                await api("/favorites/" + encodeURIComponent(f.id) + "?on=" + !f.favorite, "PUT");
                setF({ ...f, favorite: !f.favorite });
              })
            }
          />
          {!edit && <Row title="Choose another food" onPress={() => browse()} />}
          {edit && (
            <Row
              action
              title="Remove from diary"
              leading={<Icon name="trash" color={c.accentInk} />}
              onPress={remove}
            />
          )}
        </Section>
        {errorBanner}
      </Screen>
    );
  }

  /* ---------- Quick add: calories without a food ---------- */
  if (stage === "quick")
    return (
      <Screen
        title="Quick add"
        back={edit ? { label: "Diary", onPress: () => onDone("") } : toSearch}
        footer={
          <Button
            kind="filled"
            label={quickEdit ? "Save changes" : "Add to " + mealName(meal)}
            busy={busy}
            onPress={() => run(saveQuick)}
          />
        }
      >
        <Segmented label="Meal" options={mealOptions} value={meal} onChange={setMeal} />
        {errorBanner}
        <Section footer="Blank values count as zero. Leave calories blank to work them out from protein, carbs and fat.">
          {(
            [
              ["kcal", "Calories", "kcal"],
              ["protein", "Protein", "g"],
              ["carbs", "Carbs", "g"],
              ["fat", "Fat", "g"],
            ] as const
          ).map(([k, l, u]) => (
            <Field
              key={k}
              label={l}
              unit={u}
              numeric
              value={quickVals[k] || ""}
              set={(v) => setQuick((s) => ({ ...s, [k]: v }))}
            />
          ))}
        </Section>
        <Section>
          <Field
            label="Description (optional)"
            stacked
            value={quickVals.name || ""}
            placeholder="Office samosa"
            set={(v) => setQuick((s) => ({ ...s, name: v }))}
          />
        </Section>
        {quickEdit && (
          <Section>
            <Row
              action
              title="Remove from diary"
              leading={<Icon name="trash" color={c.accentInk} />}
              onPress={remove}
            />
          </Section>
        )}
      </Screen>
    );

  /* ---------- Create a food (My foods) ---------- */
  if (stage === "create")
    return (
      <Screen
        title="Create a food"
        back={{
          label: "Add food",
          onPress: () => {
            setTab("My foods");
            go("search");
          },
        }}
        footer={<Button kind="filled" label="Save food" busy={busy} onPress={() => run(saveMade)} />}
      >
        <Txt tone="ink2">
          Saved to My foods in your diary only. Copy the values for one serving from the label or
          your recipe, and leave blank anything you don’t know.
        </Txt>
        {errorBanner}
        <Section>
          <Field label="Food name" stacked value={made.name || ""} placeholder="Amma’s besan ladoo" set={(v) => setMade((s) => ({ ...s, name: v }))} />
          <Field label="Brand (optional)" stacked value={made.brand || ""} set={(v) => setMade((s) => ({ ...s, brand: v }))} />
          <Field label="Serving size" stacked value={made.serving_label || ""} placeholder="1 piece" set={(v) => setMade((s) => ({ ...s, serving_label: v }))} />
          <Field label="Grams per serving" numeric unit="g" value={made.serving_g || ""} set={(v) => setMade((s) => ({ ...s, serving_g: v }))} />
        </Section>
        <Section header="In one serving">
          {LABEL_FIELDS.map(([k, l, u]) => (
            <Field
              key={k}
              label={l}
              unit={u}
              numeric
              value={made[k] || ""}
              set={(v) => setMade((s) => ({ ...s, [k]: v }))}
            />
          ))}
        </Section>
      </Screen>
    );

  /* ---------- Barcode: typed digits, the lookup, and what to do when it fails ---------- */
  if (stage === "digits") {
    const ready = isRetail(retailDigits(code));
    return (
      <Screen title="Barcode" back={{ label: "Scanner", onPress: () => go("scan") }}>
        <View style={{ gap: space.lg }}>
        <Section footer="Packaged food data by Open Food Facts · ODbL.">
          <Field label="Barcode digits" numeric value={code} placeholder="Digits under the bars"
            set={(v) => { stopLookup(); setIssue(null); setCode(v); setSymbology(""); }} />
        </Section>
        {looking || issue ? (
          <BarcodeStatus code={code} issue={looking ? null : issue} onCancel={stopLookup}
            onRetry={() => void lookup(code, symbology)} onLabel={openLabel} />
        ) : (
          <Button kind="filled" label="Look up barcode" disabled={!code.trim()} onPress={() => void lookup(code, symbology)} />
        )}
        {!looking && (
          <Section header="Other ways to log it">
            {ready && !issue && <Row title="Enter package label" onPress={openLabel} />}
            <Row title="Scan again" onPress={() => openScanner("barcode")} />
            <Row title="Search by food name" onPress={() => browse()} />
            <Row title="Log drinking water" onPress={() => startWater("Drinking water", "digits")} />
          </Section>
        )}
        {errorBanner}
        </View>
      </Screen>
    );
  }

  /* ---------- A label typed from the package ---------- */
  if (stage === "label")
    return (
      <Screen
        title="Package label"
        back={{ label: "Barcode", onPress: () => go("digits") }}
        footer={
          <Button
            kind="filled"
            label="Save label"
            busy={busy}
            onPress={() =>
              run(async () => {
                const food = await api<Food>("/foods/barcode/" + code, "PUT", {
                  name,
                  serving: +serv,
                  unit: "g",
                  nutrients: Object.fromEntries(
                    Object.entries(label).map(([k, v]) => [k, v.trim() === "" ? null : +v]),
                  ),
                });
                setMine(null);
                choose(food, "barcode");
              })
            }
          />
        }
      >
        <Txt tone="ink2">
          For barcode {code}. Saved only in your diary. Leave blank anything the label doesn’t show.
        </Txt>
        {errorBanner}
        <Section>
          <Field label="Product name" value={name} set={setName} stacked />
          <Field label="Grams per serving" numeric unit="g" value={serv} set={setServ} />
        </Section>
        <Section header="Per serving">
          {LABEL_FIELDS.map(([k, l, u]) => (
            <Field
              key={k}
              label={l === "Calories" ? "Energy" : l}
              unit={u}
              numeric
              value={label[k] || ""}
              set={(v) => setLabel({ ...label, [k]: v })}
            />
          ))}
        </Section>
        <Section>
          <Row title="Search by food name" onPress={() => browse()} />
          <Row title="This is drinking water" onPress={() => startWater("Drinking water", "label")} />
        </Section>
      </Screen>
    );

  return (
    <Screen title="Add food">
      <Empty title="Nothing to show" text="Go back and choose a food.">
        <Button label="Add food" onPress={() => go("search")} />
      </Empty>
    </Screen>
  );
}
