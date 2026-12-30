"""Append-only audit log. Each entry stores the hash of the previous entry.

Entries are never updated or deleted. A broken chain means the log was edited.
"""

import hashlib
import json

GENESIS = "0" * 64


def canonical(entry):
    body = {k: entry[k] for k in ("sequence", "previous_hash", "actor", "action", "target", "at", "details")}
    return json.dumps(body, sort_keys=True, separators=(",", ":"))


def digest(entry):
    return hashlib.sha256(canonical(entry).encode()).hexdigest()


def next_entry(previous, actor, action, target, at, details):
    sequence = 1 if previous is None else previous["sequence"] + 1
    previous_hash = GENESIS if previous is None else previous["hash"]
    entry = {
        "sequence": sequence,
        "previous_hash": previous_hash,
        "actor": actor,
        "action": action,
        "target": target,
        "at": at,
        "details": details or {},
    }
    entry["hash"] = digest(entry)
    return entry


def verify(entries):
    """Return True if the chain is intact."""
    previous = None
    for entry in entries:
        expected_prev = GENESIS if previous is None else previous["hash"]
        if entry.get("previous_hash") != expected_prev:
            return False
        if entry.get("hash") != digest(entry):
            return False
        if previous and entry.get("sequence") != previous["sequence"] + 1:
            return False
        previous = entry
    return True
