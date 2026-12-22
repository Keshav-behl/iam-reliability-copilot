import time

import pytest
from fastapi.testclient import TestClient

from app import audit, graph
from app.actions import ACTIONS, Action
from app.api import Service, create_app
from app.deciders import Decision

FIRING = {"alerts": [{"status": "firing", "labels": {"alertname": "LoginFailing"}}]}


class FakeDecider:
    def __init__(self, *decisions):
        self.decisions, self.tried = list(decisions), []

    def decide(self, evidence_text, runbooks, tried):
        self.tried.append(list(tried))
        diagnosis, action = self.decisions.pop(0)
        return Decision(reasoning="test", diagnosis=diagnosis, action=action)


class FakeSearch:
    def find(self, text):
        return [{"name": "book", "text": "text"}]


@pytest.fixture
def make():
    def build(*decisions, recoveries=(True,)):
        ran, results = [], list(recoveries)
        actions = {
            name: Action(a.description, a.needs_approval, lambda n=name: ran.append(n))
            for name, a in ACTIONS.items()
        }
        decider = FakeDecider(*decisions)
        agent = graph.build(
            decider, FakeSearch(), lambda: {"a": "b"}, lambda: results.pop(0), actions
        )
        return TestClient(create_app(Service(agent))), ran, decider

    return build


def wait(client, status):
    for _ in range(200):
        items = client.get("/incidents").json()
        if items and items[0]["status"] == status:
            return items[0]
        time.sleep(0.02)
    raise AssertionError(client.get("/incidents").json())


def test_low_risk_action_runs_without_approval(make):
    client, ran, _ = make(("identity_server_down", "restart_identity_server"))
    client.post("/alerts", json=FIRING)
    assert wait(client, "closed")["result"] == "recovered"
    assert ran == ["restart_identity_server"]


def test_high_risk_action_waits_for_approval(make):
    client, ran, _ = make(("database_down", "restart_database"))
    client.post("/alerts", json=FIRING)
    incident = wait(client, "waiting_for_approval")
    assert ran == []
    client.post(f"/approvals/{incident['id']}", json={"approved": True, "by": "keshav"})
    assert wait(client, "closed")["result"] == "recovered"
    assert ran == ["restart_database"]


def test_rejected_action_never_runs(make):
    client, ran, _ = make(("database_down", "restart_database"))
    client.post("/alerts", json=FIRING)
    incident = wait(client, "waiting_for_approval")
    client.post(f"/approvals/{incident['id']}", json={"approved": False, "by": "keshav"})
    assert wait(client, "closed")["result"] == "rejected"
    assert ran == []


def test_failed_fix_is_retried_once_with_memory_of_what_was_tried(make):
    client, _, decider = make(
        ("identity_server_down", "restart_identity_server"),
        ("certificate_expired", "renew_certificate"),
        recoveries=(False, True),
    )
    client.post("/alerts", json=FIRING)
    assert wait(client, "closed")["result"] == "recovered"
    assert decider.tried == [[], ["restart_identity_server"]]


def test_agent_stops_after_two_failed_fixes(make):
    client, ran, _ = make(
        ("identity_server_down", "restart_identity_server"),
        ("certificate_expired", "renew_certificate"),
        recoveries=(False, False),
    )
    client.post("/alerts", json=FIRING)
    assert wait(client, "closed")["result"] == "failed"
    assert len(ran) == 2


def test_only_one_incident_is_open_at_a_time(make):
    client, _, _ = make(("database_down", "restart_database"))
    client.post("/alerts", json=FIRING)
    client.post("/alerts", json=FIRING)
    assert len(client.get("/incidents").json()) == 1


def test_alerts_are_ignored_during_maintenance(make):
    client, _, _ = make()
    client.post("/maintenance/on")
    assert client.post("/alerts", json=FIRING).json() == {"opened": None}


def test_resolved_and_non_paging_alerts_are_ignored(make):
    client, _, _ = make()
    client.post("/alerts", json={"alerts": [{"status": "resolved", "labels": {}}]})
    quiet = {"status": "firing", "labels": {"alertname": "x", "page": "no"}}
    client.post("/alerts", json={"alerts": [quiet]})
    assert client.get("/incidents").json() == []


def test_audit_log_detects_edits(make):
    client, _, _ = make(("identity_server_down", "restart_identity_server"))
    client.post("/alerts", json=FIRING)
    wait(client, "closed")
    assert audit.verify()
    from app import config

    text = config.AUDIT_FILE.read_text()
    config.AUDIT_FILE.write_text(text.replace("restart_identity_server", "no_action", 1))
    assert not audit.verify()
