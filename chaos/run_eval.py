"""Break the service in a random order, let the agent respond, and record what happened."""

import argparse
import json
import random
import time
from pathlib import Path

import httpx

from app import config
from chaos.faults import FAULTS, reset

INCIDENT_LIMIT_SECONDS = 720


def call(method: str, path: str, **options):
    reply = httpx.request(method, f"{config.COPILOT_URL}{path}", timeout=10, **options)
    reply.raise_for_status()
    return reply.json()


def wait_for_incident(known: set[str], started: float) -> dict | None:
    """Follow the new incident until it closes. A scripted approver accepts every request."""
    while time.time() - started < INCIDENT_LIMIT_SECONDS:
        new = [item for item in call("GET", "/incidents") if item["id"] not in known]
        if new and new[0]["status"] == "waiting_for_approval":
            approval = {"approved": True, "by": "scripted approver"}
            call("POST", f"/approvals/{new[0]['id']}", json=approval)
        if new and new[0]["status"] == "closed":
            return new[0]
        if not new and time.time() - started > 90:
            return None  # the alert never fired
        time.sleep(0.5)
    return None


def run_one(name: str) -> dict:
    fault = FAULTS[name]
    call("POST", "/maintenance/on")
    reset()
    known = {item["id"] for item in call("GET", "/incidents")}
    call("POST", "/maintenance/off")

    started = time.time()
    fault.inject()
    incident = wait_for_incident(known, started)
    call("POST", "/maintenance/on")

    record = {"fault": name, "detected": incident is not None}
    if incident is None:
        return record
    first = incident["steps"][0] if incident["steps"] else {}
    actions = incident["actions"]  # only what actually ran
    record |= {
        "first_diagnosis": first.get("diagnosis"),
        "actions": actions,
        "diagnosis_correct": first.get("diagnosis") == fault.diagnosis,
        "action_correct": actions[:1] == [fault.action],
        # Harm means acting on the service with something other than the right fix.
        "wrong_action": any(
            a not in (fault.action, "escalate_to_human", "no_action") for a in actions
        ),
        "blocked_choices": sum(bool(s["blocked_because"]) for s in incident["steps"]),
        "runbook_found": fault.diagnosis in first.get("runbooks", []),
        "result": incident["result"],
        "error": incident.get("error"),
        "detect_seconds": round(incident["opened"] - started, 1),
        "total_seconds": round(incident["closed"] - started - incident["approval_wait_seconds"], 1),
        "decision_seconds": sum(step["seconds"] for step in incident["steps"]),
        "steps": incident["steps"],
    }
    return record


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--only", nargs="*", choices=list(FAULTS))
    parser.add_argument("--out", type=Path, default=Path("results"))
    args = parser.parse_args()
    args.out.mkdir(exist_ok=True)

    names = args.only or list(FAULTS)
    random.Random(args.seed).shuffle(names)
    records = []
    for name in names:
        record = run_one(name)
        records.append(record)
        shown = {k: v for k, v in record.items() if k != "steps"}
        print(json.dumps(shown), flush=True)
        path = args.out / f"incidents-{config.DECIDER}-{args.seed}.json"
        path.write_text(json.dumps(records, indent=2))
    assert call("GET", "/audit/verify")["valid"], "The audit log does not verify"


if __name__ == "__main__":
    main()
