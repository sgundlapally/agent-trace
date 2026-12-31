"""Prepare a trace file on your machine and upload it to the hosted demo.

Anything uploaded is visible to everyone on the public site, so this takes
two steps: `prepare` writes a cleaned file you can read, and `publish`
uploads exactly that file.
"""

import json
import os
import re
import subprocess
from pathlib import Path

from .adapter import read_log
from .capture import DROPPED_FIELDS
from .cloud import MAX_UPLOAD, TRACE_KEY
from .pipeline import build
from .redact import redact
from .transcripts import fill_gaps

HOME = re.compile(r"/(?:Users|home)/[^/\s\"'`]+")


def clean(value):
    """Mask secrets and hide the user name in home folder paths."""
    if isinstance(value, dict):
        return {k: clean(v) for k, v in value.items() if k not in DROPPED_FIELDS}
    if isinstance(value, list):
        return [clean(v) for v in value]
    if not isinstance(value, str):
        return value
    # tool_output is JSON inside a string. Clean its contents directly.
    if value.startswith("{"):
        try:
            inner = json.loads(value)
            return json.dumps(clean(inner))
        except ValueError:
            pass
    return HOME.sub("/home/user", redact(value))


def prepare(logs, out, demo=False):
    records = [item for path in logs for item in read_log(path)]
    # Lambda cannot see local transcripts, so fill the gaps here.
    cleaned = [(ref, clean(record)) for ref, record in fill_gaps(records)]
    catalog = []
    for path in logs:
        path = Path(path)
        if not path.exists():
            continue
        for line in path.read_text().splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get("source") == "catalog-agent":
                catalog.append(clean(event))
    runs, items = build(cleaned, catalog)
    if not runs and not catalog:
        raise ValueError("No agent runs found in that log.")
    text = "".join(json.dumps(record) + "\n" for _, record in cleaned)
    text += "".join(json.dumps(event) + "\n" for event in catalog)
    if len(text.encode()) > MAX_UPLOAD:
        raise ValueError("The prepared file is larger than 10 MB.")
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    out.with_suffix(".demo").unlink(missing_ok=True)
    if demo:
        out.with_suffix(".demo").touch()
    return runs, items


def publish(path, bucket, confirm_public=False):
    path = Path(path)
    if not path.exists():
        raise ValueError("Nothing to publish. Run `prepare` first.")
    demo = path.with_suffix(".demo").exists()
    if not demo and not confirm_public:
        raise ValueError(f"Read {path} first. Everyone will be able to see it. "
                         "Then run this again with --confirm-public.")
    command = ["aws", "s3", "cp", str(path), f"s3://{bucket}/{TRACE_KEY}",
               "--metadata", f"demo={'true' if demo else 'false'}"]
    try:
        subprocess.run(command, check=True)
    except FileNotFoundError:
        raise ValueError("The AWS CLI is not installed.") from None
    except subprocess.CalledProcessError:
        raise ValueError("Upload failed.") from None
