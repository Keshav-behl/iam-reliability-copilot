"""Paths, addresses and settings in one place."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "state"
CERTS = STATE / "certs"
ENV_FILE = STATE / ".env"
CLIENT_FILE = STATE / "service_client.json"
AUDIT_FILE = STATE / "audit.jsonl"
RUNBOOKS = ROOT / "runbooks"

REALM = "demo"
CLIENT_ID = "payments-service"
TEST_USER = "probe-user"

LOGIN_URL = f"https://localhost:8443/realms/{REALM}/protocol/openid-connect/token"
KEYCLOAK_URL = "http://localhost:8080"
KEYCLOAK_READY_URL = "http://localhost:9000/health/ready"
DBPROXY_URL = "http://localhost:8474"
PROMETHEUS_URL = "http://localhost:9090"
COPILOT_URL = "http://localhost:8088"

SLOW_LOGIN_SECONDS = 1.0
LOGIN_TIMEOUT_SECONDS = 6.0
VERIFY_TIMEOUT_SECONDS = 90
MAX_ATTEMPTS = 2  # fixes that may run per incident
MAX_BLOCKED = 3  # refused choices before a human takes over

DECIDER = os.getenv("DECIDER", "llm")  # "llm" or "rules"
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "auto")
NVIDIA_API_KEY = os.getenv("NVIDIA_API_KEY", "")
NVIDIA_MODEL = os.getenv("NVIDIA_MODEL", "meta/llama-3.3-70b-instruct")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:7b")
SLACK_WEBHOOK_URL = os.getenv("SLACK_WEBHOOK_URL", "")


def read_env() -> dict[str, str]:
    """Read the generated passwords written by app/setup_env.py."""
    lines = ENV_FILE.read_text().splitlines()
    return dict(line.split("=", 1) for line in lines if "=" in line)
