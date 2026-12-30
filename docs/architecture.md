# Agentic SDLC Visualization: MVP Architecture

Companion to `scope.md`.

## 1. Summary

A local Python app. Hooks record what coding agents and their subagents do. The app turns those events into agent runs, groups runs into work items, and shows them across lifecycle stages. No language model makes any decision.

```mermaid
flowchart LR
  A[Agent and subagent hooks] --> B[Capture]
  B --> C[(Raw event log)]
  G[GitHub acceptance] --> C
  C --> D[Adapter]
  D --> E[Stage rules]
  E --> F[Run outcome rules]
  F --> H[Linking]
  H --> I[Work item rollup]
  I --> J[(SQLite)]
  J --> K[Local API]
  K --> L[Viewer]
```

## 2. Key decisions

| Decision | Choice | Reason |
| --- | --- | --- |
| Source | Grok Build hooks | Installed locally. Saved transcripts lack timestamps and tool results. |
| Stack | Python standard library, SQLite, plain JavaScript | Nothing to install. |
| Source of truth | Append-only JSONL | The database is rebuilt on refresh, so new rules apply to old runs. |
| Decisions | Fixed rules | Repeatable and testable. |
| Storage access | `TraceStore` interface | DynamoDB replaces SQLite in the [hosted demo](aws.md). |

## 3. Capture

Hooks: `beforeSubmitPrompt`, `postToolUse`, `postToolUseFailure`, `afterFileEdit`, `afterShellExecution`, `subagentStart`, `subagentStop`, `stop`. Capture always fails open. Email addresses, transcript paths, and the contents of files read are dropped.

## 4. Adapter

- One run is one prompt until `stop`. Events are grouped by conversation order, because recorded tool events carried a different `generation_id` from their prompt.
- Two hook events for one shell command are merged by `tool_use_id`.
- `subagentStart` opens a child run. Tool events join it when their `conversation_id` equals the `subagent_id`.
- `subagentStop` has no documented id, so it is matched to an open child with the same parent, type, and task. If no edits were captured, its `modified_files` become edit steps without diffs.
- In a live run, neither subagent hook fired. Tool events carried `agent_id` and `parent_agent_id` instead. `transcripts.py` finds that subagent's local transcript and inserts the missing start and stop events, marked `filled_from: transcript`. It keeps only the task, the final reply, and the end status. Without a transcript, the child is still linked through `parent_agent_id`.

## 5. Stage rules (`lifecycle.py`)

The first match wins, and the evidence is stored on the run.

1. The agent's type names a role, such as `qa-agent` or `security-review`.
2. Every edited file belongs to one stage, such as `docs/design/` or `CHANGELOG.md`.
3. Other edits mean Build. Running tests with no edits means Test.
4. The opening words of the task, such as "Review" or "Deploy".
5. Otherwise Unknown.

To add a stage, add an entry to `STAGES`.

## 6. Run outcome (`analyze.py`)

1. No stop event: Running.
2. Agent error or last test failed: Failed.
3. Aborted: Unverified.
4. Requirements, Design, Review, Release: Succeeded, because tests do not apply.
5. Build, Test, Unknown: Succeeded only if the last test passed and no edit followed. Otherwise Unverified.

The test runner's summary outranks the exit code. The failure point is the first failed test after the last pass.

## 7. Linking (`linking.py`)

Runs are processed oldest first.

1. Same ticket id (`ABC-123`) in the prompt, task title, or branch. A run with a new ticket id starts a new work item. A parent with no ticket id takes the one from its first subagent that has one.
2. Otherwise, the work item of the run that started this subagent.
3. Otherwise, the same branch in the same repo, ignoring shared branches like `main`.
4. Otherwise, a new work item.

## 8. Work item status (`rollup.py`)

Each stage shows its latest run. A parent that only delegated is shown as Coordinator and left out of the stages. Moving back to an earlier stage right after a failure is rework.

Status, in order: Blocked if the latest run failed; In progress if a run is active; Blocked if an unresolved failure remains, unless rework just happened; Accepted if there is an approval; Released if the final stage succeeded; Needs attention if a stage is unverified; otherwise In progress.

Time to acceptance runs from the first run's start to the first approval on any of the item's branches.

## 9. API

`GET /api/items`, `/api/items/{id}`, `/api/runs`, `/api/runs/{id}`. Read-only. The local server is bound to `127.0.0.1`.

## 10. Privacy

Raw logs stay in the git-ignored `.data/` folder. Common secrets are masked before display, and the viewer renders all content as text.
