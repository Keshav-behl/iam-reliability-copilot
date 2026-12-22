"""Create fresh passwords, certificates and the Keycloak realm for one test environment."""

import json
import os
import secrets

from app import config
from lifecycle import certs


def main() -> None:
    config.STATE.mkdir(exist_ok=True)
    (config.STATE / "realm").mkdir(exist_ok=True)
    env = {
        "DB_PASSWORD": secrets.token_hex(16),
        "ADMIN_PASSWORD": secrets.token_hex(16),
        "USER_PASSWORD": secrets.token_hex(16),
    }
    client_secret = secrets.token_hex(24)
    if os.getenv("GITHUB_ACTIONS"):
        for value in (*env.values(), client_secret):
            print(f"::add-mask::{value}")

    config.ENV_FILE.write_text("".join(f"{k}={v}\n" for k, v in env.items()))
    config.ENV_FILE.chmod(0o600)
    config.CLIENT_FILE.write_text(json.dumps({"secret": client_secret}))

    realm = {
        "realm": config.REALM,
        "enabled": True,
        "clients": [
            {
                "clientId": config.CLIENT_ID,
                "enabled": True,
                "secret": client_secret,
                "publicClient": False,
                "serviceAccountsEnabled": True,
                "directAccessGrantsEnabled": True,
                "standardFlowEnabled": False,
            }
        ],
        "users": [
            {
                "username": config.TEST_USER,
                "enabled": True,
                "email": "probe@example.com",
                "emailVerified": True,
                "firstName": "Probe",
                "lastName": "User",
                "credentials": [{"type": "password", "value": env["USER_PASSWORD"]}],
            }
        ],
    }
    (config.STATE / "realm" / "demo-realm.json").write_text(json.dumps(realm))
    certs.create_ca()
    certs.issue_server_certificate()
    print("Environment ready in state/")


if __name__ == "__main__":
    main()
