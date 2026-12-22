"""The complete list of things the agent is allowed to do. It cannot run anything else."""

from collections.abc import Callable
from dataclasses import dataclass

from app import stack
from lifecycle import certs, service_secrets


@dataclass(frozen=True)
class Action:
    description: str
    needs_approval: bool
    run: Callable[[], object]


def _restart(service: str) -> Callable[[], object]:
    # "up" starts a stopped container; "restart" would also bounce a healthy one.
    return lambda: stack.compose("up", "-d", "--wait", "--no-deps", service)


ACTIONS: dict[str, Action] = {
    "restart_identity_server": Action("Start Keycloak again", False, _restart("keycloak")),
    "restart_database": Action("Start Postgres again", True, _restart("postgres")),
    "renew_certificate": Action("Issue and load a new TLS certificate", False, certs.renew),
    "rotate_service_secret": Action(
        "Set a new service-account secret on both sides", True, service_secrets.rotate
    ),
    "enable_service_account": Action(
        "Turn the service account back on",
        True,
        lambda: stack.KeycloakAdmin().update_client(enabled=True),
    ),
    "reset_database_connection": Action(
        "Reset the slow network path to the database", False, stack.reset_db_proxy
    ),
    "no_action": Action("Do nothing, the service has recovered", False, lambda: None),
    "escalate_to_human": Action("Hand over to the on-call engineer", False, lambda: None),
}

DIAGNOSES = [
    "identity_server_down",
    "database_down",
    "certificate_expired",
    "service_secret_mismatch",
    "service_account_disabled",
    "database_slow",
    "no_incident",
    "unknown",
]
