import json

import pytest
from cryptography import x509

from app import config, setup_env, stack
from lifecycle import certs, service_secrets
from probe.synthetic_login import LoginResult


def served():
    return x509.load_pem_x509_certificate((config.CERTS / "server.crt").read_bytes())


def test_setup_creates_matching_secrets_and_a_signed_certificate():
    setup_env.main()
    realm = json.loads((config.STATE / "realm" / "demo-realm.json").read_text())
    stored = json.loads(config.CLIENT_FILE.read_text())["secret"]
    assert realm["clients"][0]["secret"] == stored
    ca = x509.load_pem_x509_certificate((config.CERTS / "ca.crt").read_bytes())
    served().verify_directly_issued_by(ca)


def test_failed_renewal_puts_the_old_certificate_back(monkeypatch):
    certs.create_ca()
    before = certs.issue_server_certificate()

    def broken():
        raise RuntimeError("reload failed")

    monkeypatch.setattr(certs, "reload_gateway", broken)
    with pytest.raises(RuntimeError):
        certs.renew()
    assert served().serial_number == before


class FakeAdmin:
    secret = "old"

    def client(self):
        return {"secret": FakeAdmin.secret}

    def update_client(self, secret):
        FakeAdmin.secret = secret


@pytest.mark.parametrize("login_works", [True, False])
def test_rotation_keeps_both_sides_equal(monkeypatch, login_works):
    FakeAdmin.secret = "old"
    monkeypatch.setattr(stack, "KeycloakAdmin", FakeAdmin)
    monkeypatch.setattr(service_secrets, "login", lambda: LoginResult(login_works, 0.1))
    monkeypatch.setattr(service_secrets.time, "sleep", lambda _: None)
    if login_works:
        service_secrets.rotate()
        assert FakeAdmin.secret != "old"
    else:
        with pytest.raises(RuntimeError):
            service_secrets.rotate()
        assert FakeAdmin.secret == "old"
    assert json.loads(config.CLIENT_FILE.read_text())["secret"] == FakeAdmin.secret
