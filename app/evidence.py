"""Collect the facts an on-call engineer would look at first."""

import re
import time

import httpx
import psycopg

from app import config, stack
from probe.synthetic_login import certificate_seconds_left, login

SECRET_PATTERNS = [
    (re.compile(r"eyJ[\w-]+\.[\w-]+\.[\w-]+"), "[token removed]"),
    (
        re.compile(r"(?i)((?:password|secret|token)\w*[\"']?\s*[=:]\s*[\"']?)[^\s\"',}]+"),
        r"\1[removed]",
    ),
]
GATEWAY, IDENTITY, DATABASE = "gateway", "identity server", "database"
CONTAINERS = {GATEWAY: "nginx", IDENTITY: "keycloak", DATABASE: "postgres"}
SLOW_QUERY_MS = 100

IMPORTANT_LOG = re.compile(r"\b(WARN|ERROR|FATAL)\b")


def redact(text: str) -> str:
    """Remove credentials before anything is stored or sent to a model."""
    for pattern, replacement in SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def _recent_logins(count: int = 5) -> list[str]:
    lines = []
    for _ in range(count):
        result = login()
        status = "succeeded" if result.good else "succeeded but SLOW" if result.ok else "FAILED"
        lines.append(redact(f"{status} in {result.seconds:.1f}s {result.error}".strip()))
        time.sleep(1)
    return lines


def _database() -> str:
    try:
        with psycopg.connect(
            host="localhost", port=15432, user="keycloak", dbname="keycloak",
            password=config.read_env()["DB_PASSWORD"], connect_timeout=8,
        ) as connection:  # fmt: skip
            started = time.monotonic()
            connection.execute("SELECT 1")
            took = (time.monotonic() - started) * 1000
            speed = "SLOW" if took > SLOW_QUERY_MS else "fast"
            return f"reachable and {speed}, one query takes {took:.0f} ms (normal is under 10 ms)"
    except psycopg.Error:
        return "NOT reachable"


def _identity_server_ready() -> str:
    try:
        return (
            "ready" if httpx.get(config.KEYCLOAK_READY_URL, timeout=4).is_success else "NOT ready"
        )
    except httpx.HTTPError:
        return "NOT responding"


def _service_account() -> str:
    try:
        return "enabled" if stack.KeycloakAdmin(timeout=5).client()["enabled"] else "DISABLED"
    except (httpx.HTTPError, KeyError, IndexError):
        return "unknown (admin API not available)"


def _certificate() -> str:
    left = certificate_seconds_left()
    if left is None:
        return "could not be read"
    if left < 0:
        return f"EXPIRED {-left / 3600:.0f} hours ago"
    return f"valid for {left / 86400:.0f} more days"


def _log_lines(since_seconds: int, limit: int = 6) -> list[str]:
    seen: dict[str, None] = {}
    for line in stack.container_logs("keycloak", since_seconds):
        if IMPORTANT_LOG.search(line):
            # Drop the timestamp so repeated lines collapse into one.
            message = line.split(" ", 2)[-1].strip()
            seen[redact(message)[:260]] = None
    return list(seen)[-limit:]


def collect(log_window_seconds: int = 25) -> dict:
    # Logins come first: their failures are what produce useful log lines.
    logins = _recent_logins()
    return {
        "recent_logins": logins,
        "containers": {
            name: stack.container_state(service) for name, service in CONTAINERS.items()
        },
        "identity_server": _identity_server_ready(),
        "database": _database(),
        "tls_certificate": _certificate(),
        "service_account": _service_account(),
        "identity_server_logs": _log_lines(log_window_seconds),
    }


def facts_to_search(facts: dict) -> list[str]:
    """One short search per fact. A single long search would be cut off by the embedding model."""
    lines = [line.strip(" -") for line in as_text(facts).splitlines()]
    return list(dict.fromkeys(line[:300] for line in lines if line and not line.endswith(":")))


def as_text(evidence: dict) -> str:
    lines = []
    for name, value in evidence.items():
        if isinstance(value, dict):
            lines += [
                f"{key} container: {'running' if state == 'running' else f'NOT RUNNING ({state})'}"
                for key, state in value.items()
            ]
        elif isinstance(value, list):
            lines.append(f"{name}:")
            lines += [f"  - {item}" for item in value] or ["  (none)"]
        else:
            lines.append(f"{name}: {value}")
    return "\n".join(lines)
