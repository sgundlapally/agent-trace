"""The common data model.

Every agent source is converted into these shapes. The analyzer, storage, and
viewer only know these shapes, so they never depend on one vendor's format.
None means "the source did not tell us" and is shown as "unknown".
"""

from dataclasses import dataclass, field


@dataclass
class Step:
    seq: int
    kind: str  # read | edit | command | test | other
    target: str
    status: str  # ok | failed | unknown
    at: str
    duration_ms: float | None = None
    detail: dict = field(default_factory=dict)
    source_ref: str = ""  # where this came from in the raw log
    attempt: int = 1


@dataclass
class Approval:
    reviewer: str | None
    decision: str  # approved | merged
    at: str
    source: str
    source_ref: str = ""


@dataclass
class Run:
    id: str
    source: str
    session_id: str
    repo: str
    branch: str | None
    base_commit: str | None
    prompt: str | None
    started_at: str
    ended_at: str | None = None
    stop_status: str | None = None  # completed | aborted | error
    steps: list[Step] = field(default_factory=list)
    approval: Approval | None = None
    # Filled in by the analyzer.
    outcome: str = "running"
    reason: str = ""
    failure_seq: int | None = None
    time_to_accept_s: float | None = None
    # Who did the work.
    agent: str = "Main agent"
    agent_type: str | None = None
    title: str | None = None
    summary: str | None = None  # the agent's own closing summary, if captured
    parent_id: str | None = None  # the run that started this subagent
    # Filled in by lifecycle.py and linking.py.
    stage: str = "unknown"
    stage_reason: str = ""
    work_item_id: str | None = None
    link_reason: str = ""
    rework: bool = False


@dataclass
class StageCell:
    """One lifecycle stage of one work item."""
    stage: str
    label: str
    status: str = "pending"  # pending | running | done | failed | unverified
    agents: list[str] = field(default_factory=list)
    run_ids: list[str] = field(default_factory=list)


@dataclass
class Handoff:
    from_run: str
    to_run: str
    kind: str  # handoff | delegated | rework | retry


@dataclass
class WorkItem:
    """One requirement, followed across every agent run that touched it."""
    id: str
    key: str | None  # ticket id such as SHOP-12
    title: str
    repo: str
    started_at: str
    run_ids: list[str] = field(default_factory=list)
    stages: list[StageCell] = field(default_factory=list)
    handoffs: list[Handoff] = field(default_factory=list)
    status: str = "in_progress"  # accepted | released | blocked | in_progress | needs_attention
    reason: str = ""
    focus_run_id: str | None = None
    approval: Approval | None = None
    time_to_accept_s: float | None = None
