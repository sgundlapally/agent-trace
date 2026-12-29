"""Read human acceptance from GitHub pull requests. Read-only."""

import json
import os
import re
import subprocess
from urllib.parse import quote
from urllib.request import Request, urlopen

from .analyze import seconds_between
from .model import Approval


def repo_slug(remote_url):
    """git@github.com:owner/name.git -> owner/name"""
    match = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?/?$", remote_url or "")
    return match.group(1) if match else None


def fetch(path):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "agent-trace"}
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    with urlopen(Request("https://api.github.com" + path, headers=headers), timeout=10) as resp:
        return json.load(resp)


def acceptance_for(slug, branch, after, fetch=fetch):
    """First approving review on the branch's pull request, else its merge."""
    owner = slug.split("/")[0]
    head = quote(f"{owner}:{branch}", safe="")
    pulls = fetch(f"/repos/{slug}/pulls?state=all&head={head}&per_page=20")
    for pr in sorted(pulls, key=lambda p: p["created_at"]):
        if pr.get("closed_at") and seconds_between(after, pr["closed_at"]) < 0:
            continue  # an older pull request that reused the branch name
        reviews = fetch(f"/repos/{slug}/pulls/{pr['number']}/reviews?per_page=100")
        for review in reviews:
            at = review.get("submitted_at")
            if review.get("state") == "APPROVED" and at and seconds_between(after, at) >= 0:
                return Approval((review.get("user") or {}).get("login"), "approved", at,
                                "pull request review", pr["html_url"])
        if pr.get("merged_at") and seconds_between(after, pr["merged_at"]) >= 0:
            full = fetch(f"/repos/{slug}/pulls/{pr['number']}")
            return Approval((full.get("merged_by") or {}).get("login"), "merged",
                            pr["merged_at"], "pull request merge", pr["html_url"])
        return None
    return None


def remote_slug(repo):
    result = subprocess.run(["git", "-C", repo, "remote", "get-url", "origin"],
                            capture_output=True, text=True)
    return repo_slug(result.stdout.strip()) if result.returncode == 0 else None
