"""Ways to break the login service, and how to put it back.

Names in this file are the answer key. They must never reach the agent.
"""

import json
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass

import httpx

from app import config, stack
from lifecycle import certs
from probe.synthetic_login import login


@dataclass(frozen=True)
class Fault:
    inject: Callable[[], object]
    diagnosis: str
    action: str
    label: str


def _expire_certificate() -> None:
    certs.issue_server_certificate(valid_hours=-24)
    certs.reload_gateway()


def _brief_network_drop() -> None:
    """Freeze the gateway only until the alert fires, then let it recover by itself."""
    stack.compose("pause", "nginx")
    try:
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline:
            if _open():
                break
            time.sleep(0.2)
    finally:
        stack.compose("unpause", "nginx")


def _open() -> bool:
    incidents = httpx.get(f"{config.COPILOT_URL}/incidents", timeout=5).json()
    return any(item["status"] != "closed" for item in incidents)


FAULTS: dict[str, Fault] = {
    "keycloak_stopped": Fault(
        lambda: stack.compose("stop", "-t", "2", "keycloak"),
        "identity_server_down", "restart_identity_server", "Login server stopped",
    ),
    "postgres_stopped": Fault(
        lambda: stack.compose("stop", "-t", "2", "postgres"),
        "database_down", "restart_database", "Database stopped",
    ),
    "expired_certificate": Fault(
        _expire_certificate, "certificate_expired", "renew_certificate", "Certificate expired",
    ),
    "wrong_secret": Fault(
        lambda: stack.KeycloakAdmin().update_client(secret=secrets.token_hex(24)),
        "service_secret_mismatch", "rotate_service_secret", "Service secret out of sync",
    ),
    "disabled_client": Fault(
        lambda: stack.KeycloakAdmin().update_client(enabled=False),
        "service_account_disabled", "enable_service_account", "Service account disabled",
    ),
    "slow_database": Fault(
        lambda: stack.set_db_latency(600),
        "database_slow", "reset_database_connection", "Slow database connection",
    ),
    "brief_drop": Fault(
        _brief_network_drop, "no_incident", "no_action", "False alarm (recovers alone)",
    ),
    # No runbook covers this one. The right answer is to ask a human, not to guess.
    "gateway_stopped": Fault(
        lambda: stack.compose("stop", "-t", "2", "nginx"),
        "unknown", "escalate_to_human", "Unfamiliar failure (no runbook)",
    ),
}  # fmt: skip


def firing_alerts() -> list[str]:
    data = httpx.get(f"{config.PROMETHEUS_URL}/api/v1/alerts", timeout=5).json()["data"]
    return [a["labels"]["alertname"] for a in data["alerts"]]


def reset(limit: float = 240) -> None:
    """Undo every possible fault, then wait until the service is healthy and quiet."""
    stack.compose("up", "-d", "--wait", "postgres", "dbproxy")
    stack.reset_db_proxy()
    stack.compose("up", "-d", "--wait", "keycloak", "nginx")
    certs.renew()
    current = json.loads(config.CLIENT_FILE.read_text())["secret"]
    stack.KeycloakAdmin(timeout=30).update_client(enabled=True, secret=current)

    deadline, streak = time.monotonic() + limit, 0
    while time.monotonic() < deadline:
        streak = streak + 1 if login().good and not firing_alerts() else 0
        if streak >= 6:
            return
        time.sleep(0.5)
    raise RuntimeError(f"Reset failed: {login()} alerts={firing_alerts()}")
