"""Step 2: translate Grok Build hook events into the common model.

This is the only file that knows Grok Build's event names. Supporting another
coding agent means writing another adapter that returns the same Run objects.
"""

import difflib
import hashlib
import json
from pathlib import PurePosixPath

from . import test_results
from .model import Approval, Run, Step
from .redact import redact


def read_log(path):
    """Yield (source_ref, record). A damaged line is skipped."""
    with open(path) as f:
        yield from parse_log(f, PurePosixPath(str(path)).name)


def parse_log(lines, name):
    for number, line in enumerate(lines, 1):
        try:
            record = json.loads(line)
            record["payload"]["hook_event_name"], record["captured_at"]
        except (ValueError, KeyError, TypeError):
            continue
        yield f"{name}:{number}", record


def relative(path, repo):
    if not path:
        return "unknown"
    prefix = repo.rstrip("/") + "/"
    return path[len(prefix):] if path.startswith(prefix) else path


def decode_output(raw):
    """tool_output is a JSON string. Return (text, exit_code)."""
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return raw, None
    if not isinstance(data, dict):
        return str(raw or ""), None
    text = data.get("output") or data.get("stdout") or ""
    if data.get("stderr"):
        text = f"{text}\n{data['stderr']}"
    return text, data.get("exitCode")


def diff_of(edits):
    lines = []
    for edit in edits or []:
        old = (edit.get("old_string") or "").splitlines()
        new = (edit.get("new_string") or "").splitlines()
        lines += list(difflib.unified_diff(old, new, lineterm="", n=2))[2:]
    return {
        "diff": "\n".join(lines),
        "added": sum(l.startswith("+") for l in lines),
        "removed": sum(l.startswith("-") for l in lines),
    }


def command_step(command, output, exit_code, failed=False):
    if test_results.is_test_command(command):
        status, summary = test_results.parse(output, exit_code, command)
        if status == "unknown" and failed:
            status, summary = "failed", "test command failed"
        return "test", status, {"summary": summary, "output": output}
    if failed or exit_code not in (None, 0):
        status = "failed"
    else:
        status = "ok" if exit_code == 0 else "unknown"
    return "command", status, {"output": output, "exit_code": exit_code}


class Adapter:
    def __init__(self):
        self.runs = []
        self.open_runs = {}  # session -> run in progress
        self.by_generation = {}  # generation_id -> run started by that prompt
        self.approvals = []
        self.seen_tools = {}
        self.children = []  # subagent runs
        self.delegated_calls = set()

    def start(self, record, prompt, session=None):
        p = record["payload"]
        session = session or p.get("conversation_id") or "unknown"
        key = f"{session}|{record['captured_at']}|{p.get('generation_id')}"
        run = Run(
            id=hashlib.sha1(key.encode()).hexdigest()[:12],
            source="grok-build",
            session_id=session,
            repo=record.get("repo") or "",
            branch=record.get("branch"),
            base_commit=record.get("commit"),
            prompt=redact(prompt),
            started_at=record["captured_at"],
        )
        self.runs.append(run)
        self.open_runs[session] = run
        if prompt is not None and p.get("generation_id") and p["hook_event_name"] == "beforeSubmitPrompt":
            self.by_generation[p["generation_id"]] = run
        return run

    def current(self, record):
        # Our capture test showed tool events can carry a different
        # generation_id than the prompt, so we group by conversation order.
        p = record["payload"]
        session = p.get("conversation_id") or "unknown"
        if session in self.open_runs:
            return self.open_runs[session]
        if p.get("parent_agent_id"):
            # Live subagent tool events name their parent even when no
            # subagentStart event arrived.
            parent = self.open_runs.get(p["parent_agent_id"]) or self.start(record, None, p["parent_agent_id"])
            child = self.start(record, None, session)
            child.parent_id, child.agent, child.agent_type = parent.id, "Subagent", p.get("agent_type")
            self.children.append(child)
            return child
        return self.start(record, None)

    def add(self, run, ref, record, kind, target, status, detail):
        step = Step(
            seq=len(run.steps) + 1, kind=kind, target=redact(target), status=status,
            at=record["captured_at"], duration_ms=record["payload"].get("duration"),
            detail=redact(detail), source_ref=ref,
        )
        run.steps.append(step)
        return step

    def feed(self, ref, record):
        p = record["payload"]
        event = p["hook_event_name"]

        if event == "approval":
            approval = Approval(p.get("reviewer"), p.get("decision", "approved"),
                                record["captured_at"], p.get("source", "unknown"), ref)
            self.approvals.append((record.get("repo"), record.get("branch"), approval))
        elif event == "beforeSubmitPrompt":
            child = self.open_runs.get(p.get("conversation_id"))
            if child is None or child.parent_id is None:
                self.start(record, p.get("prompt") or "")
        elif event == "subagentStart":
            self.child_start(record)
        elif event == "subagentStop":
            self.child_stop(ref, record)
        elif event == "stop":
            session = p.get("conversation_id") or "unknown"
            run = self.by_generation.get(p.get("generation_id")) or self.open_runs.get(session)
            if run and run.parent_id:
                return  # subagentStop closes subagent runs
            if run and not run.ended_at:
                run.ended_at = record["captured_at"]
                run.stop_status = p.get("status")
                if self.open_runs.get(session) is run:
                    del self.open_runs[session]
        elif event == "afterShellExecution":
            self.shell(ref, record, p.get("command", ""), p.get("output", ""), None, False)
        elif event == "afterFileEdit":
            run = self.current(record)
            self.add(run, ref, record, "edit", relative(p.get("file_path"), run.repo),
                     "ok", diff_of(p.get("edits")))
        elif event in ("postToolUse", "postToolUseFailure"):
            self.tool(ref, record, event == "postToolUseFailure")

    def child_start(self, record):
        p = record["payload"]
        parent_session = p.get("parent_conversation_id") or p.get("conversation_id") or "unknown"
        parent = self.open_runs.get(parent_session) or self.start(record, None, parent_session)
        session = p.get("subagent_id") or p.get("tool_call_id") or f"{parent.id}-{len(self.children)}"
        child = self.start(record, p.get("task") or p.get("description") or "", session)
        child.parent_id = parent.id
        child.agent, child.agent_type = "Subagent", p.get("subagent_type")
        child.title = redact(p.get("description"))
        child.branch = p.get("git_branch") or child.branch
        self.children.append(child)
        if p.get("tool_call_id"):
            self.delegated_calls.add(p["tool_call_id"])

    def child_stop(self, ref, record):
        # The documented subagentStop payload has no id, so fall back to
        # matching an open subagent with the same parent, type, and task.
        p = record["payload"]
        waiting = [c for c in self.children if not c.ended_at]
        child = next((c for c in waiting if c.session_id == p.get("subagent_id")), None)
        if child is None:
            parents = {r.id: r.session_id for r in self.runs}
            session = p.get("parent_conversation_id") or p.get("conversation_id")
            same = [c for c in waiting if c.agent_type == p.get("subagent_type")
                    and session in (None, parents[c.parent_id], c.session_id)]
            task = redact(p.get("task") or "")
            child = next((c for c in same if c.prompt == task), same[0] if len(same) == 1 else None)
        if child is None:
            return
        child.ended_at, child.stop_status = record["captured_at"], p.get("status")
        child.title = redact(p.get("description")) or child.title
        child.summary = redact(p.get("summary"))
        self.open_runs.pop(child.session_id, None)
        # If the subagent's own tool calls were not captured, keep what the
        # stop event reports.
        if not any(s.kind == "edit" for s in child.steps):
            for path in p.get("modified_files") or []:
                self.add(child, ref, record, "edit", relative(path, child.repo), "ok",
                         {"note": "Reported when the subagent finished. No diff was captured."})

    def shell(self, ref, record, command, output, exit_code, failed):
        # One command fires two hooks. Merge them using the shared tool_use_id.
        tool_id = record["payload"].get("tool_use_id")
        earlier = self.seen_tools.get(tool_id) if tool_id else None
        if earlier:
            if record["payload"]["hook_event_name"] == "afterShellExecution":
                return
            output = earlier.detail.get("output") or output
            kind, status, detail = command_step(command, output, exit_code, failed)
            earlier.kind, earlier.status, earlier.detail = kind, status, redact(detail)
            return
        run = self.current(record)
        kind, status, detail = command_step(command, output, exit_code, failed)
        step = self.add(run, ref, record, kind, command, status, detail)
        if tool_id:
            self.seen_tools[tool_id] = step

    def tool(self, ref, record, failed):
        p = record["payload"]
        name = p.get("tool_name") or "unknown"
        args = p.get("tool_input") if isinstance(p.get("tool_input"), dict) else {}
        if name == "Shell":
            text, code = (p.get("error_message", ""), None) if failed else decode_output(p.get("tool_output"))
            if not failed and code is None and not test_results.is_test_command(args.get("command", "")):
                code = 0  # postToolUse only fires on success
            self.shell(ref, record, args.get("command", ""), text, code, failed)
            return
        if p.get("tool_use_id") in self.delegated_calls and not failed:
            return  # the subagent has its own run
        if name == "Write" and not failed:
            return  # afterFileEdit already recorded this change
        run = self.current(record)
        path = args.get("file_path") or args.get("path")
        target = relative(path, run.repo) if path else name
        detail = {"tool": name}
        if failed:
            detail["error"] = p.get("error_message")
        kind = "read" if name in ("Read", "Grep", "Glob") else "other"
        self.add(run, ref, record, kind, target, "failed" if failed else "ok", detail)


def adapt(records):
    """Turn raw records into (runs, approvals)."""
    adapter = Adapter()
    for ref, record in records:
        adapter.feed(ref, record)
    return adapter.runs, adapter.approvals
