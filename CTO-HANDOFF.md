# FitBuds r7 fixed — CTO handoff

Date: 2 December 2026 (Asia/Kolkata)

## Artifact and source of truth

- Companion archive: `FitBuds-r7-fixed-20261202-source.zip`. Its `FitBuds/` directory is the updated source snapshot, including the Xcode workspace, `Podfile.lock`, app source, FastAPI, public catalog, and bundled plate model.
- Persistent working source on this Mac: `/Users/reet/Documents/Codex/2026-11-29/i-am-building-this-i-want/work/FitBuds-r7-update/FitBuds`.
- Native build copy used for the installed iPhone app: `/private/tmp/FitBuds-r7-build`. The changed TypeScript files match the persistent source.
- The earlier project at `/Users/reet/Projects/AI-Calorie-Tracker-v9.2-Updated/ai-calorie-tracker` was preserved. Its `mobile/node_modules` is reused through a local symlink and is **not** part of the archive.

## Current device build

- Device: Reet’s Iphone, iPhone 14 (`iPhone14,7`), iOS 27.0.1.
- Workspace: `mobile/ios/AICalorieTracker.xcworkspace`; scheme: `fitbuds`; target: `AICalorieTracker`.
- Bundle ID: `dev.aicalorietracker.mobile`; signing team: `3UQZ5L2YQD`.
- Debug `xcodebuild` result: **BUILD SUCCEEDED**. The updated app was installed over the existing installation and launched; app data was retained. Build log: `/private/tmp/fitbuds-cup-removal-build.log`.
- The top-right Chai quick-add cup and its unused handler were removed from `mobile/App.tsx` and `mobile/src/TodayDashboard.tsx`. Chai remains available as a food and existing Chai entries remain in the diary. TypeScript (`npx tsc --noEmit`) and ESLint (`npx eslint .`) passed after this edit.
- Final on-device screenshot: `/Users/reet/Documents/Codex/2026-11-29/i-am-building-this-i-want/outputs/fitbuds-r7-fixed-20261202/final-today-no-cup-iphone14.png`.

## Verification

| Check | Evidence |
| --- | --- |
| Packaged r7 Mac validation | Apple Vision recognized generated BANANA and DRINKING WATER signs; 95 Python tests passed; Ruff, TypeScript, and ESLint passed. Log: `mac-validation-unsandboxed.log` in this output directory. |
| Today on physical iPhone | Opened without the gradient/debugger warning; Chai cup absent; gauge displayed 2,961 kcal after the restored entry. |
| Diary preservation | One missing Dec 2 breakfast entry, Chai 150 g / 66 kcal, was restored with the owner's approval from a consistent pre-update backup. The live diary then had 20 entries and SQLite integrity `ok`. Backups remain in this output directory; they are not in the source archive. |
| Other phone flows | Existing diary entry opened for editing; food search, meal ideas, steps, exercise logger, water prompt, More/User guide, and Progress opened without saving new data. Barcode `01633636543505` previewed granola, 28 g, 140 kcal; no save. |
| Live camera | After Xcode screen capture was stopped, the owner confirmed a live food-camera preview and a normal photo, and a live barcode preview that found a product. These two camera checks were confirmed by the owner on the physical phone; they were not screen-observed by the agent. |

## Camera incident

Both FitBuds' camera preview and Cook's system-camera path showed black frames while the iPhone's built-in Camera app worked. Xcode Device Hub had been used to inspect the physical phone. Apple states that camera and microphone access are unavailable while interacting with a physical device in Device Hub: <https://developer.apple.com/documentation/xcode/interacting-with-your-app-in-device-hub>. Quitting Device Hub alone did not clear the issue; the device-side Xcode `dtscreencaptured` process persisted. After stopping that capture process and reopening FitBuds, the owner confirmed live food and barcode camera operation. This sequence supports a screen-capture conflict as the cause in this run. No camera source, Pods, or node_modules were changed.

An open Expo issue describes a similar black-preview symptom on iPhone 14 / iOS 27.0.1, but it does not establish the cause of this run: <https://github.com/expo/expo/issues/49760>.

## Local runtime and rebuild notes

- At handoff, FastAPI was listening on `192.168.11.9:8000` (PID 1450) and Metro on port `8081` (PID 7211). The LAN address may change; derive it again for a future device session.
- The local Debug app gets JavaScript from Metro. Launch Metro with `EXPO_PUBLIC_API_URL` set to the Mac's reachable LAN API URL; otherwise the iPhone falls back to its own `127.0.0.1:8000` and shows “Couldn't open the diary.” The included `Open-in-Xcode.command --device` handles this configuration.
- A stale Metro cache briefly served the old Chai button. A Metro restart with `--clear`, followed by an app restart, loaded the updated bundle. Keep the correct API address when restarting Metro.
- Keep the existing app installed when rebuilding so device-local steps and preferences survive. Do not run `npx expo prebuild`; the native iOS project contains hand-maintained fixes.
- Reuse the existing local `TRACKER_DB`, `PHOTO_DIR`, and environment configuration. The archive intentionally excludes personal diary files, private photos, environment files, installed dependencies, Pods, caches, and build output. It includes the public `data/catalog-starter.sqlite3`, the `ml/plate-model/` bundle and their notices.

## Remaining validation

- Repeat food and barcode camera checks after a later iOS/Xcode update, with Device Hub screen interaction off.
- The owner did not save a new scanned item during this check, so scan-to-diary persistence was not exercised here. The preexisting granola preview and diary editing flows were verified without new writes.
