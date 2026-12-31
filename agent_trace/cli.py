"""Command line: python3 -m agent_trace <command>"""

import argparse
import json
import shlex
import sys
import threading
from pathlib import Path

from . import github
from . import publish
from .catalog_live import merge_catalog
from .fleet_store import FleetStore
from .live import load_live
from .pipeline import sync
from .seed import load_demo
from .server import make_server
from .store import SQLiteStore

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / ".data"
EVENTS = DATA / "events.jsonl"
CATALOG_EVENTS = DATA / "catalog-events.jsonl"
MODEL_BOARD_EVENTS = Path.home() / "model-board" / ".data" / "events.jsonl"
APPROVALS = DATA / "approvals.jsonl"


def catalog_event_paths():
    return [path for path in (CATALOG_EVENTS, MODEL_BOARD_EVENTS) if path.exists()]


UPLOAD = DATA / "upload" / "traces.jsonl"
DEMO = ROOT / "fixtures" / "demo.jsonl"
CAPTURE = Path(__file__).resolve().parent / "capture.py"
HOOK_EVENTS = ["beforeSubmitPrompt", "postToolUse", "postToolUseFailure",
               "afterFileEdit", "afterShellExecution", "subagentStart", "subagentStop", "stop"]


def _ours(entry):
    return str(CAPTURE) in entry.get("command", "")


def edit_hooks(repo, install, config_file=".cursor/hooks.json"):
    """Add or remove our hooks and leave any other hooks untouched."""
    repo = Path(repo).expanduser().resolve()
    if not repo.is_dir():
        sys.exit(f"No such folder: {repo}")
    config_path = repo / config_file
    config = json.loads(config_path.read_text()) if config_path.exists() else {"version": 1}
    hooks = config.setdefault("hooks", {})
    for event in list(hooks):
        hooks[event] = [h for h in hooks[event] if not _ours(h)]
        if not hooks[event]:
            del hooks[event]
    if install:
        command = shlex.join([sys.executable, str(CAPTURE), str(EVENTS)])
        for event in HOOK_EVENTS:
            hooks.setdefault(event, []).append({"command": command, "timeout": 5})
    if hooks:
        config_path.parent.mkdir(exist_ok=True)
        config_path.write_text(json.dumps(config, indent=2) + "\n")
    elif config_path.exists():
        config_path.unlink()


def load(demo):
    store = SQLiteStore(DATA / ("demo.db" if demo else "traces.db"))
    logs = [DEMO] if demo else [p for p in (EVENTS, APPROVALS, *catalog_event_paths()) if p.exists()]
    return store, sync(logs, store), logs


def sync_github(runs):
    found = []
    for run in runs:
        if run.approval or not run.ended_at or not run.branch:
            continue
        slug = github.remote_slug(run.repo)
        if not slug:
            continue
        try:
            approval = github.acceptance_for(slug, run.branch, run.ended_at)
        except OSError as error:
            print(f"GitHub lookup failed for {slug}: {error}")
            continue
        if approval:
            found.append({"captured_at": approval.at, "repo": run.repo, "branch": run.branch,
                          "payload": {"hook_event_name": "approval", "reviewer": approval.reviewer,
                                      "decision": approval.decision, "source": approval.source}})
    if found:
        with open(APPROVALS, "a") as f:
            f.writelines(json.dumps(r) + "\n" for r in found)
    print(f"Found {len(found)} new acceptance(s) on GitHub.")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="agent_trace", description="Follow work items across AI agents.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name, text in [("install", "start recording a repo"), ("uninstall", "stop recording a repo")]:
        sub.add_parser(name, help=text).add_argument("repo")
    sub.add_parser("github", help="look up pull request acceptance")
    sub.add_parser("collect", help="send buffered events to the local ingest API")
    cmd = sub.add_parser("prepare", help="clean a log for the hosted site")
    cmd.add_argument("logs", nargs="*", help="log files (default: your captured runs)")
    cmd.add_argument("--demo", action="store_true", help="use the sample runs")
    cmd = sub.add_parser("publish", help="upload the prepared log to AWS")
    cmd.add_argument("--bucket", required=True)
    cmd.add_argument("--confirm-public", action="store_true", help="you have reviewed the file")
    for name, text in [("list", "print work items and their runs"), ("serve", "open the viewer"), ("export", "save one run as JSON")]:
        cmd = sub.add_parser(name, help=text)
        cmd.add_argument("--demo", action="store_true", help="use the sample runs")
        if name == "serve":
            cmd.add_argument("--port", type=int, default=8765)
        if name == "export":
            cmd.add_argument("run_id")
    args = parser.parse_args(argv)

    if args.cmd in ("install", "uninstall"):
        edit_hooks(args.repo, args.cmd == "install")
        verb = "Recording" if args.cmd == "install" else "Stopped recording"
        return print(f"{verb} agent runs in {args.repo}")
    if args.cmd == "github":
        return sync_github(load(False)[1])
    if args.cmd == "collect":
        from .collector import drain
        buffer = DATA / "buffer.jsonl"
        print(drain(buffer, "http://127.0.0.1:8765/api/ingest"))
        return
    if args.cmd in ("prepare", "publish"):
        try:
            if args.cmd == "publish":
                publish.publish(UPLOAD, args.bucket, args.confirm_public)
                return print("Uploaded. The site updates within about a minute.")
            logs = [DEMO] if args.demo else args.logs or [p for p in (EVENTS, APPROVALS, *catalog_event_paths()) if p.exists()]
            runs, items = publish.prepare(logs, UPLOAD, args.demo)
        except (ValueError, OSError) as error:
            sys.exit(str(error))
        for item in items:
            print(f"{item.status:<16} {item.key or '-':<10} {item.title}")
        return print(f"Prepared {len(runs)} runs in {UPLOAD}")

    store, _, logs = load(args.demo)
    if args.cmd == "list":
        for item in store.list_items():
            print(f"{item['status']:<16} {item['key'] or '-':<10} {item['title']}")
            for run in store.get_item(item["id"])["runs"]:
                print(f"    {run['id']}  {run['stage']:<13} {run['outcome']:<10} {run['agent']}")
    elif args.cmd == "export":
        run = store.get_run(args.run_id)
        if not run:
            sys.exit("No run with that id.")
        print(json.dumps(run, indent=2))
    elif args.cmd == "serve":
        lock = threading.Lock()

        fleet = FleetStore(DATA / ("fleet-demo.db" if args.demo else "fleet.db"))
        if args.demo:
            load_demo(fleet)
        else:
            load_live(fleet, logs)
            merge_catalog(fleet, catalog_event_paths())

        def refresh():
            with lock:
                sync(logs, store)
                if not args.demo:
                    load_live(fleet, logs)
                    merge_catalog(fleet, catalog_event_paths())

        server = make_server(store, args.port, refresh, args.demo, fleet)
        print(f"Viewer running at http://127.0.0.1:{args.port}  (Ctrl+C to stop)", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
