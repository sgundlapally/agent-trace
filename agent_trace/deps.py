"""Dependency edges recorded from evidence, not declared by hand.

A run that reads or installs another app's published output creates an edge.
"""


def published_index(apps):
    """Map artifact name or path prefix to the app that publishes it."""
    index = []
    for app in apps:
        for artifact in app.get("published") or []:
            index.append((artifact, app["id"]))
    return index


def match_artifact(target, index, consumer_id):
    if not target:
        return None
    for artifact, provider in index:
        if provider == consumer_id:
            continue
        if target == artifact or target.startswith(artifact.rstrip("/") + "/") or artifact in target:
            return provider, artifact
    return None


def edges_from_runs(apps, runs):
    """Return dependency records inferred from reads and installs."""
    index = published_index(apps)
    found = {}
    for run in runs:
        for step in run.get("steps") or []:
            if step.get("kind") not in ("read", "command"):
                continue
            hit = match_artifact(step.get("target"), index, run.get("app_id"))
            if not hit:
                continue
            provider, artifact = hit
            key = (run["app_id"], provider, artifact)
            if key not in found:
                found[key] = {
                    "consumer_app": run["app_id"],
                    "provider_app": provider,
                    "artifact": artifact,
                    "version": run.get("consumed_version") or next(
                        (a.get("release", {}).get("environments", [{}])[-1].get("version")
                         for a in apps if a["id"] == provider), None),
                    "first_seen": step.get("at") or run.get("started_at"),
                    "run_id": run["id"],
                }
    return list(found.values())


def consumed_failing(release, dependencies, apps):
    """True when this release consumed a provider release that is failing."""
    by_id = {a["id"]: a for a in apps}
    for edge in dependencies:
        if edge["consumer_app"] != release["app_id"]:
            continue
        provider = by_id.get(edge["provider_app"])
        if not provider:
            continue
        consumed = edge.get("version")
        staging = next((e for e in provider.get("release", {}).get("environments", [])
                        if e["name"] == "Staging"), None)
        if staging and staging.get("state") == "fail" and consumed and consumed == staging.get("version"):
            return provider, edge
        if provider.get("release", {}).get("failing_version") and consumed == provider["release"]["failing_version"]:
            return provider, edge
    return None
