import React, { useState } from "react";
import { Image, Platform, Pressable, View } from "react-native";
import { api, current, fmt, oauth, Profile, sb, sign, startLocal } from "./client";
import {
  Banner,
  Button,
  ChoiceList,
  Field,
  Katori,
  Screen,
  Section,
  Segmented,
  SwitchRow,
  Thali,
  Txt,
} from "./ui";
import { radius, space, useTheme } from "./theme";

type Back = { label: string; onPress: () => void };
const KATORI = [
  { g: 100, label: "Small" },
  { g: 150, label: "Medium" },
  { g: 200, label: "Large" },
];
const ROTI: Record<string, number> = { small: 30, medium: 40, large: 60 };

// Level US measures, which the API uses until a person sets their own.
const MEASURES = { tbsp_ml: 14.79, tsp_ml: 4.93, cup_ml: 236.59 };
const MEASURE_NAMES = [
  ["tbsp_ml", "Your oil spoon (tablespoon)"],
  ["tsp_ml", "Your teaspoon"],
  ["cup_ml", "Your cup"],
] as const;

export function Calibration({
  initial,
  done,
  back,
}: {
  initial: Profile["portions"];
  done: () => void;
  back?: Back;
}) {
  const { c } = useTheme();
  const [k, setK] = useState(String(initial.katori)),
    [r, setR] = useState(String(initial.roti)),
    [ml, setMl] = useState<Partial<Record<keyof typeof MEASURES, string>>>({}),
    [err, error] = useState(""),
    [busy, setBusy] = useState(false);
  const shown = (key: keyof typeof MEASURES) =>
    ml[key] ?? String(Math.round(initial[key] ?? MEASURES[key]));
  const save = async () => {
    setBusy(true);
    error("");
    try {
      await api("/portions", "PUT", { katori: +k, roti: +r });
      // Only what was typed changes; the rest keeps its exact size.
      if (Object.keys(ml).length)
        await api("/portions/spoons", "PUT", {
          tsp_ml: initial.tsp_ml ?? MEASURES.tsp_ml,
          tbsp_ml: initial.tbsp_ml ?? MEASURES.tbsp_ml,
          cup_ml: initial.cup_ml ?? null,
          ...Object.fromEntries(Object.entries(ml).map(([key, v]) => [key, Number(v)])),
        });
      done();
    } catch (e) {
      error((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const roti = Object.keys(ROTI).find((v) => ROTI[v] === +r) || "";
  return (
    <Screen
      title="Kitchen sizes"
      back={back}
      footer={<Button kind="filled" label="Save kitchen sizes" busy={busy} onPress={save} />}
    >
      <View style={{ gap: space.sm }}>
        <Txt v="title" header>
          Your katori and roti
        </Txt>
        <Txt tone="ink2">
          Every default portion starts from these. Pick the bowl closest to yours, or weigh one
          filled katori once.
        </Txt>
      </View>
      <View
        accessibilityRole="radiogroup"
        accessibilityLabel="Katori size"
        style={{ flexDirection: "row", gap: space.sm }}
      >
        {KATORI.map((v, i) => {
          const on = +k === v.g;
          return (
            <Pressable
              key={v.g}
              accessibilityRole="radio"
              accessibilityState={{ checked: on }}
              aria-checked={on}
              accessibilityLabel={`${v.label} katori, ${v.g} grams`}
              onPress={() => setK(String(v.g))}
              style={({ pressed }) => ({
                flex: 1,
                alignItems: "center",
                justifyContent: "flex-end",
                gap: space.sm,
                paddingVertical: space.lg,
                borderRadius: radius.section,
                backgroundColor: c.surface,
                borderWidth: 2,
                borderColor: on ? c.accentInk : "transparent",
                opacity: pressed ? 0.7 : 1,
              })}
            >
              <Katori size={40 + i * 14} selected={on} />
              <View style={{ alignItems: "center" }}>
                <Txt v="headline">{v.label}</Txt>
                <Txt v="footnote" tone="ink2">
                  {v.g} g
                </Txt>
              </View>
            </Pressable>
          );
        })}
      </View>
      <Section footer="Weigh a katori filled with dal and subtract the empty bowl.">
        <Field label="One filled katori" numeric unit="g" value={k} set={setK} />
      </Section>
      <Section header="Your usual roti">
        <View style={{ padding: space.md }}>
          <Segmented
            label="Roti size"
            options={[
              { value: "small", label: "Small" },
              { value: "medium", label: "Medium" },
              { value: "large", label: "Large" },
            ]}
            value={roti}
            onChange={(v) => setR(String(ROTI[v]))}
          />
        </View>
        <Field label="One roti" numeric unit="g" value={r} set={setR} />
      </Section>
      <Section
        header="For cooking videos"
        footer="The size is often printed on the spoon or cup. Otherwise count how many fill a marked bottle."
      >
        {MEASURE_NAMES.map(([key, label]) => (
          <Field
            key={key}
            label={label}
            numeric
            unit="ml"
            value={shown(key)}
            set={(v) => setMl((s) => ({ ...s, [key]: v }))}
          />
        ))}
      </Section>
      {!!err && <Banner error text={err} />}
    </Screen>
  );
}

const ACTIVITY = [
  { value: "sedentary", label: "Mostly sitting", detail: "Desk work, little walking" },
  { value: "light", label: "Lightly active", detail: "Walking or light exercise 1–3 days a week" },
  { value: "moderate", label: "Moderately active", detail: "Exercise 3–5 days a week" },
  { value: "very active", label: "Very active", detail: "Hard exercise 6–7 days a week" },
  { value: "extremely active", label: "Extremely active", detail: "Physical job plus training" },
];
const DIET = [
  { value: "vegetarian", label: "Vegetarian", detail: "No meat, fish or egg" },
  { value: "eggetarian", label: "Eggetarian", detail: "Vegetarian, plus egg" },
  { value: "Jain", label: "Jain", detail: "No meat, egg, onion, garlic or root vegetables" },
  { value: "non-vegetarian", label: "Non-vegetarian", detail: "Everything" },
];

export function Setup({
  initial,
  done,
  signed = false,
  signInOnly = false,
  back,
}: {
  initial?: Profile;
  done: () => void;
  signed?: boolean;
  signInOnly?: boolean;
  back?: Back;
}) {
  const b0 = initial?.body;
  const [stage, setStage] = useState(signInOnly ? "auth" : initial?.onboarded ? "body" : "welcome"),
    [goal, goalSet] = useState(b0?.goal || "maintain"),
    [sex, sexSet] = useState(b0?.sex || "female"),
    [age, ageSet] = useState(b0 ? String(b0.age) : ""),
    [height, heightSet] = useState(b0 ? String(b0.height) : ""),
    [weight, weightSet] = useState(b0 ? String(b0.weight) : ""),
    [hu, huSet] = useState(b0?.height_unit || "cm"),
    [wu, wuSet] = useState(b0?.weight_unit || "kg"),
    [activity, actSet] = useState(b0?.activity || "light"),
    [diet, dietSet] = useState(initial?.diet || "vegetarian"),
    [hidden, hide] = useState(initial?.hide_numbers || false),
    [target, setTarget] = useState<any>(null),
    [over, override] = useState(b0?.override ? String(b0.override) : ""),
    // Keep the person's earlier macro edits when they come back to change targets.
    [macro, macros] = useState<Record<string, string>>(
      Object.fromEntries(
        ["protein", "fat", "carbs"]
          .filter((k) => b0?.[k + "_override"] != null)
          .map((k) => [k, String(b0[k + "_override"])]),
      ),
    ),
    [adjust, setAdjust] = useState(
      !!(b0?.override || b0?.protein_override || b0?.fat_override || b0?.carbs_override != null),
    ),
    [email, mail] = useState(""),
    [pass, pw] = useState(""),
    [err, error] = useState(""),
    [busy, setBusy] = useState(false);
  const adult = !!age && +age >= 18;
  const body = () => ({
    goal,
    sex,
    age: +age,
    height: +height,
    weight: +weight,
    height_unit: hu,
    weight_unit: wu,
    activity,
    override: over ? +over : null,
    ...Object.fromEntries(
      ["protein", "fat", "carbs"].map((k) => [k + "_override", macro[k] ? +macro[k] : null]),
    ),
  });
  const go = (s: string) => {
    error("");
    setStage(s);
  };
  const run = async (f: () => Promise<void>) => {
    if (busy) return;
    setBusy(true);
    error("");
    try {
      await f();
    } catch (e) {
      error((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const bodySave = () => api("/profile", "PUT", { body: body(), diet, hide_numbers: hidden });
  const calc = async () => {
    if (!age.trim() || !height.trim() || !weight.trim())
      throw Error("Enter your age, height and weight.");
    setTarget(await api("/targets/preview", "POST", body()));
    go("targets");
  };
  const authenticate = async (f: () => Promise<unknown>) => {
    if (!(await f())) return;
    if (signInOnly) {
      done();
      return;
    }
    const p = await api<Profile>("/profile");
    if (p.onboarded) {
      done();
      return;
    }
    if (target) {
      await bodySave();
      go("calibrate");
    } else go("body");
  };
  const demo = async () => {
    await startLocal();
    await api("/profile", "PUT", {
      onboarded: true,
      body: { age: 30, sex: "male", height: 175, weight: 80, activity: "moderate", goal: "maintain" },
    });
    done();
  };
  const errorBanner = !!err && <Banner error text={err} />;
  const backTo = (label: string, s: string): Back => ({ label, onPress: () => go(s) });

  if (stage === "welcome")
    return (
      <Screen
        footer={
          <>
            <Button kind="filled" label="Set up my diary" onPress={() => go("body")} />
            {sb ? (
              <Button label="Sign in" onPress={() => go("auth")} />
            ) : (
              <Button label="Explore sample diary" busy={busy} onPress={() => run(demo)} />
            )}
          </>
        }
      >
        <WelcomeArt />
        <View style={{ gap: space.md }}>
          <Txt v="largeTitle" header>
            Your everyday food diary
          </Txt>
          <Txt tone="ink2">
            Log breakfast, lunch, dinner and snacks and see what’s left of your daily goal. Search
            for a food, quick-add calories, or scan a barcode or a dish. Every number
            comes from a recipe or USDA data you can check.
          </Txt>
          {!sb && (
            <Txt v="footnote" tone="ink2">
              The sample diary uses example adult targets and recipes awaiting dietitian review.
            </Txt>
          )}
        </View>
        {errorBanner}
      </Screen>
    );

  if (stage === "body")
    return (
      <Screen
        title="About you"
        back={back || backTo("Welcome", "welcome")}
        footer={<Button kind="filled" label="Choose diet type" onPress={() => go("diet")} />}
      >
        <Txt tone="ink2">
          Age, sex, height, weight and activity each move a daily target by hundreds of calories.
        </Txt>
        <Section>
          <Field
            label="Age"
            numeric
            unit="years"
            value={age}
            set={(v) => {
              ageSet(v);
              if (+v < 18 && goal === "lose") goalSet("maintain");
            }}
          />
          <Field label="Height" numeric unit={hu} value={height} set={heightSet} />
          <Field label="Weight" numeric unit={wu} value={weight} set={weightSet} />
        </Section>
        <View style={{ gap: space.sm }}>
          <Segmented
            label="Height unit"
            options={[
              { value: "cm", label: "Centimetres" },
              { value: "in", label: "Inches" },
            ]}
            value={hu}
            onChange={huSet}
          />
          <Segmented
            label="Weight unit"
            options={[
              { value: "kg", label: "Kilograms" },
              { value: "lb", label: "Pounds" },
            ]}
            value={wu}
            onChange={wuSet}
          />
        </View>
        <View style={{ gap: space.sm }}>
          <Txt v="headline" header style={{ paddingHorizontal: space.lg }}>
            Sex used by the formula
          </Txt>
          <Segmented
            label="Sex used by the formula"
            options={[
              { value: "female", label: "Female" },
              { value: "male", label: "Male" },
            ]}
            value={sex}
            onChange={sexSet}
          />
        </View>
        <View style={{ gap: space.sm }}>
          <Txt v="headline" header style={{ paddingHorizontal: space.lg }}>
            Goal
          </Txt>
          <Segmented
            label="Goal"
            options={[
              { value: "maintain", label: "Maintain" },
              ...(adult ? [{ value: "lose", label: "Lose" }] : []),
              { value: "gain", label: "Gain" },
            ]}
            value={goal}
            onChange={goalSet}
          />
          {!adult && !!age && (
            <Txt v="footnote" tone="ink2" style={{ paddingHorizontal: space.lg }}>
              Weight-loss goals are for adults.
            </Txt>
          )}
        </View>
        <ChoiceList
          header="Activity"
          label="Activity level"
          options={ACTIVITY}
          value={activity}
          onChange={actSet}
        />
        <Section>
          <SwitchRow
            label="Hide calorie and macro numbers"
            detail="Log meals without seeing figures. You can change this later."
            value={hidden}
            set={hide}
          />
        </Section>
        {errorBanner}
      </Screen>
    );

  if (stage === "diet")
    return (
      <Screen
        title="What you eat"
        back={backTo("About you", "body")}
        footer={
          <Button kind="filled" label="Calculate my targets" busy={busy} onPress={() => run(calc)} />
        }
      >
        <Txt tone="ink2">Ideas and recipes follow this, including Jain rules.</Txt>
        <ChoiceList label="Diet type" options={DIET} value={diet} onChange={dietSet} />
        {errorBanner}
      </Screen>
    );

  if (stage === "targets") {
    const signedIn = signed || !!current();
    return (
      <Screen
        title="Daily target"
        back={backTo("Diet", "diet")}
        footer={
          <Button
            kind="filled"
            label={signedIn ? "Save targets" : "Continue to sign-up"}
            busy={busy}
            onPress={() =>
              run(async () => {
                await calc();
                if (signedIn) {
                  await bodySave();
                  if (initial?.onboarded) done();
                  else go("calibrate");
                } else go("auth");
              })
            }
          />
        }
      >
        {target?.kcal && !hidden ? (
          <View style={{ alignItems: "center", gap: space.xs, paddingVertical: space.md }}>
            <Txt v="hero" style={{ fontVariant: ["tabular-nums"] }}>
              {fmt(target.kcal)}
            </Txt>
            <Txt tone="ink2">kcal a day</Txt>
            <Txt v="headline" style={{ marginTop: space.sm }}>
              Protein {target.protein} g · Carbs {target.carbs} g · Fat {target.fat} g
            </Txt>
          </View>
        ) : (
          <Txt v="title" header>
            {target?.kcal ? "Your target is set" : "Keep a meal diary"}
          </Txt>
        )}
        <Txt tone="ink2">
          Your height, weight, age and activity estimate the energy you use in a day. Your goal
          adjusts that estimate.
        </Txt>
        {target?.warning && <Banner text={target.warning} />}
        {target?.kcal && !hidden && (
          <Section
            footer="Targets under 1,200 kcal for women or 1,500 kcal for men need medical support. The safe minimum is applied."
          >
            <Disclosure title="Adjust targets" expanded={adjust} onPress={() => setAdjust(!adjust)} />
            {adjust && <Field label="Daily energy" numeric unit="kcal" value={over} set={override} />}
            {adjust &&
              ["protein", "fat", "carbs"].map((k) => (
                <Field
                  key={k}
                  label={k === "carbs" ? "Carbohydrate" : k[0].toUpperCase() + k.slice(1)}
                  numeric
                  unit="g"
                  value={macro[k] || ""}
                  set={(v) => macros({ ...macro, [k]: v })}
                />
              ))}
            {adjust && (
              <Button kind="plain" label="Recalculate" onPress={() => run(calc)} />
            )}
          </Section>
        )}
        <Txt v="footnote" tone="ink2">
          A starting point, not medical advice. During pregnancy, with a medical condition, or if
          eating starts to feel out of control, talk to a doctor or dietitian.
        </Txt>
        {errorBanner}
      </Screen>
    );
  }

  if (stage === "auth")
    return (
      <Screen title="Your account" back={signInOnly ? undefined : backTo("Target", "targets")}>
        <Txt tone="ink2">Your diary is saved to your account so you can keep it on any phone.</Txt>
        {sb ? (
          <>
            <Section>
              <Field label="Email" email stacked value={email} set={mail} placeholder="you@example.com" />
              <Field label="Password" secure stacked value={pass} set={pw} />
            </Section>
            <View style={{ gap: space.sm }}>
              <Button
                kind="filled"
                label="Create account"
                busy={busy}
                onPress={() => run(() => authenticate(() => sign(email, pass, true)))}
              />
              <Button
                label="Sign in with email"
                disabled={busy}
                onPress={() => run(() => authenticate(() => sign(email, pass, false)))}
              />
              {Platform.OS !== "web" && (["apple", "google"] as const).map((p) => (
                <Button
                  key={p}
                  label={"Continue with " + (p === "apple" ? "Apple" : "Google")}
                  disabled={busy}
                  onPress={() => run(() => authenticate(() => oauth(p)))}
                />
              ))}
            </View>
          </>
        ) : (
          <>
            <Banner text="This build uses a private local diary on this device. Hosted sign-in needs Supabase settings." />
            <Button
              kind="filled"
              label="Create local diary"
              busy={busy}
              onPress={() => run(() => authenticate(startLocal))}
            />
          </>
        )}
        {errorBanner}
      </Screen>
    );

  if (stage === "calibrate")
    return (
      <Calibration
        initial={initial?.portions || { katori: 150, roti: 40 }}
        done={() => go("tutorial")}
      />
    );

  return (
    <Screen
      footer={
        <Button
          kind="filled"
          label="Open Today"
          busy={busy}
          onPress={() =>
            run(async () => {
              await api("/profile", "PUT", { onboarded: true });
              done();
            })
          }
        />
      }
    >
      <View style={{ alignItems: "center", paddingTop: space.lg }}>
        <Thali
          eaten={0}
          target={1}
          macros={{ protein: 0, carbs: 0, fat: 0 }}
          goals={null}
          hidden
        />
      </View>
      <Txt v="title" header center>
        Your diary, meal by meal
      </Txt>
      <Txt tone="ink2" center>
        In the Diary, tap Add food under a meal. Search, pick the serving size and how many
        servings, then add it. The + button also scans barcodes and dishes, and logs exercise
        and water.
      </Txt>
      {errorBanner}
    </Screen>
  );
}

function WelcomeArt() {
  const { c, dark } = useTheme();
  return (
    <View
      style={{
        borderRadius: radius.sheet,
        overflow: "hidden",
        backgroundColor: c.fill,
        aspectRatio: 1.6,
        maxHeight: 260,
      }}
    >
      <Image
        source={require("../assets/dal-sample.jpg")}
        resizeMode="cover"
        accessibilityLabel="Rice and dal on a steel plate"
        // A bright photo glares on a dark screen; dim it slightly in Dark Mode.
        style={{ width: "100%", height: "100%", opacity: dark ? 0.85 : 1 }}
      />
    </View>
  );
}

// A disclosure row: progressive disclosure for the optional target edits.
function Disclosure({
  title,
  expanded,
  onPress,
}: {
  title: string;
  expanded: boolean;
  onPress: () => void;
}) {
  const { c } = useTheme();
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ expanded }}
      aria-expanded={expanded}
      onPress={onPress}
      style={({ pressed }) => ({
        minHeight: 48,
        paddingHorizontal: space.lg,
        flexDirection: "row",
        alignItems: "center",
        justifyContent: "space-between",
        backgroundColor: pressed ? c.pressed : "transparent",
      })}
    >
      <Txt>{title}</Txt>
      <Txt tone="accent" v="headline">
        {expanded ? "Hide" : "Show"}
      </Txt>
    </Pressable>
  );
}
