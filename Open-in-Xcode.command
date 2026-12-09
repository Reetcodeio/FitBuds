#!/bin/bash
# Prepare the workspace and serve a Debug build on the selected destination.
set -euo pipefail
mode="${1:---simulator}"
if [[ $# -gt 1 || ( "$mode" != --simulator && "$mode" != --device ) ]]; then
  echo 'Usage: bash Open-in-Xcode.command [--simulator | --device]' >&2
  exit 2
fi
stage() { printf '[%02dm %02ds] %s\n' "$((SECONDS / 60))" "$((SECONDS % 60))" "$1"; }
project_dir="$(cd "$(dirname "$0")" && pwd)"
cd "$project_dir"

if [[ "$(uname -s)" != Darwin ]]; then
  echo 'Open this launcher in Terminal on a Mac with Xcode 26 or later.' >&2
  exit 1
fi
for command_name in node npm pod python3.12 xcodebuild; do
  if ! command -v "$command_name" >/dev/null; then
    echo "Missing $command_name. See XCODE-START.md for the Mac prerequisites." >&2
    exit 1
  fi
done
xcode_version="$(xcodebuild -version | awk '/^Xcode /{print $2}')"
if [[ -z "$xcode_version" || "${xcode_version%%.*}" -lt 26 ]]; then
  echo 'Select Xcode 26 or newer in Xcode Settings → Locations → Command Line Tools.' >&2
  exit 1
fi

bind_host=127.0.0.1
metro_mode=--localhost
destination='an iPhone simulator'
if [[ "$mode" == --device ]]; then
  interface="$(route -n get default | awk '/interface:/{print $2; exit}')"
  bind_host="$(ipconfig getifaddr "$interface" || true)"
  mac_name="$(scutil --get LocalHostName || true)"
  if [[ -z "$bind_host" || -z "$mac_name" ]]; then
    echo 'Connect the Mac to the same Wi-Fi as your iPhone. Check the Mac local hostname in System Settings → Sharing. XCODE-START.md also covers a private HTTPS API.' >&2
    exit 1
  fi
  export EXPO_PUBLIC_API_URL="http://${mac_name}.local:8000"
  metro_mode=--lan
  destination='your connected iPhone'
  stage "Serving the local fitbuds diary at $EXPO_PUBLIC_API_URL on your development network."
fi
stage 'Preparing the Python API.'
if [[ ! -x .venv/bin/python ]]; then python3.12 -m venv .venv; fi
.venv/bin/python -m pip install --disable-pip-version-check -r requirements.txt

cd mobile
stage 'Checking JavaScript packages.'
if [[ ! -x node_modules/.bin/expo ]] || ! cmp -s package-lock.json node_modules/.tracker-install-lock; then
  npm ci --no-audit --no-fund
  cp package-lock.json node_modules/.tracker-install-lock
fi
stage 'Installing iOS dependencies with CocoaPods.'
(cd ios && pod install)
workspace="$PWD/ios/AICalorieTracker.xcworkspace"
xcodebuild -list -workspace "$workspace"

cd "$project_dir"
if ! .venv/bin/python - "$bind_host" <<'PY'
import socket
import sys
for host, port in ((sys.argv[1],8000),("127.0.0.1",8081)):
    with socket.socket() as s:
        if s.connect_ex((host,port)) == 0:
            print(f"Port {port} is in use. If the API or Metro is already running, use the manual steps in XCODE-START.md.")
            raise SystemExit(1)
PY
then exit 1; fi

stage 'Starting the diary API.'
.venv/bin/python -m uvicorn api.tracker:app --host "$bind_host" --port 8000 --no-access-log &
api_pid=$!
stop_api() { kill "$api_pid" 2>/dev/null || true; }
trap stop_api EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
for ((i=0; i<60; i++)); do
  if curl --noproxy '*' --silent --fail "http://$bind_host:8000/health" >/dev/null; then break; fi
  if ! kill -0 "$api_pid" 2>/dev/null; then wait "$api_pid"; exit 1; fi
  sleep 1
done
curl --noproxy '*' --silent --fail "http://$bind_host:8000/health" >/dev/null
open -a Xcode "$workspace"
stage "Opening Xcode and starting Metro. Select the fitbuds scheme and $destination, then press Command-R once Metro is ready. Keep this terminal open."
cd mobile
./node_modules/.bin/expo start "$metro_mode" --port 8081
