"""Build and open a bundled Release app on an iPhone Simulator using the existing diary API."""

import argparse
import json
import os
import platform
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path


def choose_iphone(devices, runtimes, udid=None, name=None, ios=None):
    versions = {
        r["identifier"]: tuple(int(v) for v in r["version"].split(".") if v.isdigit())
        for r in runtimes
        if r.get("isAvailable") and r["identifier"].rsplit(".", 1)[-1].startswith("iOS-")
    }
    candidates = [
        (device.get("state") == "Booted", versions[runtime], device["name"], device["udid"])
        for runtime, items in devices.items()
        if runtime in versions
        for device in items
        if device.get("isAvailable")
        and "iPhone" in (device.get("deviceTypeIdentifier") or device["name"])
        and (not udid or udid.lower() == device["udid"].lower())
        and (not name or name == device["name"])
        and (not ios or ios == ".".join(map(str, versions[runtime])))
    ]
    if not candidates:
        raise RuntimeError(
            "No available iPhone matched. Create or select an iPhone for an installed iOS runtime in Xcode, then retry."
        )
    return max(candidates)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--udid", help="Optional iPhone simulator identifier")
    parser.add_argument("--name", help="Exact iPhone simulator name")
    parser.add_argument("--ios", help="Exact iOS runtime version")
    args = parser.parse_args()
    if platform.system() != "Darwin":
        parser.exit(1, "Run this command in Terminal on the Mac with the project and Xcode.\n")
    root = args.project.resolve()
    workspace = root / "mobile/ios/AICalorieTracker.xcworkspace"
    if not (workspace / "contents.xcworkspacedata").is_file():
        raise RuntimeError("Select the extracted project folder using --project.")
    started = time.monotonic()
    env = {**os.environ, "EXPO_PUBLIC_API_URL": "http://127.0.0.1:8000"}

    def phase(message):
        print(f"[{int(time.monotonic() - started)}s] {message}", flush=True)

    def run(*argv, capture=False, timeout=90):
        result = subprocess.run(
            argv,
            cwd=root,
            env=env,
            text=True,
            check=True,
            stdout=subprocess.PIPE if capture else None,
            timeout=timeout,
        )
        return result.stdout if capture else None

    phase("Checking Xcode and listing Simulator devices.")
    run("xcode-select", "-p")
    run("xcodebuild", "-version")
    runtimes = json.loads(run("xcrun", "simctl", "list", "runtimes", "-j", capture=True))[
        "runtimes"
    ]
    devices = json.loads(
        run("xcrun", "simctl", "list", "devices", "available", "-j", capture=True)
    )["devices"]
    _, version, name, device_id = choose_iphone(
        devices, runtimes, args.udid, args.name, args.ios
    )
    phase(f"Selected {name} on iOS {'.'.join(map(str, version))} ({device_id}).")
    # Reuse the service that owns the user's existing diary.
    with urllib.request.urlopen(
        env["EXPO_PUBLIC_API_URL"] + "/openapi.json", timeout=5
    ) as response:
        if not {"/v1/diary", "/v1/recognize", "/v1/foods/search"}.issubset(
            json.load(response).get("paths", {})
        ):
            raise RuntimeError(
                "Port 8000 is serving a different API. Verify the existing diary service."
            )
    run("xcrun", "simctl", "bootstatus", device_id, "-b", timeout=240)
    developer = env.get("DEVELOPER_DIR") or run("xcode-select", "-p", capture=True).strip()
    # Xcode 27 replaced Simulator.app with Device Hub (bundle ID com.apple.dt.Devices);
    # older Xcode still has Simulator.app. Try both, by bundle ID first so a moved app works.
    # The build and install below do not need the window, so a failure here is not fatal.
    openers = (
        ("open", "-b", "com.apple.dt.Devices"),
        ("open", str(Path(developer).parent / "Applications/DeviceHub.app")),
        ("open", "-b", "com.apple.iphonesimulator"),
        ("open", "-a", "Simulator"),
        ("open", "-a", str(Path(developer) / "Applications/Simulator.app")),
    )

    def show_device():
        for opener in openers:
            try:
                run(*opener)
                return True
            except subprocess.CalledProcessError:
                continue
        return False

    if not show_device():
        phase(
            "The device window could not be opened. Continuing; in Xcode 27 open Device Hub, "
            "in older Xcode open Simulator."
        )
    derived = (
        Path(tempfile.gettempdir()) / ("ai-calorie-tracker-" + str(os.getuid())) / "DerivedData"
    )
    phase(
        "Building the Release simulator app with bundled JavaScript. The initial build may take several minutes."
    )
    run(
        "xcodebuild",
        "-workspace",
        str(workspace),
        "-scheme",
        "AICalorieTracker",
        "-configuration",
        "Release",
        "-destination",
        f"platform=iOS Simulator,id={device_id}",
        "-derivedDataPath",
        str(derived),
        # Sign ad hoc ("Sign to Run Locally"), as Xcode does for the Simulator. An unsigned
        # app has no application-identifier, so the keychain (expo-secure-store) fails with
        # "A required entitlement is not present" (errSecMissingEntitlement, -34018).
        "CODE_SIGN_IDENTITY=-",
        "build",
        timeout=None,
    )
    app = derived / "Build/Products/Release-iphonesimulator/AICalorieTracker.app"
    if not (app / "main.jsbundle").is_file():
        raise RuntimeError(
            "JavaScript bundle missing from the built app. Inspect the Xcode bundle build phase."
        )
    import plistlib

    with (app / "Info.plist").open("rb") as f:
        bundle_id = plistlib.load(f)["CFBundleIdentifier"]
    phase("Installing and launching the simulator app.")
    run("xcrun", "simctl", "install", device_id, str(app))
    run("xcrun", "simctl", "launch", device_id, bundle_id)
    # Bring the device window to the front so the app is visible without searching for it.
    show_device()
    phase("Launch command succeeded. Verify the diary flow on the simulator screen.")


if __name__ == "__main__":
    try:
        main()
    except (
        OSError,
        RuntimeError,
        subprocess.SubprocessError,
        ValueError,
        urllib.error.URLError,
    ) as error:
        raise SystemExit(f"Stopped: {error}") from error
