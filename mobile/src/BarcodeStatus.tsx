import React, { useEffect, useState } from "react";
import { AccessibilityInfo, ActivityIndicator, View } from "react-native";
import type { LookupIssue } from "./barcode";
import { space, useTheme } from "./theme";
import { Button, Icon, Section, Txt } from "./ui";

// A lookup usually answers within a second or two. After this, say it is slow instead of looking stuck.
const SLOW_MS = 5000;

/* What a barcode lookup is doing, or why it didn't end in a product, with the next step beside it. */
export function BarcodeStatus({ code, issue, onCancel, onRetry, onLabel }: {
  code: string;
  // Not set while the lookup is running.
  issue?: LookupIssue | null;
  onCancel: () => void;
  onRetry: () => void;
  onLabel: () => void;
}) {
  const { c } = useTheme();
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    if (issue) return;
    setSlow(false);
    const t = setTimeout(() => setSlow(true), SLOW_MS);
    return () => clearTimeout(t);
  }, [issue, code]);
  const title = issue ? issue.title : "Looking up " + code;
  const text = issue ? issue.text : slow
    ? "Still looking. The service is slow to answer."
    : "Checking your saved labels, then the product catalogues.";
  useEffect(() => {
    AccessibilityInfo.announceForAccessibility?.(title + ". " + text);
  }, [title, text]);
  const label = <Button key="label" kind={issue?.next === "label" ? "filled" : "gray"} label="Enter package label" onPress={onLabel} />;
  return (
    <Section>
      <View accessibilityLiveRegion="polite" style={{ padding: space.lg, gap: space.lg }}>
        <View accessibilityRole={issue ? "alert" : undefined} style={{ flexDirection: "row", gap: space.md, alignItems: "flex-start" }}>
          <View style={{ width: 24, alignItems: "center", paddingTop: 1 }}>
            {issue
              ? <Icon name={issue.next === "retry" ? "alert" : "info"} size={22} color={c.accentInk} weight={2} />
              : <ActivityIndicator color={c.accentInk} />}
          </View>
          <View style={{ flex: 1, gap: 2 }}>
            <Txt v="headline" header>{title}</Txt>
            <Txt v="subhead" tone="ink2">{text}</Txt>
          </View>
        </View>
        {/* Digits that can't be a barcode can't hold a saved label either: they are corrected above. */}
        {issue?.kind !== "digits" && <View style={{ gap: space.sm }}>
          {issue?.next === "retry" && <Button kind="filled" label="Try again" onPress={onRetry} />}
          {issue ? label : (
            <>
              {slow && label}
              <Button label="Cancel" onPress={onCancel} />
            </>
          )}
        </View>}
      </View>
    </Section>
  );
}
