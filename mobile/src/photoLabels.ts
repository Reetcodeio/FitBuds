// Pure helpers for on-device photo labels. No imports, so Node can test them directly.
// Vision often names a mixed plate after one dish (a dal-and-rice photo came back as
// "biryani"). Such a label may suggest a search, never a confident catalog match.
// Keep this list in step with MIXED_VISUAL in api/photo_scan.py.
export const MIXED_DISH_LABELS = new Set([
  "biryani", "pulao", "curry", "stew", "soup", "salad", "sandwich", "burrito",
]);

export function isMixedDishLabel(label: string): boolean {
  return label.toLowerCase().split(/[^a-z]+/).some((word) => MIXED_DISH_LABELS.has(word));
}
