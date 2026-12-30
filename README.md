# A-Proof

Follow a requirement through the AI agents that work on it, from requirements to release. See whether the work succeeded, where it got stuck, and what each agent did.

**Live demo:** [relay.saigundlapally.com](https://relay.saigundlapally.com). The home page is a prototype of a multi-application dashboard built with synthetic data: applications, agent contributions, test and scan evidence, environment promotions, and a human approval gate before production. The real recorded run, in which four agents took one ticket through requirements, build, test, and review, is at [relay.saigundlapally.com/trace.html](https://relay.saigundlapally.com/trace.html).

![A-Proof showing work items across lifecycle stages](docs/screenshot.png)

Read the [scope](docs/scope.md), [architecture](docs/architecture.md), [fleet architecture](docs/fleet-architecture.md), and [design notes](docs/design-notes.md).

## Try the demo

Requires Python 3.11 or later (tested on 3.14). Nothing else to install. The Python that ships with macOS is too old.

```bash
python3 -m agent_trace serve --demo
```

Open http://127.0.0.1:8765 for the local dashboard. It shows the prototype applications, the recorded SHOP-201 run, and the fleet views: status, alerts, cost, audit, controls, and dependencies. Sign in as a reviewer or release manager to acknowledge alerts, pause a reachable run, or record UAT. The recorded demo runs are also at http://127.0.0.1:8765/trace.html.

## Record your own runs

```bash
python3 -m agent_trace install /path/to/a/repo
```

Open that repo in Grok Build and give the agent a task. Include a ticket id such as `APP-12` in the prompt to group related runs. Then:

```bash
python3 -m agent_trace github   # optional: look up pull request acceptance
python3 -m agent_trace serve
```

Set `GITHUB_TOKEN` to a read-only token for private repos. Stop recording with `python3 -m agent_trace uninstall /path/to/a/repo`.

`sample_project/` has a small bug you can ask an agent to fix. Have the agent run `unittest` or `pytest` so a Build run can be marked as succeeded.

## Host a demo on AWS

An optional hosted version uses S3, Lambda, DynamoDB, API Gateway, and CloudFront, defined in Terraform. It has been tested locally and not yet deployed. See [docs/aws.md](docs/aws.md).

## How it works

| Part | File | Job |
| --- | --- | --- |
| Capture | `agent_trace/capture.py` | Hook that appends agent events to a log |
| Fill gaps | `agent_trace/transcripts.py` | Reads a subagent's task and ending from its transcript |
| Adapt | `agent_trace/adapter.py` | Converts Grok Build events to the common model |
| Stage | `agent_trace/lifecycle.py` | Places each run in a lifecycle stage |
| Analyze | `agent_trace/analyze.py` | Decides each run's outcome |
| Link | `agent_trace/linking.py` | Groups runs into work items |
| Roll up | `agent_trace/rollup.py` | Decides work item status and handoffs |
| Store | `agent_trace/store.py` | Saves results in SQLite behind an interface |
| Serve | `agent_trace/api.py`, `agent_trace/server.py`, `web/` | API routes, local server, and viewer |
| Host | `agent_trace/cloud.py`, `dynamo_store.py`, `publish.py`, `infra/` | Optional AWS deployment |

Run the tests with `python3 -m unittest discover -s tests`. See `docs/architecture.md` for the rules.

## Limits

- One agent platform (Grok Build) and two test runners (`unittest`, `pytest`).
- Only runs after installation are recorded.
- Subagent capture has been checked on one live run with four subagents (`fixtures/recorded-multi-agent.jsonl`). The subagent start and stop hooks did not fire there, so each subagent's task, final reply, and ending are read from Grok Build's local transcript files. That format is undocumented and may change.
- A subagent that makes no tool calls is not recorded.
- Stage detection uses simple patterns and can be wrong. Each trace shows the evidence used.
- For requirements, design, review, and release, "succeeded" only means the agent finished.
- Ticket ids must be uppercase, like `APP-12`. Without a ticket id, a parent agent, or a shared feature branch, each run becomes its own work item.
- Handoffs are inferred from the order of runs.
- Acceptance is matched by branch, so work on a branch shares that pull request's acceptance.
- The GitHub lookup is tested with simulated responses only.
- The raw log in `.data/` holds unmasked prompts and code. Masking in the viewer is best effort.
