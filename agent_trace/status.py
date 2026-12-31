"""Fleet status rules. A language model never decides these.

Stuck is separate from running. Thresholds are per agent role, because a
performance run is quiet for longer than a coding run.
"""

from datetime import datetime

# Seconds without an event or heartbeat before a run is stuck, and the retry
# limit for the same failing step. Measured later on real runs; these are the
# starting values named in the fleet architecture.
THRESHOLDS = {
    "requirements": {"stuck_s": 300, "retries": 3},
    "design": {"stuck_s": 300, "retries": 3},
    "build": {"stuck_s": 180, "retries": 3},
    "test": {"stuck_s": 240, "retries": 3},
    "review": {"stuck_s": 300, "retries": 3},
    "security": {"stuck_s": 300, "retries": 3},
    "performance": {"stuck_s": 900, "retries": 2},
    "release": {"stuck_s": 180, "retries": 2},
    "unknown": {"stuck_s": 300, "retries": 3},
}

OPEN = ("running", "stuck", "paused")


def parse(ts):
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def seconds_between(start, end):
    return (parse(end) - parse(start)).total_seconds()


def thresholds(role):
    return THRESHOLDS.get(role or "unknown", THRESHOLDS["unknown"])


def decide(run, now):
    """Return (status, reason). Rules are checked in order."""
    if run.get("killed"):
        return "killed", "A person killed this run."
    if run.get("paused"):
        return "paused", "A person paused this run."
    if run.get("ended_at"):
        if run.get("stop_status") == "error":
            return "failed", "The agent stopped with an error."
        if run.get("last_test") == "failed" or run.get("outcome") == "failed":
            return "failed", run.get("fail_reason") or "The last test failed."
        return "done", "The run stopped normally."

    role = run.get("role") or "unknown"
    limits = thresholds(role)
    last = run.get("last_event_at") or run.get("started_at")
    quiet = seconds_between(last, now) if last else 0
    heartbeat = run.get("heartbeat_at")
    if heartbeat and seconds_between(heartbeat, now) > limits["stuck_s"]:
        return "stuck", "The control agent heartbeat stopped."
    if (run.get("retries") or 0) > limits["retries"]:
        return "stuck", "The same step failed past the retry limit."
    if quiet > limits["stuck_s"]:
        return "stuck", f"No event for {int(quiet)} seconds. The {role} stuck threshold is {limits['stuck_s']} seconds."
    return "running", "An event arrived within the stuck threshold."
