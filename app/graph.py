"""The agent: collect, search runbooks, decide, ask for approval, act, check, repeat or stop."""

import time
from typing import TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app import audit, config, evidence
from app.actions import ACTIONS
from probe.synthetic_login import login


class Incident(TypedDict, total=False):
    alert: str
    evidence: str
    runbooks: list[dict]
    steps: list[dict]  # every decision made, in order
    tried: list[str]
    approved: bool
    result: str  # recovered, escalated, rejected or failed


def check_recovery(limit: float = config.VERIFY_TIMEOUT_SECONDS) -> bool:
    """Recovered means three good logins in a row, not just that the action ran."""
    deadline, streak = time.monotonic() + limit, 0
    while time.monotonic() < deadline:
        streak = streak + 1 if login().good else 0
        if streak == 3:
            return True
        time.sleep(0.3)
    return False


def build(decider, search, collect=evidence.collect, verify=check_recovery, actions=ACTIONS):
    def gather(state: Incident) -> Incident:
        text = evidence.as_text(collect())
        return {"evidence": text, "runbooks": search.find(text)}

    def decide(state: Incident) -> Incident:
        tried = state.get("tried", [])
        started = time.monotonic()
        decision = decider.decide(state["evidence"], state["runbooks"], tried)
        step = {
            **decision.model_dump(),
            "seconds": round(time.monotonic() - started, 1),
            "runbooks": [book["name"] for book in state["runbooks"]],
            "evidence": state["evidence"],
        }
        audit.record("decision", diagnosis=decision.diagnosis, action=decision.action)
        return {"steps": [*state.get("steps", []), step]}

    def approve(state: Incident) -> Incident:
        action = state["steps"][-1]["action"]
        if not actions[action].needs_approval:
            return {"approved": True}
        answer = interrupt({"action": action, "description": actions[action].description})
        audit.record("approval", action=action, approved=answer["approved"], by=answer["by"])
        return {"approved": answer["approved"]}

    def act(state: Incident) -> Incident:
        action = state["steps"][-1]["action"]
        tried = [*state.get("tried", []), action]
        if not state["approved"]:
            return {"result": "rejected", "tried": tried}
        if action == "escalate_to_human":
            audit.record("escalated")
            return {"result": "escalated", "tried": tried}
        try:
            actions[action].run()
            error = ""
        except Exception as failure:  # record it and let the agent try something else
            error = evidence.redact(str(failure))[:200]
        recovered = verify()
        audit.record("action", action=action, recovered=recovered, error=error)
        return {"result": "recovered" if recovered else "failed", "tried": tried}

    def after_act(state: Incident) -> str:
        retry = state["result"] == "failed" and len(state["tried"]) < config.MAX_ATTEMPTS
        return "gather" if retry else END

    graph = StateGraph(Incident)
    graph.add_node("gather", gather)
    graph.add_node("decide", decide)
    graph.add_node("approve", approve)
    graph.add_node("act", act)
    graph.add_edge(START, "gather")
    graph.add_edge("gather", "decide")
    graph.add_edge("decide", "approve")
    graph.add_edge("approve", "act")
    graph.add_conditional_edges("act", after_act, ["gather", END])
    return graph.compile(checkpointer=InMemorySaver())
