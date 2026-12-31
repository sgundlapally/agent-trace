"""Alert conditions. They use the same status rules as the fleet view."""

from .status import decide, thresholds


def drift_findings(run):
    findings = []
    allowed = run.get("allowed_paths") or []
    for path in run.get("edited_paths") or []:
        if allowed and not any(path == p or path.startswith(p.rstrip("/") + "/") or p in path for p in allowed):
            findings.append(("drift_path", "warning", f"Edited {path}, which is outside the paths this task allows."))
    allow = run.get("command_allowlist")
    for command in run.get("commands") or []:
        if allow and not any(command == a or command.startswith(a) for a in allow):
            findings.append(("drift_command", "warning", f"Ran `{command}`, which is outside the command allowlist."))
    limits = thresholds(run.get("role"))
    if (run.get("retries") or 0) > limits["retries"]:
        findings.append(("drift_retry", "warning", "The same step failed past the retry limit."))
    if run.get("cost") is not None and run.get("budget") is not None and run["cost"] > run["budget"]:
        findings.append(("drift_budget", "critical", f"Spend {run['cost']} passed the budget of {run['budget']}."))
    return findings


def alerts_for(run, now):
    """Open alerts implied by this run's current state."""
    status, reason = decide(run, now)
    found = []
    if status == "stuck":
        found.append(_alert(run, "stuck", "critical", reason, now))
    elif status in ("failed", "killed"):
        found.append(_alert(run, "failed", "critical", reason, now))
    grouped = {}
    for rule, severity, detail in drift_findings(run):
        current = grouped.get(rule)
        if not current:
            grouped[rule] = [severity, [detail]]
            continue
        if severity == "critical":
            current[0] = "critical"
        current[1].append(detail)
    for rule, (severity, details) in grouped.items():
        detail = details[0] if len(details) == 1 else f"{len(details)} findings: " + " ".join(details)
        found.append(_alert(run, rule, severity, detail, now))
    return found, status, reason


def _alert(run, rule, severity, detail, now):
    return {
        "id": f"{run['id']}:{rule}",
        "rule": rule,
        "severity": severity,
        "run_id": run["id"],
        "app_id": run.get("app_id"),
        "release_id": run.get("release_id"),
        "detail": detail,
        "opened_at": now,
        "acknowledged_by": None,
        "acknowledged_at": None,
        "resolved_at": None,
        "trace": f"#app/{run.get('app_id')}/agent/{run['id']}",
    }


def dependency_alerts(apps, dependencies, now):
    """Downstream apps with an open release hear about an upstream failure."""
    by_id = {a["id"]: a for a in apps}
    found = []
    for edge in dependencies:
        provider = by_id.get(edge["provider_app"])
        consumer = by_id.get(edge["consumer_app"])
        if not provider or not consumer:
            continue
        staging = next((e for e in provider.get("release", {}).get("environments", []) if e["name"] == "Staging"), None)
        open_release = consumer.get("release", {}).get("environments", [])
        production = next((e for e in open_release if e["name"] == "Production"), None)
        consumer_open = production and production.get("state") != "pass"
        if staging and staging.get("state") == "fail" and consumer_open:
            found.append({
                "id": f"dep:{consumer['id']}:{provider['id']}",
                "rule": "dependency",
                "severity": "critical",
                "run_id": edge.get("run_id"),
                "app_id": consumer["id"],
                "release_id": consumer.get("release", {}).get("id"),
                "detail": f"{provider['name']} staging failed. {consumer['name']} has an open release that consumes {edge['artifact']}.",
                "opened_at": now,
                "acknowledged_by": None,
                "acknowledged_at": None,
                "resolved_at": None,
                "trace": f"#app/{consumer['id']}",
            })
    return found
