"""Evidence snapshot hashes. An approval is tied to one snapshot."""

import hashlib
import json


def evidence_hash(evidence):
    body = json.dumps(evidence or [], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(body.encode()).hexdigest()
