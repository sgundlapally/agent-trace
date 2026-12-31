"""Group agent runs into work items using simple, visible signals.

Signals are tried in order and the winner is saved on the run, so anyone can
see why two runs were grouped.
"""

import re

from .analyze import seconds_between
from .model import WorkItem

TICKET = re.compile(r"(?<![A-Za-z0-9])([A-Z][A-Z0-9]{1,9})-(\d{1,6})(?![A-Za-z0-9])")
# Things that look like ticket ids but are not.
NOT_TICKETS = {"UTF", "SHA", "ISO", "RFC", "CVE", "HTTP", "TLS", "SSL", "AES", "RSA", "GPT", "COVID", "PEP"}
# Everyone works on these branches, so sharing one proves nothing.
SHARED_BRANCHES = {"main", "master", "develop", "development", "trunk", "HEAD"}


def find_ticket(text):
    for prefix, number in TICKET.findall(text or ""):
        if prefix not in NOT_TICKETS:
            return f"{prefix}-{number}"
    return None


def ticket_of(run):
    for where, text in (("prompt", run.prompt), ("task title", run.title), ("branch", run.branch)):
        key = find_ticket(text)
        if key:
            return key, f"Ticket {key} in {where}"
    return None, None


def title_of(run):
    text = ((run.title or run.prompt or "").strip() or "Untitled work").splitlines()[0]
    text = re.sub(r"^\W*[A-Z][A-Z0-9]+-\d+\W*", "", text) or text
    return text if len(text) <= 90 else text[:87] + "..."


def readable_title(run):
    title = title_of(run)
    if title != "Untitled work":
        return title
    if run.steps:
        count = len(run.steps)
        return f"{run.agent} session · {count} {'step' if count == 1 else 'steps'}"
    return f"Captured run {run.id[:8]}"


def in_order(runs):
    first = runs[0].started_at if runs else None
    return sorted(runs, key=lambda r: seconds_between(first, r.started_at))


def link(runs):
    """Return a list of (WorkItem, [runs])."""
    items, members = {}, {}
    by_ticket, by_branch, by_run = {}, {}, {}
    runs = in_order(runs)
    # A coordinator whose own prompt names no ticket takes its first child's.
    inherited = {}
    for run in runs:
        if run.parent_id and ticket_of(run)[0]:
            inherited.setdefault(run.parent_id, ticket_of(run)[0])

    for run in runs:
        key, why = ticket_of(run)
        if not key and run.id in inherited and run.parent_id is None:
            key = inherited[run.id]
            why = f"Ticket {key} from a subagent it started"
        branch = (run.repo, run.branch) if run.branch and run.branch not in SHARED_BRANCHES else None
        item = None
        if key:
            item = by_ticket.get((run.repo, key))
        elif run.parent_id in by_run:
            item, why = by_run[run.parent_id], "Started by another agent in this work item"
        elif branch in by_branch:
            item, why = by_branch[branch], f"Same branch {run.branch}"

        if item is None:
            item = WorkItem(id=run.id, key=key, title=title_of(run), repo=run.repo, started_at=run.started_at)
            items[item.id], members[item.id] = item, []
            why = f"{why} (first run)" if key else "First run of this work item"
            if key:
                by_ticket[(run.repo, key)] = item

        if item.title == "Untitled work" and (run.title or run.prompt):
            item.title = title_of(run)
        run.work_item_id, run.link_reason = item.id, why
        item.run_ids.append(run.id)
        members[item.id].append(run)
        by_run[run.id] = item
        if branch:
            by_branch.setdefault(branch, item)

    return [(items[i], members[i]) for i in items]
