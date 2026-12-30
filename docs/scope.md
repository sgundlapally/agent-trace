# Agentic SDLC Visualization: MVP Scope

## 1. Pitch

The MVP follows one requirement through the AI agents that work on it, from requirements to release, and shows whether the work succeeded and where it got stuck.

The MVP is a developer-facing demo. The long-term direction is AgentOps, including audit trails for regulated engineering teams.

## 2. In scope

- **Work items:** one requirement followed across several agent runs.
- **Six stages:** Requirements, Design, Build, Test, Review, Release. Stages are defined in one list so more can be added.
- **Lifecycle views:** a board of work items across stages, and a page per work item with handoffs, rework, and retries.
- **Per-agent trace:** what each agent was asked, read, changed, and tested.
- **Five-second answer:** the top of each work item shows its status and, when blocked, the stage and agent responsible.
- **Automatic capture:** Grok Build hooks, including subagent activity. Acceptance comes from GitHub pull requests.
- **Missing data:** anything the source did not record is shown as unknown.

## 3. Out of scope

- Replacing Jira, Rally, or any part of the SDLC toolchain
- Manual entry or manual logging
- More than one agent platform
- Jira, CI, or deployment integrations
- Team collaboration, comments, and sharing
- Authentication, multi-tenancy, and hosting for real teams (an optional public demo is described in `aws.md`)
- Alerting and compliance reports

## 4. Core data model

| Record | Contents |
| --- | --- |
| Work item | Ticket id, title, status, stage summaries, handoffs, acceptance |
| Agent run | Agent role, stage and its evidence, parent run, why it was linked, input, start and end, outcome |
| Step | Tool call, file read, diff, or test result, with attempt number and source reference |
| Approval | Reviewer, decision, time, and source |

## 5. User flow

1. The developer installs capture in a repository.
2. Agents work as usual. A ticket id in the prompt or branch helps group their runs.
3. The board shows each work item across the stages.
4. The developer opens a work item, then an agent, then a single step.

## 6. Success metric

**Time from the first agent's start to human-accepted outcome**, shown on the work item.

To check the five-second goal, show sample work items to a few developers and confirm they can name the status and the blocked stage.

## 7. Open questions and assumptions

1. Do teams put ticket ids in prompts or branch names often enough?
2. Do live subagent hooks provide enough detail for a useful trace? Partly answered: in one live run the hooks gave tool activity and the parent link, and the task and ending came from local transcripts.
3. What should count as success for requirements, design, and review work?
4. Which signal counts as acceptance when there is no pull request?
5. Who feels this pain most: developers, tech leads, or engineering managers?

## 8. What this is not

The MVP is not a project tracker, an agent orchestrator, a test runner, or a full AgentOps platform. It does not assign work, change code, or ask anyone to log activity. It observes agent work and explains it. Work stays in the tools teams already use.
