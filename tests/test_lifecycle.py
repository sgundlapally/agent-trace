"""Promises about stages, linking, subagents, and work item status."""

import tempfile
import threading
import json
import unittest
from pathlib import Path
from urllib.request import urlopen

from agent_trace import capture, cli
from agent_trace.adapter import adapt, read_log
from agent_trace.analyze import analyze
from agent_trace.lifecycle import STAGES, assign_stage
from agent_trace.linking import find_ticket, link, readable_title
from agent_trace.model import Approval, Run, Step
from agent_trace.pipeline import build, sync
from agent_trace.rollup import rollup
from agent_trace.server import make_server
from agent_trace.store import SQLiteStore
from agent_trace.transcripts import fill_gaps


def at(minute):
    return f"2026-01-01T00:{minute:02d}:00+00:00"


def run(n, prompt="do it", branch="main", agent_type=None, steps=(), parent=None, stop="completed"):
    r = Run(f"r{n}", "test", f"s{n}", "/repo", branch, None, prompt, at(n),
            ended_at=at(n) if stop else None, stop_status=stop, agent_type=agent_type, parent_id=parent)
    r.steps = [Step(i, k, t, s, at(n)) for i, (k, t, s) in enumerate(steps, 1)]
    return analyze(assign_stage(r))


def item_of(*runs, approvals=()):
    (item, members), = link(list(runs))
    return rollup(item, members, approvals)


def event(name, n, session="lead", **payload):
    return (f"log:{n}", {"captured_at": at(n), "repo": "/repo", "branch": "feat",
                         "payload": {"conversation_id": session, "hook_event_name": name, **payload}})


class Stages(unittest.TestCase):
    def test_agent_type_wins(self):
        self.assertEqual(run(1, agent_type="security-review").stage, "review")

    def test_files_written(self):
        self.assertEqual(run(1, steps=[("edit", "docs/design/a.md", "ok")]).stage, "design")
        self.assertEqual(run(1, steps=[("edit", "tests/test_a.py", "ok")]).stage, "test")

    def test_activity(self):
        self.assertEqual(run(1, steps=[("edit", "src/a.py", "ok")]).stage, "build")
        self.assertEqual(run(1, steps=[("test", "pytest", "ok")]).stage, "test")

    def test_task_wording(self):
        self.assertEqual(run(1, "APP-7: Review the login change").stage, "review")

    def test_unknown_stays_unknown(self):
        r = run(1, "look into this")
        self.assertEqual((r.stage, r.outcome), ("unknown", "unverified"))

    def test_only_code_stages_need_tests(self):
        self.assertEqual(run(1, agent_type="design").outcome, "succeeded")
        self.assertEqual(run(1, agent_type="design", stop="error").outcome, "failed")
        self.assertEqual(run(1, agent_type="coder").outcome, "unverified")


class Linking(unittest.TestCase):
    def test_ticket_detection(self):
        self.assertEqual(find_ticket("feature/APP-12-login"), "APP-12")
        self.assertIsNone(find_ticket("use UTF-8 and SHA-256"))

    def test_each_signal_is_recorded(self):
        runs = [run(1, "APP-1 start", "feat"), run(2, "more", "other", parent="r1"),
                run(3, "again", "feat"), run(4, "x", "APP-1-next")]
        groups = link(runs)
        self.assertEqual(len(groups), 1)
        self.assertIn("Started by", runs[1].link_reason)
        self.assertIn("Same branch", runs[2].link_reason)
        self.assertIn("branch", runs[3].link_reason)

    def test_unrelated_runs_stay_apart(self):
        self.assertEqual(len(link([run(1), run(2)])), 2)  # main is shared by everyone
        self.assertEqual(len(link([run(1, "APP-1", "feat"), run(2, "APP-2", "feat")])), 2)

    def test_missing_prompt_still_gets_a_title(self):
        captured = run(1, prompt=None, steps=[("read", "README.md", "ok")])
        captured.prompt = None
        self.assertEqual(readable_title(captured), "Main agent session · 1 step")


class Status(unittest.TestCase):
    fail = [("test", "pytest", "failed")]
    ok = [("test", "pytest", "ok")]

    def test_failure_blocks(self):
        item = item_of(run(1, "APP-1", steps=self.fail))
        self.assertEqual((item.status, item.focus_run_id), ("blocked", "r1"))

    def test_rework_then_recovery(self):
        runs = [run(1, "APP-1", agent_type="qa", steps=self.fail),
                run(2, "APP-1", agent_type="coder", steps=self.ok)]
        item = item_of(*runs)
        self.assertEqual((item.handoffs[0].kind, item.status), ("rework", "in_progress"))
        item = item_of(*runs, run(3, "APP-1", agent_type="qa", steps=self.ok))
        self.assertEqual(next(c for c in item.stages if c.stage == "test").status, "done")

    def test_acceptance_is_timed_from_first_run(self):
        approval = Approval("rev", "approved", at(11), "review")
        item = item_of(run(1, "APP-1", "feat", "design"), approvals=[("/repo", "feat", approval)])
        self.assertEqual((item.status, item.time_to_accept_s), ("accepted", 600))


class Subagents(unittest.TestCase):
    def events(self, child_session="sub"):
        return [
            event("beforeSubmitPrompt", 0, prompt="APP-1 ship it"),
            event("subagentStart", 1, subagent_id="sub", subagent_type="qa", task="check",
                  parent_conversation_id="lead", tool_call_id="c1"),
            event("postToolUse", 2, child_session, tool_name="Shell", tool_use_id="t",
                  tool_input={"command": "pytest"}, tool_output='{"output":"2 passed in 0.1s","exitCode":0}'),
            event("subagentStop", 3, subagent_type="qa", task="check", status="completed",
                  summary="fine", modified_files=["/repo/tests/a.py"]),
            event("postToolUse", 4, tool_name="Task", tool_use_id="c1", tool_input={}),
            event("stop", 5, status="completed"),
        ]

    def test_subagent_gets_its_own_run(self):
        (lead, child), _ = adapt(self.events())
        self.assertEqual((child.parent_id, child.summary, lead.steps), (lead.id, "fine", []))
        self.assertEqual([s.kind for s in child.steps], ["test", "edit"])

    def test_coordinator_is_left_out_of_stages(self):
        _, (item,) = build(self.events())
        self.assertEqual([c.stage for c in item.stages], [s.id for s in STAGES])

    def test_capture_allows_subagents(self):
        self.assertEqual(capture.reply_for("subagentStart"), {"permission": "allow"})


class LiveSubagents(unittest.TestCase):
    """What a real multi-agent run showed: no subagentStart or subagentStop."""

    def tool(self):
        return [event("postToolUse", 1, "sub", agent_id="sub", parent_agent_id="lead",
                      agent_type="generalPurpose", tool_name="Read", tool_input={"file_path": "/repo/a.py"})]

    def fill(self, *entries):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root, "proj/agent-transcripts/lead/subagents")
            folder.mkdir(parents=True)
            (folder / "sub.jsonl").write_text("\n".join(json.dumps(e) for e in entries))
            return build(fill_gaps(self.tool(), [root]))

    @staticmethod
    def said(role, text):
        return {"role": role, "message": {"content": [{"type": "text", "text": text}]}}

    def test_parent_id_alone_links_the_child(self):
        (lead, child), _ = adapt(self.tool())
        self.assertEqual((lead.session_id, child.parent_id), ("lead", lead.id))

    def test_transcript_supplies_task_and_ending(self):
        (lead, child), (item,) = self.fill(
            self.said("user", "<user_query>\nAPP-7: Review the change\n</user_query>"),
            self.said("assistant", "Looks good"), {"type": "turn_ended", "status": "success"})
        self.assertEqual((child.stage, child.outcome, child.summary), ("review", "succeeded", "Looks good"))
        self.assertEqual((item.key, item.title, lead.agent), ("APP-7", "Review the change", "Coordinator"))

    def test_unfinished_and_cancelled_transcripts(self):
        ask = self.said("user", "Review it")
        (_, child), _ = self.fill(ask)
        self.assertEqual(child.outcome, "running")
        (_, child), _ = self.fill(ask, {"type": "turn_ended", "status": "error", "error": "User aborted request"})
        self.assertEqual(child.outcome, "unverified")

    def test_recorded_multi_agent_run(self):
        runs, (item,) = build(read_log(cli.ROOT / "fixtures" / "recorded-multi-agent.jsonl"))
        self.assertEqual(item.key, "SHOP-201")
        self.assertEqual([r.agent for r in runs][0], "Coordinator")
        self.assertEqual([(r.stage, r.outcome) for r in runs[1:]],
                         [(s, "succeeded") for s in ("requirements", "build", "test", "review")])


class Demo(unittest.TestCase):
    def test_three_scenarios(self):
        runs, items = build(read_log(cli.DEMO))
        self.assertEqual({i.key: i.status for i in items},
                         {"SHOP-101": "accepted", "SHOP-102": "accepted", "SHOP-103": "blocked"})
        self.assertTrue(any(r.rework for r in runs))

    def test_items_api(self):
        with tempfile.TemporaryDirectory() as d:
            store = SQLiteStore(Path(d) / "t.db")
            sync([cli.DEMO], store)
            server = make_server(store, port=0)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            base = f"http://127.0.0.1:{server.server_port}/api/items"
            try:
                first = json.load(urlopen(base))["items"][0]
                self.assertEqual(len(json.load(urlopen(f"{base}/{first['id']}"))["runs"]), len(first["run_ids"]))
            finally:
                server.shutdown()
                server.server_close()
