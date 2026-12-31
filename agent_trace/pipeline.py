"""Connects the stages: raw log -> adapter -> analyzer -> linker -> store."""

import json
from pathlib import Path

from .adapter import adapt, parse_log
from .analyze import analyze, attach_approval
from .catalog_live import dedupe_events, trace_runs
from .lifecycle import assign_stage
from .linking import link, readable_title
from .rollup import rollup
from .transcripts import fill_gaps


def split_lines(lines, name):
    """Separate Grok Build hook records from catalog-agent events."""
    records, catalog = [], []
    hook_lines = []
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            hook_lines.append(line)
            continue
        if isinstance(event, dict) and event.get("source") == "catalog-agent":
            catalog.append(event)
        else:
            hook_lines.append(line)
    records = list(parse_log(hook_lines, name))
    return records, catalog


def read_mixed(path):
    path = Path(path)
    if not path.exists():
        return [], []
    return split_lines(path.read_text().splitlines(), path.name)


def build(records, catalog_events=()):
    runs, approvals = adapt(records)
    for run in runs:
        assign_stage(run)
        attach_approval(run, approvals)
        analyze(run)
    catalog = trace_runs(dedupe_events(list(catalog_events)))
    for run in catalog:
        attach_approval(run, approvals)
        analyze(run)
    runs.extend(catalog)
    linked = link(runs)
    items = [rollup(item, members, approvals) for item, members in linked]
    members_by_item = {item.id: members for item, members in linked}
    by_id = {run.id: run for run in runs}
    for item in items:
        members = members_by_item[item.id]
        if members and all(run.source == "catalog-agent" for run in members):
            item.title = "Publish checked model cards"
        elif item.title == "Untitled work" and item.run_ids:
            item.title = readable_title(by_id[item.run_ids[0]])
    return runs, items


def build_lines(lines, name="traces.jsonl"):
    records, catalog = split_lines(lines, name)
    return build(records, catalog)


def sync(log_paths, store):
    records, catalog = [], []
    for path in log_paths:
        hooks, events = read_mixed(path)
        records.extend(hooks)
        catalog.extend(events)
    runs, items = build(fill_gaps(records), dedupe_events(catalog))
    store.replace_all(runs, items)
    return runs
