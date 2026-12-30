# A-Proof Fleet Architecture

Design for turning the A-Proof prototype into a control plane for many agents working across many applications. It builds on the current code: capture and analysis in `agent_trace/`, the dashboard in `web/`, and the hosted stack in `infra/`. The current rules are in [architecture.md](architecture.md).

**Status:** built locally on the Python server and dashboard. The public site is unchanged and still read-only. AWS stream, Lambda, and control-plane infrastructure from this design are not deployed.

## 1. Goals

The prototype shows applications, agent runs, evidence, and a UAT gate, all from synthetic data. Five gaps separate it from a system a team could rely on:

1. **Fleet view:** every agent across every app, with a live status of running, stuck, or failed.
2. **Alerting:** a person hears about it when an agent drifts or errors.
3. **Intervention:** a person can pause, roll back, or kill a run before it ships.
4. **Cost and audit:** token spend per agent, an approval log that cannot be edited, and UAT that gates a real deployment.
5. **Dependencies:** when one app's agent consumes another app's output.

## 2. Principles carried over

- **Capture fails open.** If A-Proof is down, agents keep working. Only an explicit control action can stop a run.
- **Raw events are the source of truth.** Derived views are rebuilt from them.
- **Fixed rules decide status.** A language model never decides whether a run is healthy, stuck, or approved.
- **Missing data is shown as unknown.**

One principle is new: **control actions fail closed.** A pause or kill that cannot be confirmed is reported as failed, never assumed.

## 3. Components

```mermaid
flowchart LR
  subgraph Developer machine
    H[Capture hooks] --> C[Collector]
    X[Control agent] -->|heartbeat, usage| C
    C -->|commands| X
  end
  C -->|events, signed| I[Ingest API]
  I --> K[(Event stream)]
  K --> P[Processor]
  P --> S[(Run state)]
  P --> E[(Evidence and artifacts)]
  P --> R[Rule engine]
  R --> A[Alert router]
  A --> N[Slack, email, PagerDuty]
  U[Dashboard] --> Q[Query API]
  Q --> S
  U -->|pause, rollback, kill, approve| W[Control API]
  W --> L[(Audit log)]
  W --> X
  W --> D[Deploy pipeline]
  D -->|deploy result| I
```

| Component | Job | Built on |
| --- | --- | --- |
| Collector | Batches hook events, adds sequence numbers, sends them, and buffers to disk when offline | New. Replaces the local JSONL append in `capture.py` for fleet mode |
| Control agent | Small local process that receives pause, resume, and kill commands and reports heartbeats and token usage | New |
| Ingest API | Authenticates collectors, validates events, writes them to the stream | New. API Gateway and Lambda |
| Event stream | Ordered, replayable event log per run | New. Kinesis Data Streams, or SQS FIFO for lower volume |
| Processor | Runs the existing adapter, stage, outcome, and linking rules on each event and updates run state | Existing `agent_trace/` modules, moved from full rebuilds to incremental updates |
| Run state | Current status of every run, app, and release | Existing DynamoDB table, with new item types |
| Evidence and artifacts | Diffs, test output, scan reports, demo recordings | New. S3, referenced from run state |
| Rule engine | Detects stuck runs, drift, budget breaches, and broken dependencies | New. Lambda on a schedule and on state changes |
| Alert router | Deduplicates, groups, and delivers alerts, and tracks acknowledgement | New. SNS plus Lambda |
| Control API | Accepts authenticated pause, resume, rollback, kill, and approval requests | New. Separate from the read-only query API |
| Audit log | Append-only record of every control action and approval | New. DynamoDB with writes only, plus S3 Object Lock for export |
| Deploy pipeline | Promotes a release to production only with a valid approval | Existing CI/CD, called by the Control API |
| Dashboard | Fleet view, alerts, controls, cost, audit, and dependency map | Existing `web/`, extended |

## 4. How it connects to the existing stack

- **Capture.** `capture.py` keeps its hook list and its fail-open behavior. In fleet mode it writes to a local buffer that the collector drains, instead of only to `.data/events.jsonl`.
- **Analysis.** `adapter.py`, `lifecycle.py`, `analyze.py`, `linking.py`, and `rollup.py` stay the rules engine. The processor calls them per run when new events arrive, instead of rebuilding everything as `pipeline.py` does today.
- **Storage.** `TraceStore` gains a second implementation for run state. The prototype's `web/data.js` and `web/traces.js` become fixtures for the dashboard's tests.
- **API.** The read-only routes in `api.py` stay. New routes are added for the fleet, alerts, costs, audit, and dependencies. Control routes live in a separate API that requires sign-in.
- **Hosting.** `infra/main.tf` gains the stream, the processor and rule Lambdas, the control API, the audit table, the artifact bucket, and alert topics. The public demo stays read-only and keeps showing reviewed data.

## 5. Gap 1: fleet view

**Core decision:** a run's status comes from its event timing, judged by fixed rules, and "stuck" is a separate status from "running".

A run is:
- **Running** if an event arrived within its expected interval.
- **Stuck** if it is open and no event has arrived for longer than the stuck threshold, or a heartbeat stopped, or it repeats the same failing step past a retry limit.
- **Failed** if the agent errored, the last test failed, or a person killed it.
- **Done** if it stopped normally.

Thresholds are set per agent role, because a performance run is quiet for longer than a coding run. The fleet view lists every open run across all apps, with app, ticket, role, status, current step, time in status, and spend so far. Filters cover app, status, and role.

## 6. Gap 2: alerting

**Core decision:** alerts come from the same rules that set status, so the dashboard and the alert never disagree.

Alert conditions:
- A run becomes stuck or failed.
- **Drift:** a run edits files outside the paths its task allows, runs commands outside an allowlist, retries the same step past the limit, or spends past its budget.
- A release's evidence fails after it reached staging.
- A dependency breaks (section 9).

Each alert has a severity, the run and app, the rule that fired, and a link to the trace. The router groups repeats of the same alert, sends critical alerts to an on-call channel, and records who acknowledged each one and when. An alert closes when the condition clears or a person resolves it.

## 7. Gap 3: intervention

**Core decision:** A-Proof sends control commands to a control agent on the machine running the agent, and every command is confirmed, authorized, and audited.

| Action | What happens |
| --- | --- |
| Pause | The control agent holds the run before its next tool call. Capture continues. |
| Resume | The run continues from where it paused. |
| Kill | The run is stopped and marked failed by intervention. Its branch is left untouched. |
| Roll back | The release returns to its previous version in the affected environment, through the deploy pipeline. Code changes on a branch are reverted by a new commit, never by rewriting history. |

Controls:
- Only signed-in users with the right role can act. Kill and rollback need a release manager role.
- Every command carries an id, so a repeated request acts once.
- The dashboard shows a command as pending until the control agent confirms it, and as failed if it is not confirmed within a timeout.
- Pause and kill work only while the control agent is connected. Otherwise the dashboard says the run cannot be reached.

## 8. Gap 4: cost and audit

**Core decision:** approvals are server-side records in an append-only log, and the deploy pipeline refuses to promote to production without a valid approval for that exact release version.

**Cost.** Token usage is reported per model call by the control agent or the agent platform, where available. Spend is computed from a price table with effective dates, so past costs do not change when prices change. The dashboard shows spend per run, agent, app, and release, against budgets. Runs with no usage data show cost as unknown.

**Audit.** Every control action, UAT decision, and deployment writes an audit entry with who, what, when, the release version, the evidence snapshot, and the hash of the previous entry. Entries are never updated or deleted. Exports go to S3 with Object Lock.

**UAT gating deployment.**
1. A release reaches staging and all required evidence passes.
2. The reviewer watches the recorded demo, completes the acceptance criteria, and signs off while signed in.
3. The Control API writes the approval, tied to the release version and the evidence snapshot.
4. The deploy pipeline checks for that approval before promoting to production.
5. Any new commit to the release invalidates the approval.

This replaces the prototype's browser-local sign-off in `web/app.js`.

## 9. Gap 5: dependency awareness

**Core decision:** dependencies are recorded from evidence, not declared by hand: a run that reads or installs another app's published output creates a dependency edge.

Sources of edges:
- A run reads or installs a package, API schema, or artifact that another app publishes, matched by package name or artifact path.
- A release consumes a specific version of another app's release.

The dependency map shows apps as nodes and edges as consumption. When an upstream release fails its checks or is rolled back, every downstream app with an open release that consumed it gets an alert. A downstream release cannot pass UAT while a dependency it consumed is failing.

## 10. Data model changes

New or changed records. Existing `Run`, `Step`, `WorkItem`, and `Approval` stay.

| Record | Key fields |
| --- | --- |
| App | id, name, kind, owners, repositories, published artifacts |
| FleetRun | run id, app id, release id, role, status (running, stuck, failed, done, paused, killed), status since, last event at, current step, stuck reason |
| Heartbeat | run id, at, control agent id |
| Usage | run id, step, model, input tokens, output tokens, cost, price table version |
| Alert | id, rule, severity, run or release, opened at, acknowledged by, resolved at |
| Command | id, run id, action, requested by, requested at, confirmed at, result |
| Release | id, app id, version, environments, evidence snapshot hash, approval id |
| AuditEntry | sequence, previous hash, actor, action, target, at, details |
| Dependency | consumer app, provider app, artifact, version, first seen, run id |

## 11. API endpoints

Read routes, extending the current read-only API:

| Route | Returns |
| --- | --- |
| `GET /api/fleet` | Open runs across apps, with status and filters |
| `GET /api/apps/{id}/runs` | Runs for one app |
| `GET /api/alerts` | Open and recent alerts |
| `GET /api/costs?group=app` | Spend grouped by app, agent, run, or release |
| `GET /api/audit?release={id}` | Audit entries for a release |
| `GET /api/dependencies` | Apps and dependency edges |

Write routes, on the separate control API and requiring sign-in:

| Route | Action |
| --- | --- |
| `POST /api/ingest` | Collector submits a batch of events |
| `POST /api/runs/{id}/commands` | Pause, resume, or kill a run |
| `POST /api/releases/{id}/rollback` | Roll back a release |
| `POST /api/releases/{id}/uat` | Record criteria results and the sign-off decision |
| `POST /api/alerts/{id}/ack` | Acknowledge an alert |

## 12. Phased build order

1. **Real data in the dashboard.** Show the recorded SHOP-201 run as an app in the new dashboard, using the existing pipeline. No new infrastructure.
2. **Fleet view and stuck detection.** Add the collector, ingest, stream, and incremental processor. Status rules and the fleet page. Still read-only.
3. **Alerting.** Rule engine and alert router, with acknowledgement.
4. **Cost.** Usage capture, price table, and spend views.
5. **Audit and UAT-gated deployment.** Sign-in, append-only audit log, and a deploy pipeline check. Replaces browser-local sign-off.
6. **Intervention.** Control agent, pause, resume, kill, and rollback, with confirmation and timeouts.
7. **Dependencies.** Edge detection, the dependency map, and downstream alerts.

Each phase ships behind the existing read-only demo, and the public site keeps showing reviewed data only.

## 13. Open questions

- Which agent platforms must the control agent support first, and do they expose pause and token usage?
- Who may approve production releases, and is one approver enough?
- How long are raw events, recordings, and audit exports kept?
- Should the fleet view cover agents running in CI as well as on developer machines?
- What stuck thresholds fit each agent role? These need measurement on real runs.
