"""Lifecycle stages and the rules that place a run in one.

To add or rename a stage, edit STAGES. The viewer draws whatever is listed here.
"""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Stage:
    id: str
    label: str
    role: str
    needs_tests: bool  # True: only passing tests count as success
    agent_words: str  # matched against the agent's type, e.g. "qa-agent"
    files: str = ""  # matched against files the run edited
    task_words: str = ""  # matched against the start of the task


STAGES = [
    Stage("requirements", "Requirements", "Requirements agent", False,
          r"requirements?|product|analyst|pm",
          r"(^|/)(requirements?|prd|specs?)([/_.-]|$)",
          r"(write|draft|gather|clarify|define)\b.{0,30}\b(requirements?|prd|user stor(y|ies)|acceptance criteria)"),
    Stage("design", "Design", "Design agent", False,
          r"design(er)?|architect(ure)?|planner",
          r"(^|/)(design|architecture|adr)s?([/_.-]|$)",
          r"(design|architect|plan)\b"),
    Stage("build", "Build", "Coding agent", True,
          r"cod(er|ing)|build(er)?|implement(er|ation)?|developer"),
    Stage("test", "Test", "Test agent", True,
          r"test(s|er|ing)?|qa",
          r"(^|/)(tests?/|test_[^/]*$|[^/]*[._](test|spec)\.\w+$)",
          r"(test|verify|run (the )?tests?)\b"),
    Stage("review", "Review", "Review agent", False,
          r"review(er)?|bugbot|audit(or)?",
          r"(^|/)reviews?([/_.-]|$)",
          r"(review|audit)\b"),
    Stage("release", "Release", "Release agent", False,
          r"release|deploy(er|ment)?",
          r"(^|/)(changelog|release[-_ ]?notes)[^/]*$",
          r"(release|deploy|publish)\b"),
]
BY_ID = {s.id: s for s in STAGES}
ORDER = {s.id: i for i, s in enumerate(STAGES)}


def label(stage):
    return BY_ID[stage].label if stage in BY_ID else "Unknown"


def needs_tests(stage):
    return BY_ID[stage].needs_tests if stage in BY_ID else True


def _task_start(text):
    # Drop a leading ticket id such as "SHOP-12:" or "[SHOP-12]".
    text = re.sub(r"^\W*([A-Za-z][A-Za-z0-9]+-\d+\W*)?(please\s+)?", "", text or "", flags=re.I)
    return text[:80].lower()


def infer_stage(run):
    """Return (stage, reason). The first rule that matches wins."""
    # 1. The agent's type names its job.
    words = re.split(r"[^a-z]+", (run.agent_type or "").lower())
    for stage in STAGES:
        if any(re.fullmatch(stage.agent_words, w) for w in words if w):
            return stage.id, f"Agent type is '{run.agent_type}'"

    # 2. Every file it edited belongs to the same stage.
    edited = [s.target.lower() for s in run.steps if s.kind == "edit" and s.status == "ok"]
    for stage in STAGES:
        if edited and stage.files and all(re.search(stage.files, f) for f in edited):
            return stage.id, f"Edited {edited[0]}"

    # 3. What it did.
    if edited:
        return "build", "Edited source files"
    if any(s.kind == "test" for s in run.steps):
        return "test", "Ran tests without editing files"

    # 4. What it was asked to do.
    task = _task_start(run.title or run.prompt)
    for stage in STAGES:
        if stage.task_words and re.match(stage.task_words, task):
            return stage.id, f"Task begins '{task.splitlines()[0][:30].strip()}'"

    return "unknown", "No clear evidence of a stage"


def assign_stage(run):
    run.stage, run.stage_reason = infer_stage(run)
    if run.stage in BY_ID:
        run.agent = BY_ID[run.stage].role
    return run
