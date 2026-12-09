import React, { useState } from "react";
import { View } from "react-native";
import { Button, Icon, Screen, Txt } from "./ui";
import { useTheme } from "./theme";

const pages = [
  { icon: "today", title: "Meet your daily diary", body: "Today brings your meals, activity and water into one place. The peach dial shows calories logged. If you set a daily goal, it shows what’s left.", tip: "Tap a day above the dial to open that day’s diary." },
  { icon: "search", title: "Log a meal", body: "Tap the round +, then Log food. Search for a dish, ingredient or brand, pick a serving size, and choose the meal before saving.", tip: "In Diary, tap a saved entry to adjust its portion or remove it." },
  { icon: "scan", title: "Photograph food or a drink", body: "Choose Scan a meal. Allow camera access, frame one item in good light, and tap the shutter. You can also choose a photo. Confirm a suggested food and enter the portion you ate.", tip: "Photograph a drinking-water label to enter the millilitres you drank. If a suggestion is wrong, pick another or search by name." },
  { icon: "barcode", title: "Scan a package", body: "Choose Barcode scan and hold the full strip of bars in the frame. Keep it flat and avoid glare. You can also use a saved barcode picture or type the digits printed underneath.", tip: "Check the product name and serving. If the package is missing from the catalog, you can enter its label." },
  { icon: "flame", title: "Track your activity", body: "On Today, tap Log steps to enter your count. Use Add exercise for an activity and its duration. The Water card lets you add or remove a 250 ml glass.", tip: "Steps are stored on this device for the selected account and date." },
  { icon: "progress", title: "Review your week", body: "Progress shows your last seven days and weight history. In More you can set a goal, browse the food library, find meal ideas, manage saved meals, or export your diary.", tip: "You can hide calorie figures in More and reopen this guide there any time." },
];

export function UserGuide({ finish }: { finish: () => void }) {
  const { c, dark } = useTheme();
  const [index, setIndex] = useState(0);
  const page = pages[index];
  return (
    <Screen key={index} title="User guide" back={index > 0 ? { label: "Previous", onPress: () => setIndex(index - 1) } : undefined}
      trailing={<Button small kind="plain" label="Skip" a11y="Skip guide" onPress={finish} />}
      footer={<Button kind="filled" label={index === pages.length - 1 ? "Finish guide" : "Next"}
        onPress={index === pages.length - 1 ? finish : () => setIndex(index + 1)} />}>
      <Txt v="footnote" tone="ink2" live>Step {index + 1} of {pages.length}</Txt>
      <View style={{ flexDirection: "row", gap: 4 }} accessible={false}>
        {pages.map((p, i) => <View key={p.title} style={{ flex: 1, height: 4, borderRadius: 2, backgroundColor: i <= index ? c.accent : c.separator }} />)}
      </View>
      <View style={{ width: 56, height: 56, borderRadius: 18, backgroundColor: dark ? c.accentSoft : "#FFE1C8", alignItems: "center", justifyContent: "center" }}>
        <Icon name={page.icon} size={28} color={dark ? c.accentInk : "#914421"} />
      </View>
      <Txt header v="largeTitle">{page.title}</Txt>
      <Txt>{page.body}</Txt>
      <Txt v="subhead" tone="ink2">{page.tip}</Txt>
    </Screen>
  );
}
