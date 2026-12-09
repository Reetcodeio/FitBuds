import React, { useEffect, useState } from "react";
import { View } from "react-native";
import { api, Food } from "../client";
import { Banner, Button, Row, Screen, Section, Working } from "../ui";

export function Library({
  back,
  select,
}: {
  back: () => void;
  select: (f: Food) => void;
}) {
  const [categories, setCategories] = useState<
    { name: string; count: number }[]
  >([]);
  const [category, setCategory] = useState(""),
    [offset, setOffset] = useState(0),
    [request, retry] = useState(0);
  const [list, setList] = useState<{ total: number; items: Food[] } | null>(
      null,
    ),
    [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    setError("");
    setList(null);
    async function read() {
      if (category) {
        const result = await api(
          "/library/foods?category=" +
            encodeURIComponent(category) +
            "&offset=" +
            offset,
        );
        if (active) setList(result);
      } else {
        const result = await api("/library/categories");
        if (active) setCategories(result);
      }
    }
    read().catch((e) => active && setError(e.message));
    return () => {
      active = false;
    };
  }, [category, offset, request]);
  const goBack = () => {
    if (category) {
      setCategory("");
      setOffset(0);
    } else back();
  };
  return (
    <Screen
      title={category || "Food library"}
      back={{ label: category ? "Library" : "More", onPress: goBack }}
    >
      {error ? (
        <>
          <Banner error text={error} />
          <Button label="Try again" onPress={() => retry((v) => v + 1)} />
        </>
      ) : !category ? (
        categories.length ? (
          <Section header="USDA food groups">
            {categories.map((c) => (
              <Row
                key={c.name}
                title={c.name}
                value={c.count.toLocaleString()}
                onPress={() => {
                  setCategory(c.name);
                  setOffset(0);
                }}
              />
            ))}
          </Section>
        ) : (
          <Working text="Loading food groups…" />
        )
      ) : list ? (
        <>
          <Section
            header={`${offset + 1}–${Math.min(offset + 30, list.total)} of ${list.total}`}
          >
            {list.items.map((f) => (
              <Row
                key={f.id}
                title={f.name}
                subtitle={f.default_g + " g"}
                onPress={() => select(f)}
              />
            ))}
          </Section>
          <View style={{ gap: 8 }}>
            {offset > 0 && (
              <Button
                label="Previous 30 foods"
                onPress={() => setOffset(offset - 30)}
              />
            )}
            {offset + 30 < list.total && (
              <Button
                label="Next 30 foods"
                onPress={() => setOffset(offset + 30)}
              />
            )}
          </View>
        </>
      ) : (
        <Working text="Loading foods…" />
      )}
    </Screen>
  );
}
