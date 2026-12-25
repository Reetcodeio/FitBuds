import React, { useEffect, useState } from "react";
import { Pressable, View } from "react-native";
import { api, dayName } from "./client";
import { type MicroItem, type MicroPage, microSources, microText } from "./micros";
import { space, useTheme } from "./theme";
import { Button, Empty, Row, Screen, Section, Txt, Working } from "./ui";

const digits = { fontVariant: ["tabular-nums" as const] };

function Nutrient({ item, limit, open, onPress }: { item: MicroItem; limit: boolean; open: boolean; onPress: () => void }) {
  const { c } = useTheme();
  const text = microText(item);
  const percent = item.percent != null && text !== "Not listed" ? item.percent + "%" : "";
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ expanded: open }}
      accessibilityLabel={[item.name, text, percent && percent + (limit ? " of the daily limit" : " of a day’s need")].filter(Boolean).join(", ")}
      onPress={onPress}
      style={({ pressed }) => ({
        minHeight: 44,
        paddingHorizontal: space.lg,
        paddingVertical: space.md,
        gap: space.sm,
        backgroundColor: pressed ? c.fill : undefined,
      })}
    >
      <View style={{ flexDirection: "row", flexWrap: "wrap", alignItems: "baseline", columnGap: space.sm }}>
        <Txt style={{ flexGrow: 1 }}>{item.name}</Txt>
        <Txt v="footnote" tone="ink2" style={digits}>{text}</Txt>
        {!!percent && <Txt v="subhead" style={{ minWidth: 46, textAlign: "right", fontWeight: "600", ...digits }}>{percent}</Txt>}
      </View>
      {item.percent != null && (
        <View accessible={false} style={{ height: 6, borderRadius: 3, backgroundColor: c.fill, overflow: "hidden" }}>
          <View style={{ width: `${Math.min(100, item.percent)}%`, height: 6, borderRadius: 3, backgroundColor: c.accentInk }} />
        </View>
      )}
      {open && <Txt v="footnote" tone="ink2">{microSources(item)}</Txt>}
    </Pressable>
  );
}

function Groups({ page }: { page: MicroPage }) {
  const [open, setOpen] = useState("");
  return page.groups.map((g) => (
    <Section key={g.title} header={g.title} footer={g.limit ? "For these, 100% is the most to aim for in a day. Many recipes leave out added salt, so sodium is often higher." : undefined}>
      {g.items.map((i) => (
        <Nutrient key={i.id} item={i} limit={g.limit} open={open === i.id} onPress={() => setOpen(open === i.id ? "" : i.id)} />
      ))}
    </Section>
  ));
}

/** Loads a page of vitamins and minerals, and again whenever what it is about changes. */
function useMicros(key: string, load: () => Promise<MicroPage>) {
  const [got, setGot] = useState<{ key: string; page?: MicroPage; error?: string }>({ key: "" });
  const [again, setAgain] = useState(0);
  useEffect(() => {
    if (!key) return;
    let live = true;
    const wait = setTimeout(() => {
      load()
        .then((page) => live && setGot({ key, page }))
        .catch((e) => live && setGot({ key, error: e.message }));
    }, 150);
    return () => {
      live = false;
      clearTimeout(wait);
    };
    // The key says everything the request depends on.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, again]);
  return { ...(got.key === key ? got : { page: undefined, error: undefined }), retry: () => { setGot({ key: "" }); setAgain((n) => n + 1); } };
}

const ABOUT =
  "These are estimates. They come from USDA food tables, less what cooking usually destroys. The same food can differ a lot from one farm, shop or kitchen to the next.";
const needs = (who: MicroPage["for"]) =>
  who == null
    ? "Daily needs are different for children, so no percentages are shown."
    : `Daily needs are India’s ICMR-NIN 2020 amounts for ${who}. Saturated fat and cholesterol limits are from the US FDA. Needs are different in pregnancy and while breastfeeding.` +
      (who === "adults" ? " Add your details under Goals to see your own." : "");

export function Micronutrients({ date, hide, changed, back }: { date: string; hide: boolean; changed: string; back: { label: string; onPress: () => void } }) {
  const { page, error, retry } = useMicros(hide ? "" : date + changed, () => api("/micronutrients?date=" + date));
  return (
    <Screen title="Micronutrients" back={back}>
      <Txt v="headline" center>{dayName(date)}</Txt>
      {hide ? (
        <Empty title="Numbers are hidden" text="Turn them back on in More to see the day’s nutrition." />
      ) : error ? (
        <Empty title="Couldn’t load this" text={error}><Button kind="gray" label="Try again" onPress={retry} /></Empty>
      ) : !page ? (
        <Working text="Adding up the day…" />
      ) : !page.foods ? (
        <Empty title="Nothing logged yet" text="Log a meal to see its vitamins and minerals." />
      ) : (
        <>
          <Txt v="subhead" tone="ink2">
            {page.counted === page.foods
              ? page.foods === 1 ? "Counted from the 1 food you logged." : `Counted from all ${page.foods} foods you logged.`
              : `Counted from ${page.counted} of ${page.foods} foods. Quick adds and packaged foods don’t list these.`}{" "}
            Tap a nutrient to see where it came from.
          </Txt>
          <Groups page={page} />
          <Txt v="footnote" tone="ink2">{ABOUT} {needs(page.for)}</Txt>
        </>
      )}
    </Screen>
  );
}

/** On the Add food screen: what the weight typed there holds. Loads only when opened, and stays
    open while the weight changes. No request means there is no usable weight yet. */
export function PortionMicros({ request, grams }: { request: string; grams: string }) {
  const [open, setOpen] = useState(false);
  const { page, error, retry } = useMicros(open ? request : "", () => api("/micronutrients/preview", "POST", JSON.parse(request)));
  return (
    <>
      <Section>
        <Row action title={open ? "Hide vitamins and minerals" : "See vitamins and minerals"} onPress={() => setOpen(!open)} />
      </Section>
      {open && !!request &&
        (error ? (
          <Empty title="Couldn’t load this" text={error}><Button kind="gray" label="Try again" onPress={retry} /></Empty>
        ) : !page ? (
          <Working text="Calculating…" />
        ) : !page.counted ? (
          <Txt v="subhead" tone="ink2">This food’s source doesn’t list vitamins and minerals.</Txt>
        ) : (
          <>
            <Txt v="subhead" tone="ink2">In {grams} g</Txt>
            <Groups page={page} />
            <Txt v="footnote" tone="ink2">{ABOUT} {needs(page.for)}</Txt>
          </>
        ))}
    </>
  );
}
