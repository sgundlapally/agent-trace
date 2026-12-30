"""Local control agent: heartbeats, and pause, resume, or kill when asked.

Pause holds the run before its next tool call. Kill stops the run and leaves
the branch untouched. Capture continues either way.
"""

import json
import urllib.request
from datetime import datetime, timezone


class ControlAgent:
    def __init__(self, agent_id, run_ids):
        self.agent_id = agent_id
        self.run_ids = list(run_ids)
        self.paused = set()
        self.killed = set()

    def heartbeat_events(self):
        at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        return [{"run_id": run_id, "at": at, "kind": "heartbeat", "control_agent_id": self.agent_id}
                for run_id in self.run_ids if run_id not in self.killed]

    def apply(self, command):
        action, run_id = command.get("action"), command.get("run_id")
        if run_id not in self.run_ids:
            return False, "This control agent does not own that run."
        if action == "pause":
            self.paused.add(run_id)
            return True, "Held before the next tool call."
        if action == "resume":
            self.paused.discard(run_id)
            return True, "Resumed."
        if action == "kill":
            self.killed.add(run_id)
            self.paused.discard(run_id)
            return True, "Stopped. The branch was left untouched."
        return False, "Unknown action."

    def hold_before_tool(self, run_id):
        return run_id in self.paused or run_id in self.killed


def post(url, body):
    request = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=5) as response:
        return json.loads(response.read().decode())
