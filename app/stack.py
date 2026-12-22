"""Small helpers that talk to Docker, Keycloak's admin API and the database proxy."""

import subprocess

import httpx

from app import config


def compose(*args: str, timeout: int = 240) -> str:
    command = [
        "docker", "compose",
        "--env-file", str(config.ENV_FILE),
        "-f", str(config.ROOT / "infra" / "docker-compose.yml"),
        *args,
    ]  # fmt: skip
    done = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    if done.returncode != 0:
        raise RuntimeError(f"docker compose {args[0]} failed: {done.stderr[-500:]}")
    return done.stdout


def container_state(service: str) -> str:
    done = subprocess.run(
        ["docker", "inspect", "-f", "{{.State.Status}}", f"iam-{service}-1"],
        capture_output=True, text=True, timeout=20,
    )  # fmt: skip
    return done.stdout.strip() or "missing"


def container_logs(service: str, since_seconds: int) -> list[str]:
    done = subprocess.run(
        ["docker", "logs", "--since", f"{since_seconds}s", f"iam-{service}-1"],
        capture_output=True, text=True, timeout=20,
    )  # fmt: skip
    return (done.stdout + done.stderr).splitlines()


class KeycloakAdmin:
    """Only the few admin calls this project needs."""

    def __init__(self, timeout: float = 8) -> None:
        self.http = httpx.Client(base_url=config.KEYCLOAK_URL, timeout=timeout)
        reply = self.http.post(
            "/realms/master/protocol/openid-connect/token",
            data={
                "grant_type": "password",
                "client_id": "admin-cli",
                "username": "admin",
                "password": config.read_env()["ADMIN_PASSWORD"],
            },
        )
        reply.raise_for_status()
        self.http.headers["Authorization"] = f"Bearer {reply.json()['access_token']}"

    def client(self) -> dict:
        reply = self.http.get(
            f"/admin/realms/{config.REALM}/clients", params={"clientId": config.CLIENT_ID}
        )
        reply.raise_for_status()
        return reply.json()[0]

    def update_client(self, **changes) -> None:
        client = {**self.client(), **changes}
        path = f"/admin/realms/{config.REALM}/clients/{client['id']}"
        self.http.put(path, json=client).raise_for_status()

    def create_user(self, username: str) -> None:
        reply = self.http.post(
            f"/admin/realms/{config.REALM}/users", json={"username": username, "enabled": True}
        )
        reply.raise_for_status()

    def user_exists(self, username: str) -> bool:
        reply = self.http.get(
            f"/admin/realms/{config.REALM}/users", params={"username": username, "exact": True}
        )
        reply.raise_for_status()
        return bool(reply.json())


def set_db_latency(milliseconds: int) -> None:
    httpx.post(
        f"{config.DBPROXY_URL}/proxies/database/toxics",
        json={"name": "slow", "type": "latency", "attributes": {"latency": milliseconds}},
        timeout=5,
    ).raise_for_status()


def reset_db_proxy() -> None:
    httpx.post(f"{config.DBPROXY_URL}/reset", timeout=5).raise_for_status()
