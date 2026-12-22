"""Log in as a test user, the way a real application would, and export the result as metrics."""

import argparse
import json
import socket
import ssl
import sys
import time
from dataclasses import dataclass

import httpx
from cryptography import x509
from prometheus_client import Counter, Gauge, start_http_server

from app import config


@dataclass
class LoginResult:
    ok: bool
    seconds: float
    error: str = ""

    @property
    def good(self) -> bool:
        """Good means it worked and was fast enough for the service target."""
        return self.ok and self.seconds <= config.SLOW_LOGIN_SECONDS


def login() -> LoginResult:
    started = time.monotonic()
    try:
        # Read files every time so rotated certificates and secrets are picked up at once.
        context = ssl.create_default_context(cafile=str(config.CERTS / "ca.crt"))
        reply = httpx.post(
            config.LOGIN_URL,
            data={
                "grant_type": "password",
                "client_id": config.CLIENT_ID,
                "client_secret": json.loads(config.CLIENT_FILE.read_text())["secret"],
                "username": config.TEST_USER,
                "password": config.read_env()["USER_PASSWORD"],
            },
            verify=context,
            timeout=config.LOGIN_TIMEOUT_SECONDS,
        )
        seconds = time.monotonic() - started
        if reply.status_code == 200 and "access_token" in reply.json():
            return LoginResult(True, seconds)
        return LoginResult(False, seconds, f"HTTP {reply.status_code}: {reply.text[:160]}")
    except Exception as error:  # any failure is a failed login
        seconds = time.monotonic() - started
        return LoginResult(False, seconds, f"{type(error).__name__}: {error}"[:200])


def certificate_seconds_left() -> float | None:
    """Read the expiry of the certificate actually being served."""
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    try:
        with socket.create_connection(("localhost", 8443), timeout=2) as raw:
            with context.wrap_socket(raw, server_hostname="localhost") as tls:
                certificate = x509.load_der_x509_certificate(tls.getpeercert(True))
    except OSError:
        return None
    return certificate.not_valid_after_utc.timestamp() - time.time()


def serve(port: int = 9200) -> None:
    success = Gauge("login_success", "1 if the last test login worked")
    latency = Gauge("login_latency_seconds", "Duration of the last test login")
    expiry = Gauge("certificate_expiry_seconds", "Seconds until the served certificate expires")
    attempts = Counter("login_attempts", "Test logins", ["result"])
    start_http_server(port)
    while True:
        result = login()
        success.set(int(result.ok))
        latency.set(result.seconds)
        attempts.labels("good" if result.good else "bad").inc()
        left = certificate_seconds_left()
        if left is not None:
            expiry.set(left)
        time.sleep(0.5)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--serve", action="store_true", help="run forever and export metrics")
    if parser.parse_args().serve:
        serve()
        return
    for _ in range(20):  # allow for the first, slower login after start-up
        result = login()
        print(result)
        if result.ok:
            return
        time.sleep(2)
    sys.exit("Login never succeeded")


if __name__ == "__main__":
    main()
