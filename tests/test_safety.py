"""The limits that keep a wrong model answer from becoming a wrong command."""

import json

import pytest

from app import config, evidence
from app.actions import ACTIONS, DIAGNOSES
from app.checks import CHECKS
from app.deciders import SYSTEM_PROMPT, RulesDecider, parse
from chaos.faults import FAULTS
from tests.test_agent import facts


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


GOOD = "succeeded in 0.1s"


@pytest.mark.parametrize(
    ("change", "action"),
    [
        ({"down": ("database",)}, "restart_database"),
        ({"down": ("identity server",)}, "restart_identity_server"),
        ({"certificate": "EXPIRED 24 hours ago"}, "renew_certificate"),
        ({"logins": "FAILED in 0.1s HTTP 401: invalid_client"}, "rotate_service_secret"),
        ({"logins": GOOD}, "no_action"),
        ({"logins": "succeeded but SLOW in 2.0s"}, "escalate_to_human"),
        ({"down": ("gateway",)}, "escalate_to_human"),
    ],
)
def test_rules_pick_the_supported_action(change, action):
    known = facts(**{"certificate": "valid for 30 more days", **change})
    assert RulesDecider().decide(known, [], []).action == action


def test_every_repair_has_a_safety_check():
    assert set(CHECKS) == set(ACTIONS) - {"escalate_to_human"}


def test_search_uses_short_separate_facts():
    searches = evidence.facts_to_search(facts(down=("database",)))
    assert "database container: NOT RUNNING (exited)" in searches
    assert all(len(text) <= 300 for text in searches)
