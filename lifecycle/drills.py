"""Measure certificate renewal, secret rotation and a full database restore."""

import argparse
import json
import subprocess
import threading
import time
from pathlib import Path

from app import config, stack
from lifecycle import certs, service_secrets
from probe.synthetic_login import certificate_seconds_left, login


class ContinuousLogins:
    """Keep logging in from the background and count failures while a drill runs."""

    def __enter__(self):
        self.results, self._stop = [], threading.Event()
        self._thread = threading.Thread(target=self._run)
        self._thread.start()
        time.sleep(2)
        return self

    def _run(self):
        while not self._stop.is_set():
            self.results.append(login())
            time.sleep(0.1)

    def __exit__(self, *_):
        time.sleep(2)
        self._stop.set()
        self._thread.join()

    def summary(self) -> dict:
        return {"logins": len(self.results), "failed": sum(not r.ok for r in self.results)}


def wait_for_login(limit: float = 180) -> float:
    started = time.monotonic()
    while time.monotonic() - started < limit:
        if login().ok:
            return time.monotonic() - started
        time.sleep(0.5)
    raise RuntimeError("Login did not come back")


def certificate_drill(times: int) -> dict:
    certs.issue_server_certificate(valid_hours=2)
    certs.reload_gateway()
    time.sleep(1)
    before = certificate_seconds_left()
    with ContinuousLogins() as traffic:
        for _ in range(times):
            certs.renew()
            time.sleep(1)
    return {
        "renewals": times,
        "hours_left_before": round(before / 3600, 1),
        "hours_left_after": round(certificate_seconds_left() / 3600, 1),
        **traffic.summary(),
    }


def secret_drill(times: int) -> dict:
    with ContinuousLogins() as traffic:
        for _ in range(times):
            service_secrets.rotate()
            time.sleep(1)
    return {"rotations": times, **traffic.summary()}


def restore_drill() -> dict:
    """Back up, add one more user, destroy the database, restore it, and log in again."""
    admin = stack.KeycloakAdmin()
    admin.create_user("created-before-backup")
    backup = config.STATE / "backup.dump"
    dump = ["docker", "exec", "iam-postgres-1", "pg_dump", "-U", "keycloak", "-Fc", "keycloak"]
    with backup.open("wb") as file:
        subprocess.run(dump, stdout=file, check=True, timeout=120)
    backed_up = time.monotonic()
    time.sleep(5)
    admin.create_user("created-after-backup")

    destroyed = time.monotonic()
    stack.compose("rm", "-sf", "keycloak", "postgres")
    subprocess.run(["docker", "volume", "rm", "iam_pgdata"], check=True, capture_output=True)
    assert not login().ok, "Login should fail with no database"

    stack.compose("up", "-d", "--wait", "postgres")
    restore = ["docker", "exec", "-i", "iam-postgres-1", "pg_restore", "-U", "keycloak"]
    with backup.open("rb") as file:
        subprocess.run([*restore, "-d", "keycloak"], stdin=file, check=True, timeout=180)
    stack.compose("up", "-d", "--wait", "keycloak")
    wait_for_login()
    restored = time.monotonic()

    admin = stack.KeycloakAdmin()
    return {
        "restore_seconds": round(restored - destroyed, 1),
        "data_loss_window_seconds": round(destroyed - backed_up, 1),
        "user_created_before_backup_kept": admin.user_exists("created-before-backup"),
        "user_created_after_backup_kept": admin.user_exists("created-after-backup"),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--times", type=int, default=10)
    parser.add_argument("--out", type=Path, default=Path("results"))
    args = parser.parse_args()
    args.out.mkdir(exist_ok=True)
    result = {
        "certificate": certificate_drill(args.times),
        "secret": secret_drill(args.times),
        "restore": restore_drill(),
    }
    (args.out / "drills.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
