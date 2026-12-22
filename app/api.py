"""Receives alerts, runs the agent, and lets a person approve risky actions."""

import threading
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from langgraph.types import Command
from pydantic import BaseModel

from app import audit, deciders, graph
from app.runbooks import RunbookSearch


class Approval(BaseModel):
    approved: bool
    by: str


class Service:
    """Keeps one incident open at a time, since every alert here is about the same login."""

    def __init__(self, agent) -> None:
        self.agent = agent
        self.incidents: dict[str, dict] = {}
        self.maintenance = False
        self.lock = threading.Lock()

    def open_incident(self, alert: str) -> str | None:
        with self.lock:
            busy = any(item["status"] != "closed" for item in self.incidents.values())
            if busy or self.maintenance:
                return None
            incident_id = uuid.uuid4().hex[:8]
            self.incidents[incident_id] = {
                "id": incident_id, "alert": alert, "status": "running", "opened": time.time(),
                "approval_wait_seconds": 0.0, "steps": [], "actions": [], "result": None,
            }  # fmt: skip
        audit.record("opened", incident=incident_id, alert=alert)
        self._start(incident_id, {"alert": alert})
        return incident_id

    def answer(self, incident_id: str, approval: Approval) -> None:
        with self.lock:
            incident = self.incidents.get(incident_id)
            if not incident or incident["status"] != "waiting_for_approval":
                raise HTTPException(409, "This incident is not waiting for approval")
            incident["approval_wait_seconds"] += time.time() - incident["asked"]
            incident["status"] = "running"
        self._start(incident_id, Command(resume=approval.model_dump()))

    def _start(self, incident_id: str, value) -> None:
        threading.Thread(target=self._run, args=(incident_id, value), daemon=True).start()

    def _run(self, incident_id: str, value) -> None:
        incident = self.incidents[incident_id]
        try:
            thread = {"configurable": {"thread_id": incident_id}}
            state = self.agent.invoke(value, thread)
            incident["steps"] = state.get("steps", [])
            incident["actions"] = state.get("tried", [])
            if "__interrupt__" in state:
                incident["asked"] = time.time()
                incident["request"] = state["__interrupt__"][0].value
                incident["status"] = "waiting_for_approval"
                text = f"Approval needed for {incident_id}: {incident['request']['description']}"
                deciders.send_to_slack(text)
                return
            incident["result"] = state["result"]
        except Exception as error:  # an agent crash is an incident for a human
            incident["result"] = "agent_error"
            incident["error"] = f"{type(error).__name__}: {error}"[:300]
        incident["closed"] = time.time()
        incident["status"] = "closed"
        deciders.send_to_slack(f"Incident {incident_id}: {incident['result']}")


def create_app(service: Service | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if service is None:
            app.state.service = Service(graph.build(deciders.create(), RunbookSearch()))
        yield

    app = FastAPI(title="IAM Reliability Copilot", lifespan=lifespan)
    app.state.service = service

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.post("/alerts")
    def alerts(body: dict):
        """Webhook called by Alertmanager."""
        opened = None
        for alert in body.get("alerts", []):
            labels = alert.get("labels", {})
            if alert.get("status") == "firing" and labels.get("page") != "no":
                name = labels.get("alertname", "unknown")
                opened = app.state.service.open_incident(name) or opened
        return {"opened": opened}

    @app.get("/incidents")
    def incidents():
        return list(app.state.service.incidents.values())

    @app.post("/approvals/{incident_id}")
    def approve(incident_id: str, approval: Approval):
        app.state.service.answer(incident_id, approval)
        return {"status": "recorded"}

    @app.post("/maintenance/{switch}")
    def maintenance(switch: str):
        """While on, alerts are ignored. Used when the test environment is being reset."""
        app.state.service.maintenance = switch == "on"
        return {"maintenance": app.state.service.maintenance}

    @app.get("/audit/verify")
    def verify_audit():
        return {"valid": audit.verify()}

    return app


app = create_app()
