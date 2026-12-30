// Synthetic agent traces for the A-Proof prototype, keyed by "app/agent".
// Each trace is what the agent was asked, and every step it took: files read,
// edits with diffs, commands, and test runs with their output.
(function () {
  const d = (...lines) => lines.join("\n");
  const T = {};
  const trace = (key, model, prompt, steps) => {
    T[key] = { model, prompt, steps: steps.map(([kind, target, status, body], i) => {
      const step = { seq: i + 1, kind, target, status, ms: 40 + ((i + 1) * 370) % 2400 };
      if (body && kind === "edit") step.diff = body; else if (body) step.output = body;
      return step;
    }) };
  };

  trace("storefront/req", "coding-model-xl",
    "SHOP-214: Write acceptance criteria for guest checkout with saved addresses. Include a measurable checkout speed target. Save them in docs/requirements/SHOP-214.md.", [
    ["read", "docs/requirements/SHOP-201.md", "ok"],
    ["read", "src/checkout/Checkout.tsx", "ok"],
    ["edit", "docs/requirements/SHOP-214.md", "ok", d("@@ -0,0 +1,9 @@", "+# SHOP-214 Guest checkout with saved addresses", "+", "+1. A shopper can complete checkout without creating an account.", "+2. A signed-in shopper sees saved addresses and can pick one.", "+3. A new address entered at checkout can be saved to the account.", "+4. Saved addresses are visible only to the account owner.", "+5. Checkout completes in under 2 seconds at the 95th percentile.", "+6. Payment failure returns the shopper to checkout with the cart intact.", "+7. Order confirmation shows the delivery address used.")],
  ]);

  trace("storefront/design", "coding-model-xl",
    "SHOP-214: Design the guest checkout flow. Cover address storage, API changes, and failure handling. Save it in docs/design/SHOP-214-guest-checkout.md.", [
    ["read", "docs/requirements/SHOP-214.md", "ok"],
    ["read", "src/api/addresses.ts", "ok"],
    ["edit", "docs/design/SHOP-214-guest-checkout.md", "ok", d("@@ -0,0 +1,7 @@", "+# Design: guest checkout", "+", "+- New route /checkout/guest that skips account creation.", "+- addresses table gains owner_id; queries always filter by the session user.", "+- POST /api/addresses requires an authenticated session.", "+- Payment failure keeps the cart and returns HTTP 402 with a reason code.", "+- Checkout calls run in parallel: cart, addresses, delivery options.")],
    ["other", "Requested design review from the storefront tech lead", "ok"],
  ]);

  trace("storefront/build", "coding-model-xl",
    "SHOP-214: Implement guest checkout and saved addresses to meet docs/requirements/SHOP-214.md and the design doc. Add unit tests. Run the unit tests before finishing.", [
    ["read", "docs/design/SHOP-214-guest-checkout.md", "ok"],
    ["read", "src/checkout/Checkout.tsx", "ok"],
    ["edit", "src/api/addresses.ts", "ok", d("@@ -12,7 +12,12 @@ export async function listAddresses(session: Session) {", "-  return db.addresses.findMany();", "+  if (!session.userId) return [];", "+  return db.addresses.findMany({ where: { ownerId: session.userId } });", " }", " ", "+export async function saveAddress(session: Session, address: Address) {", "+  if (!session.userId) throw new AuthError(\"Sign in to save an address\");", "+  return db.addresses.create({ data: { ...address, ownerId: session.userId } });", "+}")],
    ["edit", "src/checkout/GuestCheckout.tsx", "ok", d("@@ -40,6 +40,14 @@ export function GuestCheckout({ cart }: Props) {", "+  const [guest, setGuest] = useState(false);", "+  if (guest) {", "+    return <GuestForm cart={cart} onFail={keepCartAndShowReason} />;", "+  }", "   return (", "     <CheckoutLayout>", "+      <button onClick={() => setGuest(true)}>Continue as guest</button>", "       <SignInPrompt />")],
    ["edit", "src/checkout/guest-checkout.test.tsx", "ok", d("@@ -0,0 +1,5 @@", "+test(\"guest can open checkout without signing in\", ...);", "+test(\"saved addresses load for the signed-in owner\", ...);", "+test(\"saving an address while signed out is rejected\", ...);", "+test(\"payment failure keeps the cart\", ...);", "+// 11 tests in total")],
    ["command", "npm run typecheck", "ok", "No type errors found."],
    ["test", "npm test -- --run", "ok", "Test Files  38 passed (38)\nTests  412 passed (412)\nDuration  41.2s"],
  ]);

  trace("storefront/test", "coding-model-m",
    "SHOP-214: Add integration tests for guest checkout on staging, including saved addresses and an expired card. Run the staging suite.", [
    ["read", "docs/requirements/SHOP-214.md", "ok"],
    ["edit", "tests/integration/guest_checkout.spec.ts", "ok", d("@@ -0,0 +1,5 @@", "+test(\"guest checkout places an order\", ...);", "+test(\"saved address can be reused after sign-in\", ...);", "+test(\"expired saved card asks for a new payment method\", ...);", "+test(\"another account cannot read saved addresses\", ...);", "+// 9 scenarios in total")],
    ["test", "npm run test:integration -- --env staging", "failed", "Tests  2 failed | 84 passed (86)\nFAIL guest checkout > expired saved card asks for a new payment method\n  Expected status 402, received 500"],
    ["other", "Reported the failure to the coding agent, which fixed the error handling", "ok"],
    ["test", "npm run test:integration -- --env staging", "ok", "Tests  86 passed (86)\nDuration  6m 12s"],
  ]);

  trace("storefront/sec", "coding-model-m",
    "SHOP-214: Scan dependencies and review how saved addresses are read and written. Report findings; do not change code.", [
    ["command", "snyk test --severity-threshold=high", "ok", "Tested 612 dependencies\n0 critical, 0 high, 0 medium, 2 low\nLow: prototype pollution in a dev-only test helper (accepted)"],
    ["read", "src/api/addresses.ts", "ok"],
    ["command", "semgrep --config p/owasp-top-ten src/api", "ok", "Ran 148 rules on 1 file: 0 findings"],
    ["edit", "security/SHOP-214-scan.json", "ok", d("@@ -0,0 +1,4 @@", "+{ \"critical\": 0, \"high\": 0, \"medium\": 0, \"low\": 2,", "+  \"access_review\": \"Saved addresses are filtered by session owner\",", "+  \"verdict\": \"pass\" }")],
  ]);

  trace("storefront/perf", "coding-model-m",
    "SHOP-214: Load test checkout on staging at 300 requests per second. The target is checkout p95 under 2 seconds. Record SLO status.", [
    ["edit", "perf/checkout-load.js", "ok", d("@@ -0,0 +1,4 @@", "+export const options = {", "+  scenarios: { checkout: { executor: \"constant-arrival-rate\", rate: 300, duration: \"10m\" } },", "+  thresholds: { \"http_req_duration{step:checkout}\": [\"p(95)<2000\"] },", "+};")],
    ["command", "k6 run perf/checkout-load.js", "ok", "checks.........................: 100.00% 180000/180000\nhttp_req_duration (checkout)...: p(95)=1.42s\nhttp_req_failed................: 0.08%"],
    ["command", "query staging SLO dashboard, last 2 hours", "ok", "availability 99.97% (target 99.9%)\nerror rate 0.08% (target under 0.5%)"],
  ]);

  trace("ledger/build", "coding-model-xl",
    "PAY-88: Make refund requests idempotent. Retrying with the same idempotency key must never refund twice. Add unit tests and run them.", [
    ["read", "ledger/refunds.py", "ok"],
    ["edit", "ledger/idempotency.py", "ok", d("@@ -0,0 +1,6 @@", "+def remember(key: str, refund_id: str) -> None:", "+    db.execute(\"INSERT INTO idempotency_keys VALUES (?, ?, now())\", key, refund_id)", "+", "+def find(key: str) -> str | None:", "+    row = db.execute(\"SELECT refund_id FROM idempotency_keys WHERE key = ?\", key).fetchone()", "+    return row[0] if row else None")],
    ["edit", "ledger/refunds.py", "ok", d("@@ -31,6 +31,10 @@ def refund(request):", "+    if request.idempotency_key:", "+        existing = idempotency.find(request.idempotency_key)", "+        if existing:", "+            return load_refund(existing)", "     result = processor.refund(request.charge_id, request.amount)")],
    ["test", "python -m pytest -q", "ok", "1208 passed in 38.41s"],
  ]);

  trace("ledger/test", "coding-model-m",
    "PAY-88: Test duplicate and concurrent refund retries on staging.", [
    ["edit", "tests/test_refund_retries.py", "ok", d("@@ -0,0 +1,3 @@", "+def test_same_key_refunds_once(): ...", "+def test_concurrent_retries_refund_once(): ...", "+# 14 tests in total")],
    ["test", "python -m pytest tests/integration -q --env staging", "ok", "143 passed in 4m 02s"],
  ]);

  trace("ledger/sec", "coding-model-m",
    "PAY-88: Scan dependencies and review refund authorization.", [
    ["command", "snyk test --severity-threshold=high", "ok", "0 critical, 0 high, 1 medium (not in changed code)"],
    ["read", "ledger/refunds.py", "ok"],
  ]);

  trace("ledger/perf", "coding-model-m",
    "PAY-88: Load test refunds on staging at 150 requests per second. Refund p95 must stay under 800 ms.", [
    ["command", "k6 run perf/refunds-load.js", "failed", "http_req_duration (refund).....: p(95)=1.36s\nthreshold p(95)<800ms..........: FAILED\nhttp_reqs......................: 90000"],
    ["command", "profile the slowest refund requests", "ok", "68% of refund time spent in:\n  SELECT refund_id FROM idempotency_keys WHERE key = ?\nNo index on idempotency_keys.key, so every retry scans the whole table."],
    ["edit", "perf/PAY-88-results.json", "ok", d("@@ -0,0 +1,3 @@", "+{ \"p95_ms\": 1360, \"target_ms\": 800, \"verdict\": \"fail\",", "+  \"likely_cause\": \"missing index on idempotency_keys.key\" }")],
  ]);

  trace("ledger/fix", "coding-model-xl",
    "PAY-88 rework: refund p95 is 1.36 s against an 800 ms target. The performance agent found a missing index on idempotency_keys.key. Fix it and keep all tests passing.", [
    ["read", "perf/PAY-88-results.json", "ok"],
    ["edit", "migrations/0088_idempotency_index.sql", "ok", d("@@ -0,0 +1,1 @@", "+CREATE UNIQUE INDEX CONCURRENTLY idempotency_keys_key_idx ON idempotency_keys (key);")],
    ["test", "python -m pytest -q", "running", "Running..."],
  ]);

  trace("clinic/build", "coding-model-xl",
    "CARE-37: Build online booking, rescheduling, and cancellation. A slot must never be double-booked. Add unit tests and run them.", [
    ["read", "docs/design/CARE-37-online-booking.md", "ok"],
    ["edit", "src/api/slots.ts", "ok", d("@@ -20,5 +20,9 @@ export async function bookSlot(patientId: string, slotId: string) {", "-  await db.slots.update({ where: { id: slotId }, data: { patientId } });", "+  const updated = await db.slots.updateMany({", "+    where: { id: slotId, patientId: null },", "+    data: { patientId },", "+  });", "+  if (updated.count === 0) throw new SlotTakenError(slotId);")],
    ["edit", "src/booking/BookVisit.tsx", "ok", d("@@ -0,0 +1,4 @@", "+export function BookVisit() {", "+  // pick clinic, day, and open slot; confirm; show confirmation", "+  // 204 lines in total", "+}")],
    ["test", "npm test -- --run", "ok", "Tests  341 passed (341)"],
  ]);

  trace("clinic/test", "coding-model-m",
    "CARE-37: Test booking, double-booking, rescheduling, and cancellation on staging.", [
    ["edit", "tests/booking.spec.ts", "ok", d("@@ -0,0 +1,2 @@", "+test(\"two patients booking the same slot: one succeeds, one is offered other times\", ...);", "+// 10 scenarios in total")],
    ["test", "npm run test:integration -- --env staging", "ok", "Tests  64 passed (64)"],
  ]);

  trace("clinic/sec", "coding-model-m",
    "CARE-37: Check that patients can only see their own visits, and scan dependencies.", [
    ["command", "snyk test --severity-threshold=high", "ok", "0 critical, 0 high"],
    ["command", "GET /api/visits/8812 signed in as a different patient", "ok", "HTTP 404 Not Found (the visit is not disclosed)"],
  ]);

  trace("clinic/perf", "coding-model-m",
    "CARE-37: Measure booking page load time on staging. Target under 3 seconds.", [
    ["command", "lighthouse https://staging.lumen.example/book --preset=desktop", "ok", "Largest Contentful Paint: 1.8 s\nPerformance score: 96"],
  ]);

  for (const app of window.RELAY.apps) {
    for (const agent of app.agents) Object.assign(agent, T[`${app.id}/${agent.id}`] || {});
  }
})();
