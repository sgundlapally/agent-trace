"""Generates fixtures/demo.jsonl, a synthetic demo in the Grok Build hook format.

The demo goes through the same adapter, rules, and linking as live data.
Regenerate with: python3 fixtures/make_demo.py
"""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = "/demo/shop"
events = []
clock = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
counter = 0


def uid(prefix):
    global counter
    counter += 1
    return f"{prefix}-{counter}"


def emit(session, branch, event, wait=20, **payload):
    global clock
    clock += timedelta(seconds=wait)
    payload = {"conversation_id": session, "generation_id": session, "hook_event_name": event, **payload}
    events.append({"captured_at": clock.isoformat(), "repo": REPO, "branch": branch,
                   "commit": None, "payload": payload})


class Agent:
    def __init__(self, session, branch):
        self.session, self.branch = session, branch

    def read(self, path):
        emit(self.session, self.branch, "postToolUse", tool_name="Read", duration=40,
             tool_use_id=uid("t"), tool_input={"file_path": f"{REPO}/{path}"})
        return self

    def edit(self, path, old, new):
        emit(self.session, self.branch, "afterFileEdit", wait=90, file_path=f"{REPO}/{path}",
             edits=[{"old_string": old, "new_string": new}])
        return self

    def cmd(self, command, output, code=0):
        emit(self.session, self.branch, "postToolUse", wait=45, tool_name="Shell", duration=1800,
             tool_use_id=uid("t"), tool_input={"command": command},
             tool_output=json.dumps({"output": output, "exitCode": code}))
        return self

    def passes(self, n):
        return self.cmd("pytest -q", f"{'.' * n}\n{n} passed in 0.42s")

    def fails(self, test, message, n):
        return self.cmd("pytest -q", f"FAILED {test} - {message}\n1 failed, {n} passed in 0.51s", 1)


def start(branch, prompt):
    agent = Agent(uid("conv"), branch)
    emit(agent.session, branch, "beforeSubmitPrompt", wait=300, prompt=prompt)
    return agent


def stop(agent, status="completed"):
    emit(agent.session, agent.branch, "stop", status=status, loop_count=0)


def delegate(parent, kind, title, work, summary, status="completed"):
    child = Agent(uid("sub"), parent.branch)
    task = f"{title}. Report back when done."
    emit(parent.session, parent.branch, "subagentStart", subagent_id=child.session, subagent_type=kind,
         task=task, description=title, parent_conversation_id=parent.session, tool_call_id=uid("call"))
    work(child)
    emit(parent.session, parent.branch, "subagentStop", subagent_type=kind, status=status,
         task=task, description=title, summary=summary)


def approve(branch, reviewer):
    emit("", branch, "approval", wait=1500, reviewer=reviewer, decision="approved", source="pull request review")


# 1. Clean path. One coordinator delegates every stage.
lead = start("feature/gift-cards", "SHOP-101: Let customers pay with gift cards")
delegate(lead, "requirements-agent", "Write gift card requirements",
         lambda a: a.read("docs/checkout.md").edit("docs/requirements/gift-cards.md", "",
                   "- A gift card can cover part of an order.\n- Expired cards are rejected."),
         "Wrote two acceptance criteria.")
delegate(lead, "design-agent", "Design gift card redemption",
         lambda a: a.read("docs/requirements/gift-cards.md").edit("docs/design/gift-cards.md", "",
                   "Add GiftCardService.redeem(code, amount)."),
         "Proposed a GiftCardService.")
delegate(lead, "generalPurpose", "Implement gift card redemption",
         lambda a: a.read("docs/design/gift-cards.md").edit("src/gift_cards.py", "",
                   "def redeem(card, amount):\n    return min(card.balance, amount)").passes(8),
         "Added redeem().")
delegate(lead, "qa-agent", "Test partial payments",
         lambda a: a.edit("tests/test_gift_cards.py", "", "def test_partial(): ...").passes(11),
         "All 11 tests pass.")
delegate(lead, "review-agent", "Review gift card changes",
         lambda a: a.read("src/gift_cards.py").cmd("git diff --stat main", " src/gift_cards.py | 24 +++"),
         "No blocking issues.")
stop(lead)
approve(lead.branch, "demo-reviewer")
rel = start("main", "SHOP-101: Release gift card payments")
rel.edit("CHANGELOG.md", "", "## 2.4.0\n- Gift card payments").cmd("./scripts/deploy.sh", "Deployed 2.4.0")
stop(rel)

# 2. Test failure handed back for rework. Separate agents share a ticket or branch.
b = "feature/discount-fix"
a = start("main", "SHOP-102: Fix percentage discounts at checkout")
a.edit("docs/requirements/discounts.md", "", "Discounts are percentages between 0 and 100.")
stop(a)
a = start(b, "SHOP-102: Design the discount calculation")
a.read("src/pricing.py").edit("docs/design/discounts.md", "", "total = subtotal * (1 - pct / 100)")
stop(a)
a = start(b, "Apply discounts as a percentage")
a.read("src/pricing.py").edit("src/pricing.py", "return subtotal - pct", "return subtotal * (1 - pct / 100)").passes(5)
stop(a)
a = start(b, "SHOP-102: Verify discount limits")
a.read("src/pricing.py").fails("tests/test_pricing.py::test_over_100", "DID NOT RAISE ValueError", 6)
stop(a)
a = start(b, "Reject discounts above 100 percent")
a.edit("src/pricing.py", "", "if pct > 100:\n    raise ValueError('discount too high')").passes(7)
stop(a)
a = start(b, "SHOP-102: Verify discount limits again")
a.passes(7)
stop(a)
a = start(b, "Review the discount fix")
a.read("src/pricing.py")
stop(a)
approve(b, "demo-reviewer")

# 3. Blocked in testing.
lead = start("feature/order-export", "SHOP-103: Export order history to CSV")
delegate(lead, "requirements-agent", "Write export requirements",
         lambda a: a.edit("docs/requirements/export.md", "", "Customers can download 12 months of orders."),
         "Wrote the export requirement.")
delegate(lead, "design-agent", "Design the CSV export",
         lambda a: a.edit("docs/design/export.md", "", "Stream rows from /orders/export."),
         "Chose a streaming endpoint.")
delegate(lead, "generalPurpose", "Implement CSV export",
         lambda a: a.edit("src/export.py", "", "def export(orders):\n    return to_csv(orders)").passes(4),
         "Added the export endpoint.")
delegate(lead, "qa-agent", "Test export with special characters",
         lambda a: a.fails("tests/test_export.py::test_commas", "AssertionError: 6 columns != 5", 4)
         .edit("tests/test_export.py", "rows = load()", "rows = load(quote=True)")
         .fails("tests/test_export.py::test_commas", "AssertionError: 6 columns != 5", 4),
         "Commas in addresses still break the CSV.")
stop(lead)

Path(__file__).with_name("demo.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
