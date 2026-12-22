"""Fixed safety checks: an action may run only if the facts support it.

The model proposes; these checks decide whether the proposal is allowed. They need no model, so a
confident wrong answer cannot turn into a wrong change.
"""

from collections.abc import Callable

from app import evidence as ev


def _running(facts: dict, service: str) -> bool:
    return facts["containers"][service] == "running"


def _last_logins_good(facts: dict) -> bool:
    last = facts["recent_logins"][-3:]
    return len(last) == 3 and all(line.startswith("succeeded in") for line in last)


def _rejected_as_unauthorised(facts: dict) -> bool:
    return any("HTTP 401" in line for line in facts["recent_logins"])


# Each action: the check, and what to tell the model when it does not hold.
CHECKS: dict[str, tuple[Callable[[dict], bool], str]] = {
    "restart_database": (
        lambda f: not _running(f, ev.DATABASE),
        "the database container is already running",
    ),
    "restart_identity_server": (
        lambda f: not _running(f, ev.IDENTITY),
        "the identity server container is already running",
    ),
    "renew_certificate": (
        lambda f: f["tls_certificate"].startswith("EXPIRED"),
        "the certificate has not expired",
    ),
    "enable_service_account": (
        lambda f: f["service_account"] == "DISABLED",
        "the service account is not disabled",
    ),
    "rotate_service_secret": (
        lambda f: f["service_account"] == "enabled" and _rejected_as_unauthorised(f),
        "a secret mismatch needs HTTP 401 errors while the account is enabled",
    ),
    "reset_database_connection": (
        lambda f: "SLOW" in f["database"],
        "the database connection is not slow",
    ),
    "no_action": (_last_logins_good, "recent logins are still failing or slow"),
}


def objection(action: str, facts: dict) -> str | None:
    """Return why an action is not allowed, or None if it is."""
    if action not in CHECKS:  # handing over to a human is always allowed
        return None
    holds, reason = CHECKS[action]
    return None if holds(facts) else reason
