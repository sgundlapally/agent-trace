"""Step 3: decide what happened in a run, using fixed rules.

No AI model is used here. The same events always produce the same verdict,
and every rule has a unit test.
"""

from datetime import datetime

from .lifecycle import needs_tests


def seconds_between(start, end):
    parse = lambda s: datetime.fromisoformat(s.replace("Z", "+00:00"))
    return (parse(end) - parse(start)).total_seconds()


def assign_attempts(steps):
    """The first edit after a failed test begins a new attempt."""
    attempt, retry_pending = 1, False
    for step in steps:
        if step.kind == "edit" and retry_pending:
            attempt, retry_pending = attempt + 1, False
        step.attempt = attempt
        if step.kind == "test":
            retry_pending = step.status == "failed"


def first_unrecovered_failure(steps):
    """The first failed test after the last passing test."""
    candidate = None
    for step in steps:
        if step.kind != "test":
            continue
        if step.status == "ok":
            candidate = None
        elif step.status == "failed" and candidate is None:
            candidate = step
    if candidate is None:
        failed = [s for s in steps if s.status == "failed"]
        candidate = failed[-1] if failed else None
    return candidate


def decide(run):
    """Return (outcome, reason). Rules are checked in order."""
    if not run.ended_at:
        return "running", "The agent has not finished yet."
    tests = [s for s in run.steps if s.kind == "test"]
    last = tests[-1] if tests else None
    if run.stop_status == "error":
        return "failed", "The agent stopped with an error."
    if last and last.status == "failed":
        return "failed", f"The last test run failed. {last.detail.get('summary', '')}".strip()
    if run.stop_status == "aborted":
        return "unverified", "The run was stopped before it finished."
    if not needs_tests(run.stage):
        # Requirements, design, review, and release work is not proven by tests.
        return "succeeded", "The agent finished its task."
    if not last:
        return "unverified", "No tests were run."
    if last.status != "ok":
        return "unverified", "The last test result could not be read."
    if any(s.kind == "edit" and s.seq > last.seq for s in run.steps):
        return "unverified", "Files were edited after the last passing test."
    retries = run.steps[-1].attempt - 1
    if retries:
        return "succeeded", f"Tests passed after {retries} {'retry' if retries == 1 else 'retries'}."
    return "succeeded", "Tests passed."


def attach_approval(run, approvals):
    """Link the earliest acceptance on the same repo and branch after the run."""
    if not run.branch or not run.ended_at:
        return
    matches = [
        a for repo, branch, a in approvals
        if repo == run.repo and branch == run.branch
        and seconds_between(run.ended_at, a.at) >= 0
    ]
    if matches:
        run.approval = min(matches, key=lambda a: seconds_between(run.started_at, a.at))


def analyze(run):
    assign_attempts(run.steps)
    run.outcome, run.reason = decide(run)
    failure = first_unrecovered_failure(run.steps) if run.outcome == "failed" else None
    run.failure_seq = failure.seq if failure else None
    if run.approval:
        run.time_to_accept_s = seconds_between(run.started_at, run.approval.at)
    return run
