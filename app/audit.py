"""Append-only log. Each entry includes the hash of the one before, so edits are detectable."""

import datetime as dt
import hashlib
import json
import threading

from app import config

_lock = threading.Lock()


def _hash(entry: dict) -> str:
    body = {key: value for key, value in entry.items() if key != "hash"}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def _read() -> list[dict]:
    if not config.AUDIT_FILE.exists():
        return []
    return [json.loads(line) for line in config.AUDIT_FILE.read_text().splitlines()]


def record(event: str, **details) -> None:
    with _lock:
        entries = _read()
        entry = {
            "time": dt.datetime.now(dt.UTC).isoformat(),
            "event": event,
            "details": details,
            "previous": entries[-1]["hash"] if entries else "",
        }
        entry["hash"] = _hash(entry)
        with config.AUDIT_FILE.open("a") as file:
            file.write(json.dumps(entry) + "\n")


def verify() -> bool:
    previous = ""
    for entry in _read():
        if entry["previous"] != previous or entry["hash"] != _hash(entry):
            return False
        previous = entry["hash"]
    return True
