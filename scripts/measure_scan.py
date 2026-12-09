"""Measure the real endpoint from a client on the intended test network."""

import argparse
import csv
import json
import os
import time
from pathlib import Path

import httpx
import numpy as np

from ml.evaluation import weighed_report

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for arg in ("url", "images", "report", "conditions", "weighed", "output"):
        p.add_argument("--" + arg, required=True)
    a = p.parse_args()
    latencies = []
    with open(a.report) as f:
        report = json.load(f)
    paths = sorted(Path(a.images).glob("*.jpg"))
    if len(paths) < 20:
        raise ValueError("Provide at least 20 consented test JPEGs.")
    with httpx.Client(
        headers={"Authorization": "Bearer " + os.environ["TEST_ACCESS_TOKEN"]}, timeout=20
    ) as client:
        for path in paths:
            blob = path.read_bytes()
            start = time.perf_counter()
            r = client.post(
                a.url.rstrip("/") + "/v1/recognize",
                files={"photo": ("dish.jpg", blob, "image/jpeg")},
            )
            latencies.append(time.perf_counter() - start)
            r.raise_for_status()
            res = r.json()
            if res["fixture"] or res["model_version"] == "unavailable":
                raise ValueError("Measure a real model.")
            if res["model_version"] != report["model_version"]:
                raise ValueError("Wrong model under test.")
    with open(a.weighed) as f:
        weighed = weighed_report(list(csv.DictReader(f)))
    report.update(
        latency_p95_s=float(np.percentile(latencies, 95)),
        latency_n=len(paths),
        test_conditions=a.conditions,
        weighed=weighed,
    )
    Path(a.output).write_text(json.dumps(report, indent=2))
