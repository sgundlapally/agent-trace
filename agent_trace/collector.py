"""Drain the local capture buffer and send batches to the ingest API.

If A-Proof is down, events stay on disk. Capture itself still fails open.
"""

import json
import urllib.error
import urllib.request
from pathlib import Path


def read_buffer(path):
    path = Path(path)
    if not path.exists():
        return []
    lines = path.read_text().splitlines()
    events = []
    for number, line in enumerate(lines, 1):
        try:
            events.append(json.loads(line))
        except ValueError:
            continue
        events[-1].setdefault("seq", number)
    return events


def send(url, events, collector_id="local"):
    payload = json.dumps({"collector_id": collector_id, "events": events}).encode()
    request = urllib.request.Request(url, data=payload, method="POST",
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=5) as response:
        return json.loads(response.read().decode())


def drain(buffer_path, ingest_url, collector_id="local"):
    events = read_buffer(buffer_path)
    if not events:
        return {"accepted": []}
    result = send(ingest_url, events, collector_id)
    Path(buffer_path).write_text("")
    return result


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description="Send buffered capture events to A-Proof.")
    parser.add_argument("--buffer", required=True)
    parser.add_argument("--ingest", default="http://127.0.0.1:8765/api/ingest")
    args = parser.parse_args(argv)
    try:
        print(json.dumps(drain(args.buffer, args.ingest)))
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        print(f"Ingest unavailable, keeping the buffer: {error}")
        return 0
