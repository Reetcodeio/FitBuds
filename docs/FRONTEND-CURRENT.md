# Current FitBuds frontend

The live iPhone frontend is in `mobile/`. Its entry point is `mobile/App.tsx`; the Today screen is `mobile/src/TodayDashboard.tsx`, the theme is `mobile/src/theme.ts`, and reusable controls are in `mobile/src/ui.tsx` and `mobile/src/premium.tsx`.

Today uses a full circular display with three labeled colors for protein, carbs and fiber. Calories logged or remaining stay in the center. Each colored segment identifies a nutrient; segment length is equal and does not imply a percentage. If a food does not provide a nutrient amount, the legend shows an unknown value. The screen keeps the Food and Exercise totals and the existing bottom navigation.

Micronutrients is reached through **Diary → Nutrition → Micronutrients**. It is not a bottom tab.

For an offline handoff, download `handoff/fitbuds-frontend-current.zip` from this repository. The ZIP contains the tracked `mobile/` source from commit `ce34c2d`, including the theme and UI files. Its SHA-256 is `21ff1048c441d0914bc02254e08943abaa56c40a964168d2201519e079b917ca`. It excludes `node_modules`, generated iOS builds, environment files and keys. The repository commit is the source of truth; the ZIP is a convenience copy made from the same commit's `mobile/` tree.

To check the frontend after cloning: run `npm run typecheck`, `npm run lint`, and `node --experimental-strip-types --test src/*.test.ts` from `mobile/`.
