"""Each test states one promise the product makes."""

import json
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.request import urlopen

from agent_trace import cli, github, test_results
from agent_trace.adapter import adapt
from agent_trace.analyze import analyze
from agent_trace.model import Run, Step
from agent_trace.pipeline import sync
from agent_trace.redact import redact
from agent_trace.server import make_server
from agent_trace.store import SQLiteStore


def make_run(*steps, stop="completed"):
    run = Run("r", "test", "s", "/repo", "b", None, "fix it", "2026-01-01T00:00:00+00:00",
              ended_at="2026-01-01T00:01:00+00:00" if stop else None, stop_status=stop)
    run.steps = [Step(i, kind, "x", status, run.started_at) for i, (kind, status) in enumerate(steps, 1)]
    return analyze(run)


def event(name, second, **payload):
    payload = {"conversation_id": "c", "generation_id": "g", "hook_event_name": name, **payload}
    return (f"log:{second}", {"captured_at": f"2026-01-01T00:00:{second:02d}+00:00",
                              "repo": "/repo", "branch": "b", "payload": payload})


class OutcomeRules(unittest.TestCase):
    def test_passing_tests_succeed(self):
        self.assertEqual(make_run(("edit", "ok"), ("test", "ok")).outcome, "succeeded")

    def test_no_tests_is_unverified(self):
        self.assertEqual(make_run(("edit", "ok")).outcome, "unverified")

    def test_edit_after_passing_test_is_unverified(self):
        self.assertEqual(make_run(("test", "ok"), ("edit", "ok")).outcome, "unverified")

    def test_unfinished_run_is_running(self):
        self.assertEqual(make_run(("test", "ok"), stop=None).outcome, "running")

    def test_agent_error_fails(self):
        self.assertEqual(make_run(("read", "failed"), stop="error").failure_seq, 1)

    def test_recovery_counts_a_retry(self):
        run = make_run(("test", "failed"), ("edit", "ok"), ("test", "ok"))
        self.assertEqual((run.outcome, run.steps[-1].attempt, run.failure_seq), ("succeeded", 2, None))

    def test_failure_point_ignores_recovered_failures(self):
        run = make_run(("test", "failed"), ("test", "ok"), ("test", "failed"), ("test", "failed"))
        self.assertEqual(run.failure_seq, 3)


class TestResults(unittest.TestCase):
    def test_detects_only_real_test_commands(self):
        self.assertTrue(test_results.is_test_command("cd app && python3 -m pytest -q"))
        self.assertFalse(test_results.is_test_command("cat pytest.ini"))
        self.assertFalse(test_results.is_test_command("pip install pytest"))

    def test_summary_beats_misleading_exit_code(self):
        out = "Ran 3 tests in 0.1s\n\nFAILED (failures=1)\n"
        self.assertEqual(test_results.parse(out, 0, "pytest; ls")[0], "failed")

    def test_pytest_summaries(self):
        self.assertEqual(test_results.parse("==== 3 passed in 0.02s ====")[0], "ok")
        self.assertEqual(test_results.parse("1 failed, 2 passed in 0.10s")[0], "failed")
        self.assertEqual(test_results.parse("no tests ran in 0.01s")[0], "unknown")


class AdapterRules(unittest.TestCase):
    def test_duplicate_shell_events_become_one_step(self):
        runs, _ = adapt([
            event("beforeSubmitPrompt", 0, prompt="go"),
            event("afterShellExecution", 1, command="ls", output="a", tool_use_id="t", generation_id="other"),
            event("postToolUse", 1, tool_name="Shell", tool_input={"command": "ls"},
                  tool_output='{"output":"a","exitCode":0}', tool_use_id="t"),
            event("stop", 2, status="completed"),
        ])
        self.assertEqual(len(runs), 1)
        self.assertEqual([s.status for s in runs[0].steps], ["ok"])

    def test_late_stop_closes_its_own_run(self):
        runs, _ = adapt([
            event("beforeSubmitPrompt", 0, prompt="one", generation_id="1"),
            event("beforeSubmitPrompt", 1, prompt="two", generation_id="2"),
            event("stop", 2, status="error", generation_id="1"),
        ])
        self.assertEqual([r.stop_status for r in runs], ["error", None])

    def test_secrets_are_masked(self):
        self.assertNotIn("hunter2hunter2", redact("API_KEY=hunter2hunter2"))


class Capture(unittest.TestCase):
    def call(self, text, log):
        return subprocess.run([sys.executable, str(cli.CAPTURE), str(log)], input=text,
                              capture_output=True, text=True)

    def test_bad_input_never_breaks_the_agent(self):
        result = self.call("not json", "/nonexistent/x")
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "{}"))

    def test_email_and_file_contents_are_dropped(self):
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "e.jsonl"
            self.call(json.dumps({"hook_event_name": "postToolUse", "tool_name": "Read",
                                  "tool_output": "private", "user_email": "a@b.c"}), log)
            payload = json.loads(log.read_text())["payload"]
            self.assertNotIn("user_email", payload)
            self.assertNotIn("tool_output", payload)

    def test_install_keeps_other_hooks(self):
        with tempfile.TemporaryDirectory() as d:
            config = Path(d) / "hooks.json"
            config.write_text(json.dumps({"version": 1, "hooks": {"stop": [{"command": "mine.sh"}]}}))
            cli.edit_hooks(d, True, "hooks.json")
            cli.edit_hooks(d, True, "hooks.json")
            self.assertEqual(len(json.loads(config.read_text())["hooks"]["stop"]), 2)
            cli.edit_hooks(d, False, "hooks.json")
            self.assertEqual(json.loads(config.read_text())["hooks"], {"stop": [{"command": "mine.sh"}]})


class Acceptance(unittest.TestCase):
    pr = {"number": 7, "created_at": "2026-01-01T00:00:00Z", "closed_at": "2026-01-01T02:00:00Z",
          "merged_at": "2026-01-01T02:00:00Z", "html_url": "https://github.com/o/r/pull/7",
          "merged_by": {"login": "dev"}}

    def lookup(self, reviews):
        def fetch(path):
            if "/reviews" in path:
                return reviews
            return [self.pr] if "?" in path else self.pr
        return github.acceptance_for("o/r", "b", "2026-01-01T00:30:00+00:00", fetch)

    def test_review_is_preferred(self):
        review = {"state": "APPROVED", "submitted_at": "2026-01-01T01:00:00Z", "user": {"login": "rev"}}
        self.assertEqual(self.lookup([review]).reviewer, "rev")

    def test_merge_is_the_fallback(self):
        self.assertEqual(self.lookup([]).decision, "merged")

    def test_repo_slug(self):
        self.assertEqual(github.repo_slug("git@github.com:o/r.git"), "o/r")


class EndToEnd(unittest.TestCase):
    def test_demo_runs_reach_the_api(self):
        with tempfile.TemporaryDirectory() as d:
            store = SQLiteStore(Path(d) / "t.db")
            recorded = cli.ROOT / "fixtures" / "recorded.jsonl"
            sync([recorded], store)
            sync([recorded], store)  # syncing twice must not duplicate
            server = make_server(store, port=0)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            base = f"http://127.0.0.1:{server.server_port}"
            try:
                runs = json.load(urlopen(base + "/api/runs"))["runs"]
                self.assertEqual([r["outcome"] for r in runs], ["succeeded", "failed", "succeeded", "unverified"])
                self.assertIsNotNone(runs[0]["time_to_accept_s"])
                self.assertEqual(len(json.load(urlopen(f"{base}/api/runs/{runs[0]['id']}"))["steps"]), 6)
            finally:
                server.shutdown()
                server.server_close()
