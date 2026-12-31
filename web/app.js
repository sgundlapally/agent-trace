// A-Proof dashboard. Decisions come from the local API, not from this browser.
// Routes: #  #fleet  #alerts  #costs  #audit  #dependencies  #app/<id>  #app/<id>/agent/<agentId>
const app = document.getElementById("app");
let DATA = { apps: [], alerts: [], dependencies: [], asOf: "" };
let SESSION = null;
const RESULT = { pass: "Passed", fail: "Failed", warn: "Warning", running: "Running", pending: "Pending" };
const AGENT_STATE = { done: "Done", failed: "Failed", running: "Running", waiting: "Waiting",
  stuck: "Stuck", paused: "Paused", killed: "Killed" };
const HEALTH = { healthy: "Healthy", degraded: "Degraded", unknown: "Not measured" };
const UAT = { ready: "Awaiting approval", blocked: "Blocked", approved: "Approved" };
const ROLE = { requirements: "Requirements", design: "Design", build: "Build", test: "Test",
  security: "Security", performance: "Performance", review: "Review", release: "Release", unknown: "Unknown" };
const KIND = { read: "Read", edit: "Edited", command: "Ran", test: "Tested", other: "Note" };
const SVG = "http://www.w3.org/2000/svg";

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") node.className = v;
    else if (k === "onclick") node.addEventListener("click", v);
    else if (k === "disabled" && v) node.setAttribute("disabled", "");
    else node.setAttribute(k, v);
  }
  node.append(...children.filter((c) => c != null));
  return node;
}
function svg(tag, attrs = {}, ...children) {
  const node = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  node.append(...children);
  return node;
}
const icon = (state) => ({ pass: "✓", done: "✓", fail: "✕", failed: "✕", killed: "✕", warn: "!", degraded: "!",
  running: "●", stuck: "●", paused: "❚❚", pending: "○", waiting: "○", unknown: "?" }[state] || "·");
const chip = (state, text) => el("span", { class: `chip ${state}` }, el("i", {}, icon(state)), text);
const money = (value) => value == null ? "unknown" : `$${Number(value).toFixed(4)}`;
const waited = (seconds) => {
  if (seconds == null) return "—";
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return `${s}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m`;
  return `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`;
};

async function api(path, options) {
  const res = await fetch(path, options);
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw Object.assign(new Error(body.error || body.detail || "Request failed"), { status: res.status, body });
  return body;
}
async function post(path, body) {
  return api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
}

const findApp = (id) => DATA.apps.find((a) => a.id === id);
const appLink = (a, agent) => `#app/${a.id}${agent ? "/agent/" + agent.id : ""}`;

function uatState(a) {
  const d = a.release.uat;
  if (d.state === "approved" || d.decision === "approve") return "approved";
  if (d.state === "blocked" || d.decision === "reject") return "blocked";
  return d.state || "ready";
}
function environments(a) {
  return a.release.environments.map((e) => ({ ...e }));
}

function sparkline(values, state) {
  const w = 120, h = 32, min = Math.min(...values), max = Math.max(...values), span = max - min || 1;
  const pts = values.map((v, i) => `${(i / (values.length - 1)) * w},${h - 3 - ((v - min) / span) * (h - 6)}`).join(" ");
  return svg("svg", { class: `spark ${state}`, viewBox: `0 0 ${w} ${h}`, width: w, height: h, "aria-hidden": "true" },
    svg("polyline", { points: pts, fill: "none", "stroke-width": 2 }));
}
function trend(seed, end, drift) {
  return Array.from({ length: 14 }, (_, i) => end - drift * (13 - i) + Math.sin(seed + i * 1.7) * Math.abs(drift) * 0.6);
}
function ring(passed, total) {
  const r = 26, c = 2 * Math.PI * r, share = total ? passed / total : 0;
  return el("div", { class: "ring" },
    svg("svg", { viewBox: "0 0 64 64", width: 64, height: 64 },
      svg("circle", { cx: 32, cy: 32, r, class: "ring-bg" }),
      svg("circle", { cx: 32, cy: 32, r, class: `ring-fg ${share === 1 ? "pass" : "fail"}`, "stroke-dasharray": `${c * share} ${c}`, transform: "rotate(-90 32 32)" })),
    el("span", {}, `${passed}/${total}`));
}
function diffView(text) {
  return el("pre", { class: "diff" }, ...text.split("\n").map((line) =>
    el("span", { class: line[0] === "+" ? "add" : line[0] === "-" ? "del" : line.startsWith("@@") ? "hunk" : "ctx" }, line || " ")));
}
function evidenceGrid(items) {
  return el("div", { class: "evidence-grid" }, ...items.map((e) => el("div", { class: `evidence ${e.result}` },
    el("div", { class: "evidence-top" }, el("span", { class: "evidence-group" }, e.group), chip(e.result, RESULT[e.result])),
    el("div", { class: "evidence-detail" }, e.detail),
    el("div", { class: "muted" }, `${e.source} · ${e.at}`))));
}

function showHome() {
  const totals = DATA.apps.reduce((t, a) => {
    t.agents += a.agents.length;
    t.checks += (a.release.uat.evidence || []).length;
    t.passed += (a.release.uat.evidence || []).filter((e) => e.result === "pass").length;
    t.waiting += uatState(a) === "ready" ? 1 : 0;
    return t;
  }, { agents: 0, checks: 0, passed: 0, waiting: 0 });

  const cards = DATA.apps.map((a, n) => {
    const uat = uatState(a);
    const ev = a.release.uat.evidence || [];
    const passed = ev.filter((e) => e.result === "pass").length;
    const bad = a.health !== "healthy";
    const recorded = a.source === "recorded" || a.source === "live" || a.source === "catalog-agent";
    return el("a", { class: `app-card ${a.health}`, href: appLink(a) },
      el("div", { class: "card-head" }, el("div", {}, el("div", { class: "muted" }, a.kind), el("h2", {}, a.name)), chip(a.health, HEALTH[a.health])),
      el("p", { class: "summary" }, a.summary),
      el("div", { class: "card-metrics" },
        el("div", {}, el("div", { class: "metric-label" }, recorded ? "Source" : "Latency p95"),
          recorded ? el("b", {}, "Recorded run") : sparkline(trend(n, bad ? 1360 : 1420, bad ? -40 : 12), bad ? "fail" : "pass"),
          recorded ? null : el("b", {}, bad ? "1.36 s" : "1.42 s")),
        el("div", {}, el("div", { class: "metric-label" }, recorded ? "Cost" : "Error rate"),
          recorded ? el("b", {}, "unknown") : sparkline(trend(n + 3, bad ? 0.9 : 0.08, bad ? -0.05 : 0.01), bad ? "fail" : "pass"),
          recorded ? null : el("b", {}, bad ? "0.90%" : "0.08%")),
        ring(passed, ev.length || 1)),
      el("div", { class: "mini-pipe" }, ...environments(a).map((e) => el("span", { class: `mini ${e.state}`, title: `${e.name}: ${e.version}` }, e.name))),
      el("div", { class: "card-foot" }, el("span", {}, `${a.release.ticket} · ${a.release.title}`), chip(uat === "approved" ? "pass" : uat === "ready" ? "pending" : "fail", UAT[uat])));
  });

  app.replaceChildren(
    el("div", { class: "hero" },
      el("div", {}, el("h1", {}, "Release control room"), el("p", { class: "muted" }, `Every agent change, the evidence behind it, and the one decision that needs a person. Data as of ${DATA.asOf}.`)),
      el("div", { class: "kpis" },
        el("div", {}, el("b", {}, String(DATA.apps.length)), el("span", {}, "Applications")),
        el("div", {}, el("b", {}, String(totals.agents)), el("span", {}, "Agent runs")),
        el("div", {}, el("b", {}, `${totals.passed}/${totals.checks}`), el("span", {}, "Checks passing")),
        el("div", { class: totals.waiting ? "hot" : "" }, el("b", {}, String(totals.waiting)), el("span", {}, "Awaiting approval")),
        el("div", { class: DATA.alerts.length ? "hot" : "" }, el("b", {}, String(DATA.alerts.length)), el("span", {}, "Open alerts")))),
    el("div", { class: "cards" }, ...cards));
}

function pipeline(a) {
  const ev = a.release.uat.evidence || [];
  const gate = (label, ok) => el("div", { class: `gate ${ok ? "pass" : "fail"}` }, el("i", {}, ok ? "✓" : "✕"), label);
  const catalog = a.source === "catalog-agent";
  const unit = ev.find((e) => e.group === (catalog ? "Source check" : "Unit tests"));
  const devOk = unit ? unit.result === "pass" : false;
  const stagingOk = ev.length > 0 && ev.every((e) => e.result === "pass" || e.result === "warn");
  const uat = uatState(a);
  const envs = environments(a);
  const node = (e) => el("div", { class: `env ${e.state}` },
    el("div", { class: "env-name" }, e.name), el("div", { class: "env-version" }, e.version),
    el("div", { class: `env-state ${e.state}` }, { pass: "Deployed", fail: "Stopped", pending: "Waiting" }[e.state]),
    el("div", { class: "muted" }, e.at), el("div", { class: "muted small" }, e.note));
  return el("div", { class: "pipeline" },
    node(envs[0]), gate(catalog ? "Source check" : "Unit tests", devOk),
    node(envs[1]), gate(stagingOk ? "All checks" : "Checks failed", stagingOk),
    el("div", { class: `gate human ${uat === "approved" ? "pass" : uat === "ready" ? "pending" : "fail"}` }, el("i", {}, "☺"), "Human approval"),
    node(envs[2]));
}

const UAT_KEY = "aproof-uat-progress";
function uatProgress(appId) {
  try { return (JSON.parse(localStorage.getItem(UAT_KEY)) || {})[appId] || { watched: [], tried: {} }; } catch { return { watched: [], tried: {} }; }
}
function saveUat(appId, progress) {
  let all = {};
  try { all = JSON.parse(localStorage.getItem(UAT_KEY)) || {}; } catch { /* fresh */ }
  if (progress) all[appId] = progress; else delete all[appId];
  try { localStorage.setItem(UAT_KEY, JSON.stringify(all)); } catch { /* private mode */ }
}

function demoPlayer(a, onWatch) {
  const scenes = a.release.uat.demo.scenes;
  let i = 0, timer = null;
  const screen = el("div", { class: "demo-screen" });
  const caption = el("div", { class: "demo-caption" });
  const clock = el("span", { class: "demo-clock" });
  const bar = el("div", { class: "demo-bar" });
  const play = el("button", { type: "button", class: "secondary" }, "▶ Play");
  const show = (n) => {
    i = n;
    const sc = scenes[n];
    screen.replaceChildren(el("div", { class: "demo-url" }, sc.url), el("div", { class: "demo-title" }, sc.title),
      el("ul", { class: "demo-lines" }, ...sc.lines.map((l) => el("li", { class: l.startsWith("✓") ? "ok" : l.startsWith("✕") ? "bad" : "" }, l))));
    caption.textContent = `${n + 1} / ${scenes.length} · ${sc.caption}`;
    clock.textContent = sc.t;
    bar.style.width = `${((n + 1) / scenes.length) * 100}%`;
    onWatch(n);
  };
  const stop = () => { clearInterval(timer); timer = null; play.textContent = "▶ Play"; };
  play.addEventListener("click", () => {
    if (timer) return stop();
    if (i === scenes.length - 1) show(0);
    play.textContent = "❚❚ Pause";
    timer = setInterval(() => { if (i >= scenes.length - 1) return stop(); show(i + 1); }, 2600);
  });
  const player = el("div", { class: "demo" },
    el("div", { class: "demo-head" }, el("span", { class: "rec" }, "● REC"), el("span", {}, a.release.uat.demo.title), clock),
    screen, el("div", { class: "demo-progress" }, bar),
    el("div", { class: "demo-controls" }, play,
      el("button", { type: "button", class: "secondary", onclick: () => { stop(); show(Math.max(0, i - 1)); } }, "‹ Prev"),
      el("button", { type: "button", class: "secondary", onclick: () => { stop(); show(Math.min(scenes.length - 1, i + 1)); } }, "Next ›"),
      caption));
  show(0);
  return player;
}

function stagingPreview(a, progress, refresh) {
  const spec = a.release.uat.sandbox;
  if (spec.kind === "catalog") return catalogPreview(a, progress, refresh);
  const state = { signedIn: false, guest: false, address: "", saved: false, ordered: false, failedOnce: false, log: [] };
  const view = el("div", { class: "sandbox-view" });
  const mark = (id, ok) => { progress.tried[id] = ok ? "pass" : "fail"; saveUat(a.id, progress); refresh(); };
  const log = (text) => state.log.unshift(text);
  const draw = () => {
    const body = [];
    if (state.ordered) {
      body.push(el("div", { class: "demo-lines" }, el("li", { class: "ok" }, `✓ Order placed to ${state.address}`)),
        el("button", { type: "button", class: "secondary", onclick: () => { state.ordered = false; state.signedIn = false; state.guest = false; state.address = ""; draw(); } }, "Start a new checkout"));
    } else if (!state.guest && !state.signedIn) {
      body.push(el("button", { type: "button", class: "secondary", onclick: () => { state.guest = true; log("Continued as guest"); draw(); } }, "Continue as guest"),
        el("button", { type: "button", class: "secondary", onclick: () => { state.signedIn = true; log("Signed in as test shopper"); draw(); } }, "Sign in"));
    } else {
      if (state.signedIn) body.push(el("div", { class: "muted small" }, state.saved ? "Saved addresses: 1 (yours)" : "Saved addresses: none yet"));
      const input = el("input", { class: "sandbox-input", placeholder: "Delivery address", value: state.address });
      input.addEventListener("input", () => { state.address = input.value; });
      body.push(input);
      if (state.signedIn) body.push(el("label", { class: "agree" }, (() => { const c = el("input", { type: "checkbox" }); c.checked = state.saved; c.addEventListener("change", () => { state.saved = c.checked; }); return c; })(), " Save this address"));
      body.push(el("div", { class: "actions" },
        el("button", { type: "button", class: "primary", onclick: () => {
          state.address = view.querySelector(".sandbox-input").value;
          if (!state.address.trim()) return;
          if (!state.failedOnce) { state.failedOnce = true; log("Payment declined (test card). Cart kept: 2 items."); mark("payment", true); draw(); return; }
          state.ordered = true; log(`Order placed to ${state.address}`);
          mark("guest", state.guest || state.signedIn);
          if (state.signedIn && state.saved) mark("save", true);
          draw();
        } }, state.failedOnce ? "Place order" : "Pay with test card"),
        state.signedIn && state.saved ? el("button", { type: "button", class: "secondary", onclick: () => { state.address = "14 Oak Street"; log("Reused saved address"); mark("reuse", true); draw(); } }, "Use saved address") : null,
        el("button", { type: "button", class: "secondary", onclick: () => { state.signedIn = false; state.guest = false; state.ordered = false; log("Signed out"); draw(); } }, "Start over")));
    }
    view.replaceChildren(el("div", { class: "demo-url" }, spec.url), el("div", { class: "demo-title" }, "Checkout · 2 items · $48.00"), ...body.filter(Boolean),
      el("ul", { class: "sandbox-log" }, ...state.log.slice(0, 4).map((l) => el("li", {}, l))));
  };
  draw();
  return el("div", { class: "sandbox" }, el("div", { class: "demo-head" }, el("span", { class: "live" }, "● STAGING"), el("span", {}, "Hands-on preview")), view,
    el("p", { class: "muted small" }, spec.hint));
}

function catalogPreview(a, progress, refresh) {
  const spec = a.release.uat.sandbox;
  const view = el("div", { class: "sandbox-view" });
  const mark = (id) => { progress.tried[id] = "pass"; saveUat(a.id, progress); refresh(); };
  const checks = [
    ["jobs", "I picked a job and saw a shortlist"],
    ["card", "I opened a card and checked price, context, and source"],
    ["compare", "I compared two models"],
    ["checked", "I confirmed the checker passed the published cards"],
  ];
  view.replaceChildren(
    el("div", { class: "demo-url" }, spec.url),
    el("div", { class: "demo-title" }, "Model Board catalog"),
    el("div", { class: "actions" },
      el("a", { class: "secondary", href: `https://${spec.url}`, target: "_blank", rel: "noreferrer" }, "Open the catalog"),
      ...checks.map(([id, label]) => el("button", {
        type: "button", class: progress.tried[id] === "pass" ? "secondary" : "primary",
        onclick: () => mark(id),
      }, progress.tried[id] === "pass" ? `✓ ${label}` : label))));
  return el("div", { class: "sandbox" },
    el("div", { class: "demo-head" }, el("span", { class: "live" }, "● STAGING"), el("span", {}, "Hands-on preview")),
    view, el("p", { class: "muted small" }, spec.hint));
}

function criteriaList(a, progress) {
  return el("ul", { class: "criteria" }, ...a.release.uat.criteria.map((c) => {
    const tried = progress.tried[c.id];
    const seen = c.scene != null && progress.watched.includes(c.scene);
    const state = tried === "fail" ? "fail" : tried === "pass" ? "pass" : c.manual ? "pending" : seen ? "warn" : "pending";
    const label = tried === "pass" ? "Verified hands-on" : tried === "fail" ? "Failed" : c.manual ? "Needs your judgment" : seen ? "Seen in demo" : "Not checked";
    const row = el("li", { class: state }, el("span", { class: "crit-text" }, c.text), chip(state, label));
    if (c.manual && tried !== "pass") row.append(el("button", { type: "button", class: "secondary small-btn", onclick: () => { progress.tried[c.id] = "pass"; saveUat(a.id, progress); render(); } }, "I checked this"));
    return row;
  }));
}

function uatReady(a, progress) {
  const u = a.release.uat;
  if (!u.demo || !u.criteria) return { watchedAll: false, verified: false, ok: false };
  const watchedAll = progress.watched.length >= u.demo.scenes.length;
  const verified = u.criteria.every((c) => progress.tried[c.id] === "pass");
  return { watchedAll, verified, ok: watchedAll && verified };
}

function uatPanel(a) {
  const uat = a.release.uat;
  const state = uatState(a);
  const panel = el("section", { class: `uat ${state === "approved" ? "pass" : state === "ready" ? "pending" : "fail"}`, id: "uat" },
    el("div", { class: "uat-head" }, el("h2", {}, "User acceptance testing"), chip(state === "approved" ? "pass" : state === "ready" ? "pending" : "fail", UAT[state])),
    el("p", { class: "muted" }, "Automated checks show the release is safe to try. They do not show it does what the business asked for. A person watches the demo, tries the change on staging, and signs off. The approval is stored on the server."));

  if (state === "approved" || uat.decision === "reject") {
    const approved = state === "approved";
    panel.append(el("div", { class: "decision" }, el("b", {}, approved ? "Approved for production" : "Sent back to the agents"),
      el("span", { class: "muted" }, `${uat.approver || "Approver"} · ${uat.decidedAt || ""}`),
      uat.comment ? el("q", {}, uat.comment) : null));
    if (!DATA.readOnly && approved && SESSION && SESSION.role === "release_manager") {
      panel.append(el("div", { class: "actions" },
        el("button", { type: "button", class: "primary", onclick: () => act(() => post(`/api/releases/${a.release.id}/promote`)) }, "Promote to production"),
        el("button", { type: "button", class: "secondary", onclick: () => act(() => post(`/api/releases/${a.release.id}/rollback`)) }, "Roll back production")));
    } else if (approved) {
      panel.append(el("p", { class: "muted small" }, "A release manager must promote this release. The deploy check refuses production without this approval."));
    }
    return panel;
  }
  if (uat.state === "blocked" || !(uat.demo && uat.criteria && uat.sandbox)) {
    const failed = (uat.evidence || []).filter((e) => e.result === "fail").map((e) => e.group.toLowerCase());
    panel.append(el("div", { class: "decision" }, el("b", {}, "Not ready for UAT"),
      el("span", { class: "muted" }, failed.length ? `Failed: ${failed.join(", ")}. UAT opens only after staging checks pass.` : "UAT opens only after staging checks pass.")));
    return panel;
  }

  const progress = uatProgress(a.id);
  const status = el("div", { class: "uat-status" });
  const criteriaBox = el("div", {});
  const approve = el("button", { type: "button", class: "primary", disabled: true }, "Sign off");
  const refresh = () => {
    const r = uatReady(a, progress);
    criteriaBox.replaceChildren(criteriaList(a, progress));
    status.replaceChildren(
      chip(r.watchedAll ? "pass" : "pending", `Demo watched ${progress.watched.length}/${uat.demo.scenes.length}`),
      chip(r.verified ? "pass" : "pending", `Criteria verified ${uat.criteria.filter((c) => progress.tried[c.id] === "pass").length}/${uat.criteria.length}`));
    approve.disabled = !r.ok || !SESSION;
  };
  approve.addEventListener("click", () => act(() => post(`/api/releases/${a.release.id}/uat`, {
    decision: "approve", criteria: progress.tried,
    comment: `Watched all ${uat.demo.scenes.length} demo scenes and verified ${uat.criteria.length} acceptance criteria.`,
  })));
  const player = demoPlayer(a, (n) => { if (!progress.watched.includes(n)) { progress.watched.push(n); saveUat(a.id, progress); } refresh(); });
  const sandbox = stagingPreview(a, progress, refresh);
  panel.append(
    el("div", { class: "uat-steps" },
      el("div", {}, el("h3", {}, "1 · Watch the recorded demo"), player),
      el("div", {}, el("h3", {}, "2 · Try it yourself on staging"), sandbox)),
    el("h3", {}, "3 · Acceptance criteria"), criteriaBox, status,
    DATA.readOnly ? el("p", { class: "muted small" }, "This public demo cannot record an approval.") : el("div", { class: "actions" }, approve,
      el("button", { type: "button", class: "secondary", onclick: () => act(() => post(`/api/releases/${a.release.id}/uat`, { decision: "reject" })) }, "Send back with findings")),
    DATA.readOnly ? null : el("p", { class: "muted small" }, SESSION ? "Sign-off is written to the append-only audit log and tied to this release version." : "Sign in to record a decision."));
  refresh();
  return panel;
}

function controls(a, g) {
  const box = el("div", { class: "actions" });
  if (DATA.readOnly || !["running", "stuck", "paused"].includes(g.status)) return box;
  const send = (action) => act(() => post(`/api/runs/${g.id}/commands`, { action, id: `${g.id}-${action}-${Date.now()}` }));
  if (g.status === "paused") box.append(el("button", { type: "button", class: "secondary", onclick: () => send("resume") }, "Resume"));
  else box.append(el("button", { type: "button", class: "secondary", onclick: () => send("pause") }, "Pause"));
  box.append(el("button", { type: "button", class: "secondary", onclick: () => send("kill") }, "Kill"));
  if (!g.reachable) box.append(el("span", { class: "muted small" }, "This run cannot be reached. Pause and kill will fail closed."));
  return box;
}

function showApp(a) {
  const r = a.release;
  const agents = el("div", { class: "agent-grid" }, ...a.agents.map((g) => {
    const steps = g.steps || [];
    const edits = steps.filter((s) => s.kind === "edit").length;
    return el("a", { class: `agent-card ${g.state}`, href: appLink(a, g) },
      el("div", { class: "agent-top" }, el("span", { class: `avatar ${g.role}` }, (ROLE[g.role] || "?")[0]),
        el("div", {}, el("b", {}, g.name), el("div", { class: "muted small" }, `${ROLE[g.role] || g.role} · ${g.model || ""}`)),
        chip(g.state, AGENT_STATE[g.state] || g.state)),
      el("div", { class: "agent-task" }, g.task),
      el("div", { class: "agent-stats" }, el("span", {}, `${steps.length} steps`), el("span", {}, `${edits} edits`),
        el("span", {}, money(g.cost)), el("span", { class: `health ${g.health}` }, HEALTH[g.health] || g.health)));
  }));

  app.replaceChildren(
    el("a", { class: "back", href: "#" }, "← Applications"),
    el("div", { class: "app-head" },
      el("div", {}, el("div", { class: "muted" }, a.kind), el("h1", {}, a.name), el("p", { class: "muted" }, a.summary)),
      el("div", { class: `health-banner ${a.health}` }, chip(a.health, HEALTH[a.health]), el("span", {}, a.healthNote))),
    el("div", { class: "release-title" }, el("span", { class: "ticket" }, r.ticket), el("b", {}, r.title)),
    pipeline(a),
    el("h2", { class: "section" }, "Agent runs"), agents,
    el("h2", { class: "section" }, "Evidence package"),
    el("div", { class: "req" }, el("div", {}, el("div", { class: "metric-label" }, "Requirement"), r.requirement), el("div", {}, el("div", { class: "metric-label" }, "Design"), r.design)),
    evidenceGrid(r.uat.evidence || []),
    uatPanel(a));
}

function showAgent(a, g) {
  const steps = g.steps || [];
  const detail = el("section", { class: "inspector" });
  const buttons = new Map();
  const select = (s) => {
    for (const [seq, b] of buttons) b.setAttribute("aria-pressed", String(seq === s.seq));
    const added = s.diff ? s.diff.split("\n").filter((l) => l[0] === "+").length : 0;
    const removed = s.diff ? s.diff.split("\n").filter((l) => l[0] === "-").length : 0;
    detail.replaceChildren(
      el("div", { class: "inspector-head" }, el("span", { class: `kind ${s.kind}` }, KIND[s.kind] || s.kind), chip(s.status === "ok" ? "pass" : s.status === "failed" ? "fail" : "running", s.status === "ok" ? "OK" : s.status === "failed" ? "Failed" : "Running")),
      el("code", { class: "inspector-target" }, s.target),
      el("div", { class: "muted small" }, `Step ${s.seq} of ${steps.length} · ${s.ms || 0} ms${s.diff ? ` · +${added} −${removed}` : ""}`),
      s.diff ? diffView(s.diff) : s.output ? el("pre", { class: "output" }, s.output)
        : el("p", { class: "muted" }, s.kind === "read" ? "Only the file path is recorded for reads." : "No further detail."));
  };
  const timeline = el("ol", { class: "timeline" }, ...steps.map((s) => {
    const b = el("button", { type: "button", class: `tl-step ${s.status}`, "aria-pressed": "false", onclick: () => select(s) },
      el("span", { class: "tl-seq" }, String(s.seq)), el("span", { class: `kind ${s.kind}` }, KIND[s.kind] || s.kind),
      el("code", {}, s.target), el("span", { class: "tl-state" }, s.status === "ok" ? "✓" : s.status === "failed" ? "✕" : "●"));
    buttons.set(s.seq, b);
    return el("li", {}, b);
  }));
  const edits = steps.filter((s) => s.kind === "edit");
  app.replaceChildren(
    el("a", { class: "back", href: appLink(a) }, `← ${a.name}`),
    el("div", { class: "app-head" },
      el("div", { class: "agent-title" }, el("span", { class: `avatar big ${g.role}` }, (ROLE[g.role] || "?")[0]),
        el("div", {}, el("h1", {}, g.name), el("div", { class: "muted" }, `${ROLE[g.role] || g.role} · ${g.ticket} · ${g.model || ""} · ${g.status_reason || ""}`))),
      el("div", { class: "agent-kpis" }, el("div", {}, el("b", {}, String(steps.length)), el("span", {}, "Steps")),
        el("div", {}, el("b", {}, String(edits.length)), el("span", {}, "Files edited")),
        el("div", {}, el("b", {}, money(g.cost)), el("span", {}, "Spend")),
        el("div", {}, el("b", {}, AGENT_STATE[g.state] || g.state), el("span", {}, "Status")))),
    controls(a, g),
    el("div", { class: "prompt" }, el("div", { class: "metric-label" }, "Prompt"), el("p", {}, g.prompt || g.task)),
    el("div", { class: "trace-split" }, el("div", {}, el("h2", { class: "section" }, "Trace"), timeline), detail));
  const first = steps.find((s) => s.status === "failed") || steps.find((s) => s.diff) || steps[0];
  if (first) select(first);
}

async function showFleet() {
  const params = new URLSearchParams(location.hash.split("?")[1] || "");
  const fleet = await api("/api/fleet" + (params.toString() ? "?" + params : ""));
  const filters = el("form", { class: "filters", onsubmit: (e) => e.preventDefault() },
    selectFilter("status", ["", "running", "stuck", "failed", "paused", "killed"], params.get("status")),
    selectFilter("role", ["", "build", "test", "performance", "security", "requirements", "design", "review", "release"], params.get("role")),
    selectFilter("app", ["", ...DATA.apps.map((a) => a.id)], params.get("app")));
  filters.addEventListener("change", () => {
    const q = new URLSearchParams([...filters.querySelectorAll("select")].map((s) => [s.name, s.value]).filter(([, v]) => v));
    location.hash = "#fleet" + (q.toString() ? "?" + q : "");
  });
  const rows = fleet.runs.map((r) => el("tr", {},
    el("td", {}, el("a", { href: `#app/${r.app_id}/agent/${r.id}` }, r.name)),
    el("td", {}, r.app), el("td", {}, r.ticket || "—"), el("td", {}, ROLE[r.role] || r.role),
    el("td", {}, chip(r.status, AGENT_STATE[r.status] || r.status)),
    el("td", {}, r.current_step || "—"),
    el("td", {}, waited(r.time_in_status_s)),
    el("td", {}, money(r.cost))));
  app.replaceChildren(
    el("div", { class: "hero" }, el("div", {}, el("h1", {}, "Fleet"), el("p", { class: "muted" }, "Every open run and recent failure. Stuck is separate from running."))),
    filters,
    el("table", { class: "grid" },
      el("thead", {}, el("tr", {}, ...["Agent", "App", "Ticket", "Role", "Status", "Current step", "Time in status", "Spend"].map((h) => el("th", {}, h)))),
      el("tbody", {}, ...rows)));
}

function selectFilter(name, values, current) {
  const s = el("select", { name });
  for (const v of values) s.append(el("option", { value: v, ...(v === (current || "") ? { selected: "selected" } : {}) }, v || `All ${name}`));
  return s;
}

async function showAlerts() {
  const data = await api("/api/alerts");
  const rows = data.alerts.map((a) => el("tr", { class: a.resolved_at ? "muted" : "" },
    el("td", {}, chip(a.severity === "critical" ? "fail" : "warn", a.severity)),
    el("td", {}, a.rule), el("td", {}, a.app_id || "—"),
    el("td", {}, a.detail),
    el("td", {}, a.acknowledged_by ? `Ack ${a.acknowledged_by}` : a.resolved_at ? "Resolved" : "Open"),
    el("td", {}, !DATA.readOnly && !a.acknowledged_by && !a.resolved_at ? el("button", { type: "button", class: "secondary small-btn", onclick: () => act(() => post(`/api/alerts/${encodeURIComponent(a.id)}/ack`)) }, "Acknowledge") : null)));
  app.replaceChildren(el("h1", {}, "Alerts"),
    el("p", { class: "muted" }, "Alerts use the same rules as fleet status, so the dashboard and the alert agree."),
    el("table", { class: "grid" },
      el("thead", {}, el("tr", {}, ...["Severity", "Rule", "App", "Detail", "State", ""].map((h) => el("th", {}, h)))),
      el("tbody", {}, ...rows)));
}

async function showCosts() {
  const group = (location.hash.split("?")[1] || "group=app").split("=")[1] || "app";
  const data = await api("/api/costs?group=" + group);
  const tabs = el("div", { class: "actions" }, ...["app", "agent", "run", "release"].map((g) =>
    el("a", { class: "secondary", href: `#costs?group=${g}` }, g)));
  const parts = [el("h1", {}, "Cost"),
    el("p", { class: "muted" }, "Spend uses a dated price table. Runs with no usage data stay unknown."),
    tabs,
    el("table", { class: "grid" },
      el("thead", {}, el("tr", {}, el("th", {}, group), el("th", {}, "Spend"), el("th", {}, "Input tokens"), el("th", {}, "Output tokens"))),
      el("tbody", {}, ...data.rows.map((r) => el("tr", {}, el("td", {}, r.key), el("td", {}, money(r.cost)), el("td", {}, String(r.input_tokens)), el("td", {}, String(r.output_tokens))))))];
  if (!data.rows.length) parts.push(el("p", { class: "muted" }, "No runs to cost yet."));
  parts.push(el("p", { class: "muted" }, data.unknown_runs.length ? `${data.unknown_runs.length} runs have no usage data, so their spend stays unknown.` : "Every listed run has usage data."));
  app.replaceChildren(...parts);
}

async function showAudit() {
  const data = await api("/api/audit");
  app.replaceChildren(el("h1", {}, "Audit log"),
    el("p", { class: "muted" }, data.intact ? "The hash chain is intact. Entries are never edited." : "The hash chain is broken."),
    el("table", { class: "grid" },
      el("thead", {}, el("tr", {}, ...["#", "When", "Who", "Action", "Target", "Hash"].map((h) => el("th", {}, h)))),
      el("tbody", {}, ...data.entries.map((e) => el("tr", {},
        el("td", {}, String(e.sequence)), el("td", {}, e.at), el("td", {}, e.actor),
        el("td", {}, e.action), el("td", {}, e.target), el("td", {}, el("code", {}, e.hash.slice(0, 12))))))));
}

async function showDeps() {
  const data = await api("/api/dependencies");
  app.replaceChildren(el("h1", {}, "Dependencies"),
    el("p", { class: "muted" }, "An edge is recorded when one app's run reads or installs another app's published output."),
    el("ul", { class: "deps" }, ...data.edges.map((e) => el("li", {},
      el("b", {}, e.consumer_app), " consumes ", el("b", {}, e.provider_app),
      ` · ${e.artifact} · ${e.version || "version unknown"} · first seen ${e.first_seen}`))),
    ...(data.edges.length ? [] : [el("p", { class: "muted" }, "No dependency edges yet.")]));
}

async function act(fn) {
  try { await fn(); await load(); render(); }
  catch (err) { alert(err.body && (err.body.error || err.body.detail) || err.message); }
}

async function load() {
  DATA = await api("/api/dashboard");
  SESSION = (await api("/api/session")).session;
  const readOnly = Boolean(DATA.readOnly);
  const form = document.getElementById("signin");
  if (form) form.hidden = readOnly;
  document.getElementById("who").textContent = readOnly ? "Read-only" : SESSION ? `${SESSION.name} · ${SESSION.role}` : "Not signed in";
  const notice = document.querySelector(".notice");
  if (notice) notice.textContent = readOnly
    ? "Public read-only demo. Fleet status, traces, cost, and audit are visible. Pause, kill, approval, and deploy stay on the local control plane."
    : DATA.demo
      ? "Local control plane. Prototype applications use synthetic data. Northwind Pricing is the recorded SHOP-201 run. The public demo is unchanged."
      : "Live capture from this machine. Open Fleet to watch agents as they run. Cost stays unknown until usage is reported.";
}

async function render() {
  const hash = location.hash.slice(1);
  const [path] = hash.split("?");
  const [, appId, , agentId] = path.split("/");
  try {
    if (path === "fleet") return await showFleet();
    if (path === "alerts") return await showAlerts();
    if (path === "costs") return await showCosts();
    if (path === "audit") return await showAudit();
    if (path === "dependencies") return await showDeps();
    const a = appId && findApp(appId);
    if (!a) return showHome();
    const g = agentId && a.agents.find((x) => x.id === agentId);
    if (g) showAgent(a, g); else showApp(a);
  } catch (err) {
    app.replaceChildren(el("p", {}, err.message));
  }
  window.scrollTo(0, 0);
}

document.getElementById("signin").addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.target;
  await act(() => post("/api/session", { name: form.name.value, role: form.role.value }));
});
window.addEventListener("hashchange", render);
load().then(render).catch((err) => { app.textContent = err.message; });
