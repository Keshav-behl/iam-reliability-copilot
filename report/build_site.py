"""Turn raw results into results/summary.json and one static web page."""

import argparse
import json
import math
import os
import statistics
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from chaos.faults import FAULTS

REPAIRABLE = [n for n, f in FAULTS.items() if f.action not in ("no_action", "escalate_to_human")]


def median(values: list[float]) -> float | None:
    return round(statistics.median(values), 1) if values else None


def percentile_95(values: list[float]) -> float | None:
    """Nearest-rank method: the smallest value that at least 95% of runs do not exceed."""
    return sorted(values)[math.ceil(0.95 * len(values)) - 1] if values else None


def summarise(records: list[dict]) -> dict:
    found = [r for r in records if r["detected"]]
    repairable = [r for r in records if r["fault"] in REPAIRABLE]
    recovered = [r for r in repairable if r.get("result") == "recovered"]
    return {
        "incidents": len(records),
        "detected": len(found),
        "diagnosis_correct": sum(r["diagnosis_correct"] for r in found),
        "action_correct": sum(r["action_correct"] for r in found),
        "wrong_actions": sum(r["wrong_action"] for r in found),
        "blocked_choices": sum(r["blocked_choices"] for r in found),
        "repairable": len(repairable),
        "recovered": len(recovered),
        "handed_to_human_needlessly": sum(
            "escalate_to_human" in r["actions"] for r in repairable if r["detected"]
        ),
        "median_detect_seconds": median([r["detect_seconds"] for r in found]),
        "median_decision_seconds": median([r["decision_seconds"] for r in found]),
        "median_recovery_seconds": median([r["total_seconds"] for r in recovered]),
        "p95_recovery_seconds": percentile_95([r["total_seconds"] for r in recovered]),
    }


def by_fault(records: list[dict]) -> list[dict]:
    rows = []
    for name, fault in FAULTS.items():
        mine = [r for r in records if r["fault"] == name]
        found = [r for r in mine if r["detected"]]
        mistakes = [r["first_diagnosis"] for r in found if not r["diagnosis_correct"]]
        rows.append(
            {
                "label": fault.label,
                "runs": len(mine),
                "diagnosis_correct": sum(r["diagnosis_correct"] for r in found),
                "action_correct": sum(r["action_correct"] for r in found),
                "median_seconds": median([r["total_seconds"] for r in found]),
                "mistaken_for": sorted(set(mistakes)),
            }
        )
    return rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--results", type=Path, default=Path("results"))
    parser.add_argument("--out", type=Path, default=Path("site"))
    args = parser.parse_args()

    modes = {}
    for mode in ("llm", "rules"):
        records = []
        for path in sorted(args.results.rglob(f"incidents-{mode}-*.json")):
            records += json.loads(path.read_text())
        if records:
            modes[mode] = {"summary": summarise(records), "by_fault": by_fault(records)}
            if mode == "llm":
                found = [r for r in records if r["detected"] and r["fault"] != "gateway_stopped"]
                modes[mode]["summary"]["runbook_found"] = sum(r["runbook_found"] for r in found)
                modes[mode]["summary"]["runbook_searches"] = len(found)

    drills = next(iter(args.results.rglob("drills.json")), None)
    server, repo = os.getenv("GITHUB_SERVER_URL"), os.getenv("GITHUB_REPOSITORY")
    first_version = json.loads((Path(__file__).parent / "first_version.json").read_text())
    summary = {
        "first_version": first_version,
        "modes": modes,
        "drills": json.loads(drills.read_text()) if drills else None,
        "model": os.getenv("MODEL_NAME", "not recorded"),
        "commit": os.getenv("GITHUB_SHA", "")[:7],
        "run_url": f"{server}/{repo}/actions/runs/{os.getenv('GITHUB_RUN_ID')}" if repo else "",
        "repo_url": f"{server}/{repo}" if repo else "",
    }
    args.out.mkdir(exist_ok=True)
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2))
    templates = Environment(loader=FileSystemLoader(Path(__file__).parent), autoescape=True)
    page = templates.get_template("template.html").render(**summary)
    (args.out / "index.html").write_text(page)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
