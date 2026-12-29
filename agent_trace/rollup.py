"""Summarize all the runs of one work item into a single status."""

from .analyze import seconds_between
from .lifecycle import ORDER, STAGES, Stage, label
from .model import Handoff, StageCell

CELL_STATUS = {"succeeded": "done", "failed": "failed", "running": "running", "unverified": "unverified"}


def is_coordinator(run, runs):
    """A parent that only handed work to subagents has no stage of its own."""
    return run.stage == "unknown" and any(r.parent_id == run.id for r in runs)


def find_handoffs(runs):
    handoffs, previous = [], None
    for run in runs:
        if previous:
            back = ORDER.get(run.stage, 99) < ORDER.get(previous.stage, -1)
            if back and previous.outcome == "failed":
                kind, run.rework = "rework", True
            elif run.stage == previous.stage and previous.outcome == "failed":
                kind = "retry"
            elif run.parent_id == previous.id:
                kind = "delegated"
            else:
                kind = "handoff"
            handoffs.append(Handoff(previous.id, run.id, kind))
        previous = run
    return handoffs


def build_cells(runs):
    stages = list(STAGES)
    if any(r.stage == "unknown" for r in runs):
        stages.append(Stage("unknown", "Unknown", "", True, ""))
    cells = []
    for stage in stages:
        mine = [r for r in runs if r.stage == stage.id]
        cell = StageCell(stage.id, stage.label)
        if mine:
            cell.status = CELL_STATUS[mine[-1].outcome]  # the latest attempt counts
            cell.run_ids = [r.id for r in mine]
            cell.agents = list(dict.fromkeys(r.agent for r in mine))
        cells.append(cell)
    return cells


def decide(item, runs):
    """Return (status, reason, focus run). Rules are checked in order."""
    if not runs:
        return "needs_attention", "No agent work was recorded.", None
    latest = {r.stage: r for r in runs}
    last = runs[-1]
    if last.outcome == "failed":
        return "blocked", f"Blocked in {label(last.stage)}. {last.reason}", last
    active = [r for r in latest.values() if r.outcome == "running"]
    if active:
        return "in_progress", f"{active[-1].agent} is working in {label(active[-1].stage)}.", active[-1]
    # An earlier failure only still counts if nothing later in the same stage fixed it.
    failed = [r for r in latest.values() if r.outcome == "failed"]
    if failed and not last.rework:
        return "blocked", f"Blocked in {label(failed[0].stage)}. {failed[0].reason}", failed[0]
    if failed:
        return "in_progress", f"Reworked in {label(last.stage)}. Waiting for {label(failed[0].stage)} again.", last
    if item.approval:
        return "accepted", f"Accepted by {item.approval.reviewer or 'a reviewer'}.", last
    if last.stage == STAGES[-1].id and last.outcome == "succeeded":
        return "released", f"Completed {label(last.stage)}.", last
    unsure = [r for r in latest.values() if r.outcome == "unverified"]
    if unsure:
        return "needs_attention", f"{label(unsure[0].stage)} is unverified. {unsure[0].reason}", unsure[0]
    return "in_progress", f"Finished {label(last.stage)}. Waiting for the next stage.", last


def rollup(item, runs, approvals=()):
    for r in runs:
        if is_coordinator(r, runs):
            r.agent, r.stage_reason = "Coordinator", "Delegated the work to other agents"
    work = [r for r in runs if not is_coordinator(r, runs)]
    # A coordinator that itself errored still matters.
    work += [r for r in runs if r not in work and r.outcome == "failed"]
    work.sort(key=runs.index)

    branches = {r.branch for r in runs if r.branch}
    found = [a for repo, branch, a in approvals
             if repo == item.repo and branch in branches and seconds_between(item.started_at, a.at) >= 0]
    if found:
        item.approval = min(found, key=lambda a: seconds_between(item.started_at, a.at))
        item.time_to_accept_s = seconds_between(item.started_at, item.approval.at)

    item.handoffs = find_handoffs(work)
    item.stages = build_cells(work)
    item.status, item.reason, focus = decide(item, work)
    item.focus_run_id = focus.id if focus else None
    return item
