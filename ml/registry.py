"""Local candidate registry. Evaluation records never change the serving stage automatically."""

import argparse
import fcntl
import hashlib
import json
import os
import re
from pathlib import Path

from api.food import LABELS


def gate(r, live):
    limits = {"top1": 0.75, "top3": 0.90, "group": 0.95, "nonfood": 0.9}
    bad = [k for k, v in limits.items() if not v <= r.get(k, -1) <= 1]
    if not 0 <= r.get("ece", 2) <= 0.05:
        bad.append("ece")
    if (
        not isinstance(r.get("latency_p95_s"), (float, int))
        or not 0 < r["latency_p95_s"] <= 1.5
    ):
        bad.append("latency")
    if set(r.get("per_class", {})) != set(LABELS) or any(
        not 0 <= v <= 1 for v in r.get("per_class", {}).values()
    ):
        bad.append("class coverage")
    if not r.get("holdout") or not r.get("n") or not r.get("test_conditions"):
        bad.append("missing measurement evidence")
    if live:
        if r.get("holdout") != live["holdout"]:
            bad.append("changed holdout")
        if r.get("top1", 0) <= live["top1"]:
            bad.append("no top-1 improvement")
        if any(
            r.get("per_class", {}).get(k, -1) < v - 0.02000001
            for k, v in live["per_class"].items()
        ):
            bad.append("per-dish regression")
    return bad


def transition(state, action, version, report=None):
    if not re.fullmatch(r"[a-zA-Z0-9._-]+", version) or version in (".", ".."):
        raise ValueError("Invalid version")
    candidates = state.setdefault("candidates", {})
    state.setdefault("events", [])
    if action == "evaluate":
        if version in candidates:
            raise ValueError("Version is immutable")
        live = candidates.get(state.get("live"), {}).get("report")
        failures = gate(report, live)
        candidates[version] = {
            "report": report,
            "stage": "failed" if failures else "qualified",
            "failures": failures,
        }
    elif action == "rollback":
        if version != state.get("previous") or version not in candidates:
            raise ValueError("Select the prior live version")
        old = state["live"]
        state.update(live=version, previous=old, trial=None)
        candidates[version]["stage"] = "live"
        candidates[old]["stage"] = "retired"
    else:
        stage = {"shadow": "qualified", "ten": "shadow", "live": "ten"}[action]
        if candidates[version]["stage"] != stage:
            raise ValueError("Invalid stage transition")
        if state.get("trial") not in (None, version):
            raise ValueError("Another candidate is active")
        if action == "live":
            old = state.get("live")
            if old:
                candidates[old]["stage"] = "retired"
            state.update(previous=old, live=version, trial=None)
        else:
            state["trial"] = version
        candidates[version]["stage"] = action
    state["events"].append({"action": action, "version": version})
    return state


def selected(state, uid):
    trial = state.get("trial")
    if (
        trial
        and state["candidates"][trial]["stage"] == "ten"
        and int(hashlib.sha256(uid.encode()).hexdigest()[:8], 16) % 100 < 10
    ):
        return trial
    return state.get("live")


def mutate(path, action, version, report=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(str(path) + ".lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = json.loads(path.read_text()) if path.exists() else {}
        transition(state, action, version, report)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=2))
        os.replace(tmp, path)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("registry")
    p.add_argument("action", choices=["evaluate", "shadow", "ten", "live", "rollback"])
    p.add_argument("version")
    p.add_argument("--report")
    a = p.parse_args()
    if a.action != "evaluate" and os.getenv("ALLOW_MODEL_CHANGES") != "1":
        p.error("Model changes are disabled.")
    mutate(
        a.registry,
        a.action,
        a.version,
        json.loads(Path(a.report).read_text()) if a.report else None,
    )
