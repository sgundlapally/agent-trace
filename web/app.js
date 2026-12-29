// The viewer only displays decisions made by the Python rules.
// Routes: #  (all work items)   #item/<id>   #item/<id>/<runId>
const app = document.getElementById("app");
const OUTCOME = { succeeded: "✓ Succeeded", failed: "✕ Failed", unverified: "? Unverified", running: "… Running" };
const STATUS = { accepted: "✓ Accepted", released: "✓ Released", blocked: "✕ Blocked",
  in_progress: "… In progress", needs_attention: "? Needs attention" };
const CELL = { done: "✓ Done", failed: "✕ Failed", running: "… Running", unverified: "? Unverified", pending: "– Not started" };
const HANDOFF = { handoff: "↓ Handed off", delegated: "↓ Delegated", retry: "↻ Retried", rework: "↩ Sent back for rework" };
const KIND = { read: "Read", edit: "Edited", command: "Ran", test: "Tested", other: "Tool" };

// Text is always inserted as text, never as HTML, because traces hold untrusted content.
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") node.className = v;
    else if (k === "onclick") node.addEventListener("click", v);
    else node.setAttribute(k, v);
  }
  node.append(...children.filter((c) => c != null));
  return node;
}

async function api(path) {
  const res = await fetch(path);
  if (!res.ok) throw new Error(res.status === 404 ? "That item was not found." : "Could not load traces.");
  return res.json();
}

function duration(seconds) {
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return `${s}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m ${s % 60}s`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`;
  return `${Math.floor(s / 86400)}d ${Math.floor((s % 86400) / 3600)}h`;
}
const between = (a, b) => (new Date(b) - new Date(a)) / 1000;
// The list shows the first line. The trace panel shows the full prompt.
const promptOf = (run) => (run.title || run.prompt || "").trim().split("\n")[0] || "Prompt unknown";
const itemName = (item) => (item.key ? `${item.key} · ${item.title}` : item.title);
const link = (item, runId) => `#item/${item.id}${runId ? "/" + runId : ""}`;

function stateOf(step) {
  if (step.kind === "test") return { ok: "Passed", failed: "Failed" }[step.status] || "Unknown";
  return { ok: "OK", failed: "Failed" }[step.status] || "Unknown";
}

function cellBody(cell) {
  return [el("span", { class: "cell-status" }, CELL[cell.status]),
    ...cell.agents.map((a) => el("span", { class: "cell-agent" }, a)),
    cell.run_ids.length > 1 ? el("span", { class: "cell-agent" }, `${cell.run_ids.length} runs`) : null];
}

// ---------- Home: one row per work item ----------
function showHome(items) {
  if (!items.length) {
    app.replaceChildren(el("h1", {}, "No work items yet"),
      el("p", {}, "Install capture in a repo, then give your coding agent a task there."),
      el("pre", {}, "python3 -m agent_trace install /path/to/repo\npython3 -m agent_trace serve --demo"));
    return;
  }
  const columns = [];
  for (const item of items) for (const c of item.stages) if (!columns.some((x) => x.stage === c.stage)) columns.push(c);

  const head = el("tr", {}, el("th", { scope: "col" }, "Work item"), ...columns.map((c) => el("th", { scope: "col" }, c.label)));
  const rows = items.map((item) => el("tr", {},
    el("th", { scope: "row" }, el("a", { href: link(item) }, itemName(item)),
      el("div", {}, el("span", { class: `badge ${item.status}` }, STATUS[item.status])),
      el("div", { class: "muted" }, item.time_to_accept_s != null ? `Accepted in ${duration(item.time_to_accept_s)}` : item.reason)),
    ...columns.map((col) => {
      const cell = item.stages.find((c) => c.stage === col.stage);
      if (!cell) return el("td", {});
      const last = cell.run_ids[cell.run_ids.length - 1];
      return el("td", {}, last ? el("a", { class: `cell ${cell.status}`, href: link(item, last) }, ...cellBody(cell))
        : el("div", { class: "cell pending" }, ...cellBody(cell)));
    })));
  app.replaceChildren(el("h1", {}, "Work items across the lifecycle"),
    el("p", { class: "muted" }, "Each row follows one requirement through the agents that worked on it."),
    el("div", { class: "scroll" }, el("table", { class: "board" }, el("thead", {}, head), el("tbody", {}, ...rows))));
}

// ---------- Work item ----------
function showItem(item, selected) {
  const byId = Object.fromEntries(item.runs.map((r) => [r.id, r]));
  const focus = byId[item.focus_run_id];
  const accepted = item.approval
    ? [el("b", {}, duration(item.time_to_accept_s)), "from start to acceptance",
       el("div", { class: "muted" }, `${item.approval.decision} by ${item.approval.reviewer || "unknown"} (${item.approval.source})`)]
    : [el("b", {}, "Not accepted"), el("span", { class: "muted" }, `${duration(between(item.started_at, new Date()))} since start`)];

  const banner = el("section", { class: `banner ${item.status}` },
    el("div", {}, el("strong", {}, STATUS[item.status]), item.reason,
      focus && item.status === "blocked" ? el("div", {}, el("a", { class: "jump", href: link(item, focus.id),
        onclick: () => setTimeout(() => document.getElementById("trace").scrollIntoView(), 100) }, `Show where it went wrong: ${focus.agent}`)) : null),
    el("div", { class: "metric" }, ...accepted));

  const current = byId[selected];
  const strip = el("ol", { class: "strip", "aria-label": "Lifecycle stages" }, ...item.stages.map((cell) => {
    const body = [el("span", { class: "cell-label" }, cell.label), ...cellBody(cell)];
    const last = cell.run_ids[cell.run_ids.length - 1];
    const on = current && current.stage === cell.stage && cell.run_ids.includes(current.id);
    return el("li", {}, last ? el("a", { class: `cell ${cell.status}${on ? " on" : ""}`, href: link(item, last) }, ...body)
      : el("div", { class: "cell pending" }, ...body));
  }));

  const stageName = (id) => (item.stages.find((c) => c.stage === id) || { label: "Coordination" }).label;
  const incoming = Object.fromEntries(item.handoffs.map((h) => [h.to_run, h]));
  const flow = el("ol", { class: "flow" });
  for (const run of item.runs) {
    const h = incoming[run.id];
    if (h) flow.append(el("li", { class: `handoff ${h.kind}` }, `${HANDOFF[h.kind]}: ${byId[h.from_run].agent} → ${run.agent}`));
    const coordinator = run.agent === "Coordinator" && run.outcome !== "failed";
    const notes = [stageName(run.stage), run.ended_at ? duration(between(run.started_at, run.ended_at)) : "running"];
    if (coordinator) notes.splice(0, 2, run.ended_at ? notes[1] : "No end recorded");
    if (run.attempts > 1) notes.push(`${run.attempts} attempts`);
    flow.append(el("li", {}, el("a", { class: `agent-run ${coordinator ? "pending" : run.outcome}${run.id === selected ? " on" : ""}`, href: link(item, run.id) },
      el("span", { class: "agent-name" }, run.agent),
      el("span", {}, coordinator ? "Coordinated the other agents" : promptOf(run), el("span", { class: "muted block" }, notes.join(" · "))),
      el("span", { class: "state" }, coordinator ? "" : OUTCOME[run.outcome]))));
  }

  app.replaceChildren(el("a", { href: "#" }, "← All work items"), el("h1", {}, itemName(item)), banner, strip,
    el("h2", {}, "Agent handoffs"), flow, el("section", { id: "trace" }));
}

// ---------- One agent's trace ----------
function showDetail(panel, step) {
  const d = step.detail;
  const parts = [el("h3", {}, `Step ${step.seq}: ${KIND[step.kind]}`), el("div", {}, step.target),
    el("p", { class: "muted" }, [stateOf(step), d.summary,
      step.duration_ms != null ? `${Math.round(step.duration_ms)} ms` : null,
      `source ${step.source_ref}`].filter(Boolean).join(" · "))];
  if (d.diff) {
    parts.push(el("div", { class: "muted" }, `${d.added} added, ${d.removed} removed`));
    parts.push(el("pre", {}, ...d.diff.split("\n").map((line) =>
      line[0] === "+" ? el("span", { class: "add" }, line)
        : line[0] === "-" ? el("span", { class: "del" }, line) : el("span", { class: "ctx" }, line || " "))));
  } else if (d.output || d.error) {
    parts.push(el("pre", {}, d.output || d.error));
  } else {
    parts.push(el("p", { class: "muted" }, d.note || (step.kind === "read" ? "Only the file path is recorded for reads." : "No further detail recorded.")));
  }
  panel.replaceChildren(...parts);
}

function showTrace(run) {
  const panel = el("section", { class: "detail", "aria-label": "Step detail" });
  const buttons = new Map();
  const select = (step) => {
    for (const [seq, b] of buttons) b.setAttribute("aria-pressed", String(seq === step.seq));
    showDetail(panel, step);
  };
  const failure = run.steps.find((s) => s.seq === run.failure_seq);
  const timeline = el("section", { "aria-label": "Timeline" });
  let list, attempt;
  for (const step of run.steps) {
    if (step.attempt !== attempt) {
      attempt = step.attempt;
      list = el("ol", { class: "steps" });
      timeline.append(el("h3", {}, attempt === 1 ? "Attempt 1" : `Attempt ${attempt} (retry)`), list);
    }
    const button = el("button", { class: `step ${step.status}`, type: "button", "aria-pressed": "false", onclick: () => select(step) },
      el("span", { class: "muted" }, String(step.seq)), el("span", {}, KIND[step.kind]),
      el("span", { class: "target" }, step.target), el("span", { class: "state" }, stateOf(step)),
      step === failure ? el("span", { class: "flag" }, "First unrecovered failure") : null);
    buttons.set(step.seq, button);
    list.append(el("li", {}, button));
  }
  if (!run.steps.length) timeline.append(el("p", { class: "muted" }, "No individual steps were recorded for this agent."));

  const fact = (name, value) => value ? [el("dt", {}, name), el("dd", {}, value)] : [];
  document.getElementById("trace").replaceChildren(
    el("h2", {}, `${run.agent} trace`),
    run.agent === "Coordinator" && run.outcome !== "failed" ? el("div", {})
      : el("div", {}, el("span", { class: `badge ${run.outcome}` }, OUTCOME[run.outcome]), " ", run.reason),
    el("dl", { class: "facts" }, ...fact("Asked to", run.prompt || "Unknown"), ...fact("Agent reported", run.summary),
      ...fact("Stage evidence", run.stage_reason), ...fact("Linked by", run.link_reason),
      ...fact("Branch", run.branch || "Unknown")),
    el("div", { class: "split" }, timeline, run.steps.length ? panel : null));
  const first = failure || run.steps[run.steps.length - 1];
  if (first) select(first);
}

let renderId = 0;
async function render() {
  const mine = ++renderId;
  try {
    const data = await api("/api/items");
    document.getElementById("demo").hidden = !data.demo;
    const [, itemId, runId] = location.hash.slice(1).split("/");
    if (!itemId) { if (mine === renderId) showHome(data.items); return; }
    const item = await api(`/api/items/${encodeURIComponent(itemId)}`);
    const selected = runId || item.focus_run_id || item.run_ids[0];
    const run = await api(`/api/runs/${encodeURIComponent(selected)}`);
    if (mine !== renderId) return;
    showItem(item, selected);
    showTrace(run);
  } catch (err) {
    if (mine === renderId) app.replaceChildren(el("p", {}, err.message), el("a", { href: "#" }, "← All work items"));
  }
}
window.addEventListener("hashchange", render);
document.getElementById("refresh").addEventListener("click", render);
render();
