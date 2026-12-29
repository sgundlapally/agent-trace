"""Fill gaps in subagent capture from the transcripts Grok Build saves.

In our first live multi-agent run, the documented subagentStart and
subagentStop hooks never fired. Tool events did carry `agent_id` and
`parent_agent_id`, but not the task or whether the subagent had finished.
Both are in the subagent's transcript, so this module reads them there and
inserts the missing start and stop events.
"""

import json
import re
from datetime import datetime, timezone
from pathlib import Path

ROOTS = [Path.home() / ".grok/agent-host-daemon/projects", Path.home() / ".cursor/projects"]
SAFE_ID = re.compile(r"^[A-Za-z0-9_-]+$")
STATUS = {"success": "completed", "completed": "completed", "error": "error", "aborted": "aborted",
          "cancelled": "aborted", "canceled": "aborted"}


def find(parent, child, roots=ROOTS):
    if not (SAFE_ID.match(parent or "") and SAFE_ID.match(child or "")):
        return None
    for root in roots:
        for path in Path(root).glob(f"*/agent-transcripts/{parent}/subagents/{child}.jsonl"):
            return path
    return None


def read(path):
    """Return (task, summary, status). status is None while still running."""
    task = summary = status = None
    with open(path, errors="replace") as f:
        for line in f:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if entry.get("type") == "turn_ended":
                status = STATUS.get(entry.get("status"), "error" if entry.get("error") else "aborted")
                if "abort" in str(entry.get("error", "")).lower():
                    status = "aborted"  # a user cancelling is reported as an error
                continue
            blocks = (entry.get("message") or {}).get("content") or []
            text = "\n".join(b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text")
            if entry.get("role") == "user":
                status = None
                if task is None:
                    found = re.search(r"<user_query>\s*(.*?)\s*</user_query>", text, re.S)
                    task = (found.group(1) if found else text).strip()
            elif entry.get("role") == "assistant" and text.strip():
                summary = text.strip()
    return task, summary, status


def _event(record, name, at, **fields):
    p = record["payload"]
    payload = {"hook_event_name": name, "subagent_id": p["agent_id"],
               "conversation_id": p["parent_agent_id"], "parent_conversation_id": p["parent_agent_id"],
               "subagent_type": p.get("agent_type"), "filled_from": "transcript", **fields}
    return {**record, "captured_at": at, "payload": payload}


def fill_gaps(records, roots=ROOTS):
    records = list(records)
    announced = {r["payload"].get("subagent_id") for _, r in records
                 if r["payload"]["hook_event_name"] == "subagentStart"}
    spans = {}
    for i, (_, r) in enumerate(records):
        p = r["payload"]
        child = p.get("agent_id")
        if child and p.get("parent_agent_id") and child not in announced:
            spans.setdefault(child, [i, i])[1] = i

    before, after = {}, {}
    for child, (first, last) in spans.items():
        start, end = records[first][1], records[last][1]
        path = find(start["payload"]["parent_agent_id"], child, roots)
        if not path:
            continue
        try:
            task, summary, status = read(path)
            modified = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
        except OSError:
            continue
        ref = f"transcript:{child[:8]}"
        before[first] = (ref, _event(start, "subagentStart", start["captured_at"], task=task or ""))
        if status:
            ended = end["captured_at"]
            if modified > datetime.fromisoformat(ended):
                ended = modified.isoformat(timespec="milliseconds")
            after[last] = (ref, _event(end, "subagentStop", ended, task=task or "",
                                       status=status, summary=summary))

    filled = []
    for i, item in enumerate(records):
        if i in before:
            filled.append(before[i])
        filled.append(item)
        if i in after:
            filled.append(after[i])
    return filled
