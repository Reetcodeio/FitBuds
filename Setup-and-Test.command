#!/bin/bash
# One step: create the Python environment, install packages and run every test.
# Double-click in Finder, or run:  bash Setup-and-Test.command   (add --mobile to also check the app code)
set -uo pipefail
cd "$(dirname "$0")" || exit 1
echo "Project folder: $PWD"
PY="${PYTHON:-python3.12}"
if ! command -v "$PY" >/dev/null; then
  echo "FAIL: $PY not found. Install it with: brew install python@3.12"; exit 1
fi
if [[ ! -x .venv/bin/python ]]; then
  echo "Creating .venv with $PY"
  "$PY" -m venv .venv || { echo "FAIL: could not create .venv"; exit 1; }
fi
echo "Installing Python packages (needs internet the first time)"
.venv/bin/python -m pip install --disable-pip-version-check -q -r requirements-dev.txt \
  || { echo "FAIL: pip install. Check the internet connection and try again."; exit 1; }
echo "Running Python tests"
.venv/bin/python -m unittest discover 2>&1 | grep -v -i deprecat | tail -4
TESTS=${PIPESTATUS[0]}
.venv/bin/python -m ruff check api ml scripts tests >/dev/null 2>&1; LINT=$?
MOBILE=skipped
if [[ "${1:-}" == "--mobile" ]]; then
  if command -v npm >/dev/null; then
    (cd mobile && npm ci --no-audit --no-fund >/dev/null && npx tsc --noEmit && npx eslint .) && MOBILE=passed || MOBILE=FAILED
  else
    MOBILE="FAILED (npm not found)"
  fi
fi
echo
echo "================ SUMMARY ================"
[[ $TESTS -eq 0 ]] && echo "Python tests: passed" || echo "Python tests: FAILED (see above)"
[[ $LINT -eq 0 ]] && echo "Code style:   passed" || echo "Code style:   FAILED (run .venv/bin/python -m ruff check api ml scripts tests)"
echo "Mobile app:   $MOBILE"
[[ $TESTS -eq 0 && $LINT -eq 0 && "$MOBILE" != FAILED* ]]
