#!/bin/bash
# Download the licence-cleared training photos (about 6-9 GB) with attribution.
# Run Setup-and-Test.command first. Safe to run again: finished photos are skipped.
set -uo pipefail
cd "$(dirname "$0")" || exit 1
echo "Project folder: $PWD"
[[ -x .venv/bin/python ]] || { echo "FAIL: run Setup-and-Test.command first."; exit 1; }
FREE_GB=$(df -Pk . | awk 'NR==2 {print int($4/1024/1024)}')
echo "Free disk space: ${FREE_GB} GB"
(( FREE_GB >= 15 )) || { echo "FAIL: need at least 15 GB free."; exit 1; }
KEEP=""; command -v caffeinate >/dev/null && KEEP="caffeinate -i"
step() { echo; echo "== $1"; shift; $KEEP .venv/bin/python -m "$@" || { echo "FAIL at: $*"; exit 1; }; }
step "Choosing photos" ml.build_dataset plan
step "Downloading Open Images photos" ml.sources.openimages_food download --out var/datasets/openimages
step "Writing photo credits" ml.sources.openimages_food attribution --out var/datasets/openimages
step "Downloading Nutrition5k photos" ml.sources.nutrition5k download --out var/datasets/nutrition5k
echo; echo "================ SUMMARY ================"
du -sh var/datasets/* 2>/dev/null
echo "Open Images photos: $(($(wc -l < var/datasets/openimages/labels.csv) - 1))"
echo "Photo credits:      $(($(wc -l < var/datasets/openimages/attribution.csv) - 1))"
echo "Nutrition5k photos: $(ls var/datasets/nutrition5k/images | wc -l | tr -d ' ')"
