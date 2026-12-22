"""Rotate the service account's secret in Keycloak and in the application that uses it."""

import json
import os
import secrets
import time

from app import config, stack
from probe.synthetic_login import login


def write_consumer_secret(secret: str) -> None:
    temporary = config.CLIENT_FILE.with_suffix(".new")
    temporary.write_text(json.dumps({"secret": secret}))
    os.replace(temporary, config.CLIENT_FILE)


def rotate() -> None:
    """Set a new secret on both sides, check a login, and put the old one back if it fails.

    There is a short gap between the two writes when logins can fail. The drill measures it.
    """
    admin = stack.KeycloakAdmin()
    previous = admin.client()["secret"]
    new = secrets.token_hex(24)
    admin.update_client(secret=new)
    write_consumer_secret(new)
    for _ in range(3):
        if login().ok:
            return
        time.sleep(1)
    admin.update_client(secret=previous)
    write_consumer_secret(previous)
    raise RuntimeError("Login failed after rotation; the previous secret was restored")
