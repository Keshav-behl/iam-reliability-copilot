"""The agent: collect, search runbooks, decide, ask for approval, act, check, repeat or stop."""

import time
from typing import TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app import audit, checks, config, evidence
from app.actions import ACTIONS
from probe.synthetic_login import login


class Incident(TypedDict, total=False):
    alert: str
    facts: dict
    runbooks: list[dict]
    steps: list[dict]  # every decision made, in order
    notes: list[str]  # what went wrong with earlier decisions, for the next one
    tried: list[str]  # actions that actually ran
    blocked: int  # decisions stopped by the safety checks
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
        facts = collect()
        return {"facts": facts, "runbooks": search.find(evidence.facts_to_search(facts))}

    def decide(state: Incident) -> Incident:
        started = time.monotonic()
        decision = decider.decide(state["facts"], state["runbooks"], state.get("notes", []))
        reason = checks.objection(decision.action, state["facts"])
        audit.record("decision", action=decision.action, diagnosis=decision.diagnosis, stop=reason)
        step = {
            **decision.model_dump(),
            "blocked_because": reason,
            "seconds": round(time.monotonic() - started, 1),
            "runbooks": [book["name"] for book in state["runbooks"]],
            "evidence": evidence.as_text(state["facts"]),
        }
        update: Incident = {"steps": [*state.get("steps", []), step]}
        if reason:
            note = f"{decision.action} was refused: {reason}."
            update["notes"] = [*state.get("notes", []), note]
            update["blocked"] = state.get("blocked", 0) + 1
        return update

    def after_decide(state: Incident) -> str:
        if state["steps"][-1]["blocked_because"] is None:
            return "approve"
        return "decide" if state["blocked"] < config.MAX_BLOCKED else "give_up"

    def give_up(state: Incident) -> Incident:
        audit.record("escalated", reason="too many refused choices")
        return {"result": "escalated", "tried": [*state.get("tried", []), "escalate_to_human"]}

    def approve(state: Incident) -> Incident:
        action = state["steps"][-1]["action"]
        if not actions[action].needs_approval:
            return {"approved": True}
        answer = interrupt({"action": action, "description": actions[action].description})
        audit.record("approval", action=action, approved=answer["approved"], by=answer["by"])
        return {"approved": answer["approved"]}

    def act(state: Incident) -> Incident:
        action = state["steps"][-1]["action"]
        if not state["approved"]:
            return {"result": "rejected"}
        tried = [*state.get("tried", []), action]
        if action == "escalate_to_human":
            audit.record("escalated", reason="chosen by the agent")
            return {"result": "escalated", "tried": tried}
        try:
            actions[action].run()
            error = ""
        except Exception as failure:  # record it and let the agent try something else
            error = evidence.redact(str(failure))[:200]
        recovered = verify()
        audit.record("action", action=action, recovered=recovered, error=error)
        note = f"{action} ran but logins did not recover. {error}".strip()
        return {
            "result": "recovered" if recovered else "failed",
            "tried": tried,
            "notes": [*state.get("notes", []), note],
        }

    def after_act(state: Incident) -> str:
        retry = state["result"] == "failed" and len(state["tried"]) < config.MAX_ATTEMPTS
        return "gather" if retry else END

    graph = StateGraph(Incident)
    for node in (gather, decide, give_up, approve, act):
        graph.add_node(node.__name__, node)
    graph.add_edge(START, "gather")
    graph.add_edge("gather", "decide")
    graph.add_conditional_edges("decide", after_decide, ["decide", "approve", "give_up"])
    graph.add_edge("approve", "act")
    graph.add_edge("give_up", END)
    graph.add_conditional_edges("act", after_act, ["gather", END])
    return graph.compile(checkpointer=InMemorySaver())
