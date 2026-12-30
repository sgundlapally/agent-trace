"""Step 1 of the pipeline: record what the coding agent does.

Grok Build calls this script (a "hook") whenever something happens, such as a
prompt being sent or a file being edited. The script adds a timestamp and git
details, appends one JSON line to a log, and gets out of the way.

Golden rule: capture must never break the agent. Every error is swallowed and
the script always exits 0.
"""

import fcntl
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

# Fields we deliberately do not keep. Data minimization starts at capture.
DROPPED_FIELDS = ("user_email", "transcript_path", "agent_transcript_path")
MAX_TEXT = 20000


def git(repo, *args):
    """Return git output, or None if git is unavailable or this is not a repo."""
    try:
        result = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True, text=True, timeout=2,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() or None if result.returncode == 0 else None


def trim(value):
    """Keep the tail of very long text. Test summaries sit at the end."""
    if isinstance(value, str) and len(value) > MAX_TEXT:
        return "[trimmed]..." + value[-MAX_TEXT:]
    if isinstance(value, dict):
        return {k: trim(v) for k, v in value.items()}
    if isinstance(value, list):
        return [trim(v) for v in value]
    return value


def build_record(payload, repo):
    payload = {k: v for k, v in payload.items() if k not in DROPPED_FIELDS}
    # For reads we only need the path, so the file contents are discarded.
    if payload.get("tool_name") == "Read":
        payload.pop("tool_output", None)
    return {
        "captured_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "repo": str(repo),
        "branch": git(repo, "branch", "--show-current"),
        "commit": git(repo, "rev-parse", "HEAD"),
        "payload": trim(payload),
    }


def append(log_path, record):
    log_path.parent.mkdir(parents=True, exist_ok=True)
    # 0o600: only the owner can read the log, because it contains source code.
    fd = os.open(log_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)  # parallel tool calls must not interleave
        f.write(json.dumps(record) + "\n")


def reply_for(event):
    # These two hooks can block the agent, so they need an explicit "go ahead".
    if event == "beforeSubmitPrompt":
        return {"continue": True}
    if event == "subagentStart":
        return {"permission": "allow"}
    return {}


def main(argv):
    event = None
    try:
        payload = json.load(sys.stdin)
        event = payload.get("hook_event_name")
        log_path = Path(argv[1])
        roots = payload.get("workspace_roots") or []
        repo = os.environ.get("CURSOR_PROJECT_DIR") or (roots[0] if roots else os.getcwd())
        record = build_record(payload, repo)
        append(log_path, record)
        buffer = os.environ.get("AGENT_TRACE_BUFFER")
        if buffer:
            append(Path(buffer), record)
    except Exception:
        pass  # fail open
    print(json.dumps(reply_for(event)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
