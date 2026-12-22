import pytest

from app import config


@pytest.fixture(autouse=True)
def temporary_state(tmp_path, monkeypatch):
    """Every test gets its own state folder, so nothing touches a real environment."""
    monkeypatch.setattr(config, "STATE", tmp_path)
    monkeypatch.setattr(config, "CERTS", tmp_path / "certs")
    monkeypatch.setattr(config, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setattr(config, "CLIENT_FILE", tmp_path / "service_client.json")
    monkeypatch.setattr(config, "AUDIT_FILE", tmp_path / "audit.jsonl")
