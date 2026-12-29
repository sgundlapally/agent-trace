"""Connects the stages: raw log -> adapter -> analyzer -> linker -> store."""

from pathlib import Path

from .adapter import adapt, read_log
from .analyze import analyze, attach_approval
from .lifecycle import assign_stage
from .linking import link
from .rollup import rollup
from .transcripts import fill_gaps


def build(records):
    runs, approvals = adapt(records)
    for run in runs:
        assign_stage(run)
        attach_approval(run, approvals)
        analyze(run)
    items = [rollup(item, members, approvals) for item, members in link(runs)]
    return runs, items


def sync(log_paths, store):
    records = [item for path in log_paths if Path(path).exists() for item in read_log(path)]
    runs, items = build(fill_gaps(records))
    store.replace_all(runs, items)
    return runs
