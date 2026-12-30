# Design notes

Why Relay works the way it does. The exact rules are in [architecture.md](architecture.md).

The design for running many agents across many applications, covering the fleet view, alerting, intervention, cost and audit, and dependencies, is in [fleet-architecture.md](fleet-architecture.md). That control plane now runs locally. The public site is unchanged.

## From one agent run to a work item

The first version showed a single coding session. It worked, but viewers couldn't see the lifecycle in it. The unit of the product changed from an **agent run** to a **work item**: one requirement followed across every agent that touched it.

## Capture

- **Hooks** record each action as it happens, with timestamps and tool results.
- **Failing open** keeps the developer's agent working if recording breaks. The cost is a possible gap in the trace.
- **Dropping data early** keeps email addresses and the contents of files read out of the log.

## A vendor-neutral model

An adapter translates Grok Build events into `Run` and `Step` records. Everything after the adapter works on those records, so supporting another coding agent mainly means writing another adapter.

## Rules for decisions

- Fixed rules make each verdict repeatable, testable, and free to compute.
- **Unverified** covers runs without enough evidence, so a run that merely ended isn't reported as a success.
- The test runner's printed summary outranks the exit code. During recording, `unittest; another_command` exited with code 0 even though a test had failed.
- Each trace shows the evidence used to choose its stage. With no evidence, the stage stays Unknown.

## Storage

The raw log is the source of truth, and the database is rebuilt from it. When a rule changes, earlier runs get the new verdict. Rebuilding everything suits a local tool. At larger volumes, only new events would be processed. Storage sits behind a `TraceStore` interface, which let the [hosted demo](aws.md) use DynamoDB without changing the rules.

## The metric

Time to acceptance runs from the first agent run to human acceptance. GitHub doesn't let authors approve their own pull requests, so merge time is the fallback, and the trace says which signal was used. The metric includes waiting time, such as a reviewer being away overnight.

## What real data changed

- One shell command fires two hooks, which are merged into one step.
- Recorded tool events carried a different `generation_id` from their prompt, so events are grouped by conversation order.
- The first live multi-agent run appeared as five unrelated, untitled items that never finished. The demo followed the hook documentation, and the documented subagent start and stop events did not arrive.

For that last problem, each tool event still named the subagent and its parent, and the subagent's local transcript held its task, final reply, and ending. A small step before the adapter (`agent_trace/transcripts.py`) turns that data into the missing events, which left the later rules almost unchanged. The recording is now a regression test in `fixtures/recorded-multi-agent.jsonl`.

The tradeoff is that the transcript format is undocumented. If it changes, subagents stay linked to their parent but lose their task and ending.

## Known weak spots

- For requirements, design, review, and release, "succeeded" only means the agent finished. It says nothing about quality.
- Stage detection uses simple patterns, and its accuracy hasn't been measured on a broad set of runs.
