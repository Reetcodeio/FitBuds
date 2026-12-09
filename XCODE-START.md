# AI Calorie Tracker for Xcode

The iOS app is in **mobile/ios/AICalorieTracker.xcworkspace**. Select the shared **fitbuds** scheme to run the **AICalorieTracker** application target. Expo and React Native provide the screens and native modules. The Swift entry point is `mobile/ios/AICalorieTracker/AppDelegate.swift`. The Python service handles the diary and nutrition calculations.

## First run on a Mac

> **Xcode 27 and later:** apps built with the iOS 27 SDK must use the UIScene life cycle. This project includes it from v8.1 (`SceneDelegate` in `AppDelegate.swift`, plus `UIApplicationSceneManifest` in `Info.plist`). Don't run `npx expo prebuild`: it regenerates `ios/` and removes the fix.
> The Release launcher (`scripts/ios_simulator.py`) signs ad hoc ("Sign to Run Locally") so the keychain works. An unsigned build can't read the keychain (v8.2).

1. Install **Xcode 26 or later**, open it once, and install an iOS Simulator runtime in Xcode Settings. Select that Xcode in Settings → Locations → Command Line Tools. Use Node **22.13+ (22.x)**, npm, CocoaPods (`pod`), and **Python 3.12** (`python3.12`). If you use Homebrew, `brew install node@22 cocoapods python@3.12` installs those command-line tools. For keg-only Node 22, run `export PATH="$(brew --prefix node@22)/bin:$PATH"` in the terminal you will use.
2. Extract the entire ZIP. In Terminal, enter the extracted folder. You can type `cd ` and drag the extracted folder from Finder into Terminal, then press Return.
3. Run `bash Open-in-Xcode.command`. The first run needs internet to install JavaScript, CocoaPods and Python dependencies. CocoaPods integrates its generated Pods project into the supplied workspace. The launcher checks that Xcode can list the workspace, starts the local API, opens Xcode, and starts Metro on port 8081. Leave Terminal open during development.
4. In Xcode’s toolbar, select **fitbuds** and an **iPhone simulator**. Once Metro is ready in Terminal, press **⌘R**. The simulator uses the Mac API at `http://127.0.0.1:8000`. From Today, select **Log food** to search the catalog or **Scan barcode** to enter a package code.

The launcher prints elapsed minutes and seconds as it moves through Python setup, JavaScript packages, CocoaPods, API startup and Xcode. Ctrl+C in its terminal stops the development services. The local diary stays under `var/`.

## Run on your iPhone

1. Connect the unlocked iPhone to the Mac by cable. Tap Trust and enter the phone passcode if prompted. If Xcode requests Developer Mode, open Settings → Privacy & Security → Developer Mode on the iPhone and follow the restart prompt.
2. From the existing project root, run the device launcher described in [the r5 notes](TRACKER-EDITION.md). Keep the Mac and iPhone on the same trusted Wi-Fi.
3. Use the existing workspace, shared **fitbuds** scheme, physical iPhone, bundle ID and signing configuration. Press **⌘R**. If Xcode requests a team, the account owner can select it in **AICalorieTracker → Signing & Capabilities → Team**.
4. Allow local network access on the phone if prompted. The launcher's API address followed by `/health` can help check the Mac connection.

## Check an existing iPhone diary

Launch fitbuds from its green bowl icon. An existing diary should open on the peach Today screen with a single tab bar. For a new diary, the first launch shows a guided tour. Skip the guide or close the app partway through and reopen it to check that the next launch opens Today. The guide is available manually under More.

Open Search food, Barcode and Log steps. In the scanner, try a packaged product, a food photo and a drinking-water label. Confirm the displayed product or food and examine the serving or millilitre field. Use Back or Close to leave a personal diary untouched. Use a separate test account for saving anything. The Maestro smoke flow at `.maestro/smoke.yaml` checks navigation without clearing local state.

## Manual startup

From the extracted root, in Terminal 1:

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m uvicorn api.tracker:app --host 127.0.0.1 --port 8000 --no-access-log
```

From the extracted root, in Terminal 2:

```sh
cd mobile
npm ci
(cd ios && pod install)
open -a Xcode ios/AICalorieTracker.xcworkspace
npx expo start --localhost --port 8081
```

Wait for Metro, then press ⌘R in Xcode. The generated `.xcodeproj` is inside the same `ios` folder. Use the workspace for builds so Xcode can see the integrated native dependencies. After the first Mac install, retain the generated `Podfile.lock` in your own repository.

To use an existing private HTTPS API on a phone, set `EXPO_PUBLIC_API_URL` in `mobile/.env.local` to its address. Use the second terminal’s commands with `npx expo start --lan --port 8081`. Choose your connected iPhone in Xcode and press ⌘R. The launcher’s `--device` option selects the local sample API automatically.

## Build checks

The project uses Expo SDK 55 and targets iOS 15.1 or later. Checks covered the iOS Hermes bundle, TypeScript, lint, native module discovery, Xcode project and workspace references, and launch-screen resources. The sample diary, onboarding and food search were exercised in the browser. A native compile and a run on Simulator or iPhone still need verification in Xcode on a Mac.

References: [Expo SDK 55 tool versions](https://expo.dev/changelog/sdk-55) · [CocoaPods workspace setup](https://guides.cocoapods.org/using/using-cocoapods.html)

## Run the diary with a bundled JavaScript build

If your Mac’s Terminal can list an iPhone simulator and Codex reports a CoreSimulator connection refusal, run the command below from Terminal in the existing extracted project. It reuses the diary API on port 8000 and the installed CocoaPods. It boots the named simulator, builds a Release app with its JavaScript bundled, installs the app and launches it. A running Metro development server is unnecessary for this mode. Use the name and version listed by `xcrun simctl list devices available`.

```sh
python3 scripts/ios_simulator.py --name "iPhone 17 Pro" --ios 26.4
```

**Xcode 27:** Simulator.app was replaced by **Device Hub**, so `open -a Simulator` no longer works. The launcher now opens Device Hub (`open -b com.apple.dt.Devices`) before the build and again after launching the app. To open it yourself, run `open -b com.apple.dt.Devices`. The diary API on port 8000 must stay running while you use the app; stop it only when you are done.

If you downloaded the script separately, supply the project folder to `--project`. Running in Terminal keeps access scoped to this local build. You can also open the existing CocoaPods workspace from Finder, select the simulator, change **Product → Scheme → Edit Scheme → Run → Info → Build Configuration** to **Release**, and press **⌘R**. Switch back to Debug when you want Metro live reload. The Release launcher prints elapsed seconds and streams the build output. It keeps the existing simulator and diary data.

If Terminal can list devices but the build fails, keep the first Xcode error with the failing build phase. If Terminal itself loses access to the service, check the selected Xcode and installed runtime before retrying. For a later Debug session that reports `EMFILE`, inspect `watchman --version` and whether `watchman watch-project "$PWD/mobile"` succeeds from the project root in Terminal. Fix a project-folder permission issue if one is reported. The app’s Release path works independently of the Debug watcher.
