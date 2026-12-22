"""The limits that keep a wrong model answer from becoming a wrong command."""

import json

from app import config, evidence
from app.actions import ACTIONS, DIAGNOSES
from app.deciders import SYSTEM_PROMPT, RulesDecider, parse
from chaos.faults import FAULTS


def test_action_outside_the_list_is_escalated():
    text = json.dumps({"reasoning": "", "diagnosis": "unknown", "action": "rm -rf /"})
    assert parse(text).action == "escalate_to_human"


def test_broken_json_is_escalated():
    assert parse("I would restart the database").action == "escalate_to_human"


def test_credentials_are_redacted():
    text = 'client_secret=abc123 password: "hunter2" eyJhbGci.eyJzdWIi.c2ln'
    clean = evidence.redact(text)
    assert not any(word in clean for word in ("abc123", "hunter2", "eyJzdWIi"))


def test_answer_key_never_appears_in_anything_the_agent_reads():
    infra = "".join(p.read_text() for p in (config.ROOT / "infra").rglob("*") if p.is_file())
    books = "".join(p.read_text() for p in config.RUNBOOKS.glob("*.md"))
    for name in FAULTS:
        assert name not in SYSTEM_PROMPT + infra + books


def test_every_expected_answer_is_a_legal_choice():
    for fault in FAULTS.values():
        assert fault.diagnosis in DIAGNOSES and fault.action in ACTIONS


def test_risky_actions_need_approval():
    risky = {name for name, action in ACTIONS.items() if action.needs_approval}
    assert risky == {"restart_database", "rotate_service_secret", "enable_service_account"}


def test_rules_do_not_repeat_a_failed_action():
    text = "containers: database (postgres) is exited"
    assert RulesDecider().decide(text, [], []).action == "restart_database"
    assert RulesDecider().decide(text, [], ["restart_database"]).action == "escalate_to_human"
