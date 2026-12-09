# Update FitBuds on an iPhone 14

This folder contains the r7 app, the food database and photo model it runs against, all six food CSVs, and the project reports. The Mac runs the local diary API and the model. Xcode builds and signs the phone app.

## Paste into ChatGPT Desktop on the Mac

> Use the FitBuds r7 project in this folder to update the existing FitBuds app on my connected iPhone 14. Read this guide first. Locate my current project, back up my diary and private photos, and keep my existing bundle identifier, Apple signing team, account and backend. Build the shared fitbuds scheme from the included Xcode workspace, install it over my existing app, and launch it. Verify a previous diary entry and preview the test barcode below. Tell me what ran on the actual phone and which Apple prompts need my input.

## Prepare the Mac and phone

1. Unzip the download to a new folder. Open that folder in a Desktop or Codex session with access to local files and Terminal. A portable extraction command is `python3.12 -m zipfile -e FitBuds_r7_iPhone14.zip FitBuds-update`. The extracted project is `FitBuds-update/FitBuds` when using this command.
2. Connect the unlocked iPhone 14 to the Mac. Accept Trust or enable Developer Mode on the phone if Xcode asks. Use a version of Xcode that supports the phone’s installed iOS. The included launcher checks for Xcode 26 or later, Node, npm, CocoaPods and Python 3.12. The project specifies Node 22.13+ in the 22.x line.
3. Identify the installed app’s bundle identifier and signing team from the existing Mac project. Match them in the r7 target, retaining the HealthKit entitlement. Keep the established API URL and account configuration. The template bundle ID is `dev.aicalorietracker.mobile`; a personalized installation may use a different one.
4. For a local diary, locate the active `TRACKER_DB` and `PHOTO_DIR`. Their defaults are `var/tracker.sqlite3` and `var/private`. Back up the live database with SQLite’s backup API or shut down the old service before taking a consistent local copy. Preserve the private photo directory and environment settings. Use the existing paths or their verified copies as absolute paths when running r7. The public catalog at `data/catalog-starter.sqlite3` is bundled separately from personal diary data.

## Build and run

**Mac-hosted diary.** Put the Mac and iPhone on the same trusted Wi-Fi. From the extracted project directory, run:

```sh
bash Open-in-Xcode.command --device
```

The launcher installs dependencies, starts the API, opens the CocoaPods workspace and starts Metro. Keep that terminal open during local testing. If the established backend is hosted, follow the manual startup section of `XCODE-START.md` using its existing HTTPS API URL and the same account. The device launcher selects a Mac-local backend.

**Xcode.** Open `mobile/ios/AICalorieTracker.xcworkspace`. Select the shared `fitbuds` scheme, the physical iPhone 14, and the existing signing team for the `AICalorieTracker` target. Choose **Product → Run**. Use the checked-in iOS workspace. If Xcode shows a provisioning or identity mismatch, resolve that identity before installing so the existing diary can reopen. The operator performs Apple account, device trust and Health permission prompts locally.

## Verify on the iPhone

- Reopen a date with an existing diary entry and check the meal and portion.
- In barcode search, enter **01633636543505**. The USDA granola record should preview **140 kcal for 28 g**. A preview is sufficient for checking the personal diary.
- Open **More → Premium meal scan** and **More → Health connections**. To check Apple Health, grant the desired read permissions and sync a date with known steps or active energy. The provider account and device authorizations belong to the owner.

## Files to keep

| Item | Location |
| --- | --- |
| Updated app, Mac launcher and iOS workspace | Project root and `mobile/ios/` |
| Indexed foods and bundled server photo model | `data/catalog-starter.sqlite3` and `ml/plate-model/` |
| Five expanded-food CSVs, one USDA reference CSV and data notices | `Food-Exports/` |
| Current feature and verification report | `BUILD-REPORT.pdf` |
| Earlier r6 comparison, public technical research and data map | `Reference/` |
| Full setup and data attribution | `START-R7.md` and `DATA-SOURCES.md` |
| File checksums | `PACKAGE-SHA256.txt` |

For an optional integrity check, run `shasum -a 256 -c PACKAGE-SHA256.txt` from the extracted FitBuds directory before customizing it. The ZIP includes the Xcode development project. Device signing, installation and live health synchronization take place on the Mac and iPhone.

[Apple’s guide to running an app on a paired physical device](https://developer.apple.com/documentation/xcode/running-your-app-on-simulated-or-physical-devices)
