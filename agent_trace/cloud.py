"""The two AWS Lambda entry points.

analyze_upload: S3 calls this when a trace file is uploaded. It runs the same
                pipeline as the local app and saves the result in DynamoDB.
serve_api:      API Gateway calls this for every /api/ request.
"""

import json
import os
import tempfile
from pathlib import Path

from .api import route
from .dynamo_store import DynamoStore
from .pipeline import build_lines
from .public_fleet import read as read_fleet
from .public_fleet import snapshot_from_log

TRACE_KEY = "incoming/traces.jsonl"
MAX_UPLOAD = 10 * 1024 * 1024
_clients = {}


def client(name):
    # boto3 comes with Lambda. Importing it here keeps the local app
    # free of dependencies.
    if name not in _clients:
        import boto3
        _clients[name] = boto3.client(name)
    return _clients[name]


def store():
    return DynamoStore(client("dynamodb"), os.environ["TABLE"])


def analyze_upload(event, context=None):
    # Always read the latest file. S3 can deliver events twice or out of
    # order, and rebuilding from the current file gives the same answer.
    obj = client("s3").get_object(Bucket=os.environ["BUCKET"], Key=TRACE_KEY)
    if obj["ContentLength"] > MAX_UPLOAD:
        raise ValueError("Trace file is larger than 10 MB.")
    lines = obj["Body"].read().decode("utf-8").split("\n")
    runs, items = build_lines(lines, "traces.jsonl")
    catalog = any('"source": "catalog-agent"' in line or '"source":"catalog-agent"' in line for line in lines)
    if not runs and not catalog:
        raise ValueError("Trace file holds no runs. Keeping the previous data.")
    demo = obj.get("Metadata", {}).get("demo") == "true"
    with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as tmp:
        tmp.write("\n".join(lines))
        tmp_path = tmp.name
    try:
        fleet = snapshot_from_log(tmp_path)
    finally:
        Path(tmp_path).unlink(missing_ok=True)
    store().replace_all(runs, items, demo=demo, fleet=fleet)
    result = {"runs": len(runs), "items": len(items), "demo": demo}
    print(json.dumps(result))
    return result


def serve_api(event, context=None):
    db = store()
    path = event.get("rawPath", "")
    query = event.get("rawQueryString") or ""
    full = f"{path}?{query}" if query else path
    fleet = read_fleet(db.get_fleet(), full)
    if fleet:
        code, body = fleet
        return {
            "statusCode": code,
            "headers": {"Content-Type": "application/json; charset=utf-8",
                        "Cache-Control": "public, max-age=30"},
            "body": json.dumps(body),
        }
    demo = db.current()["demo"] if path in ("/api/items", "/api/runs") else False
    code, body = route(db, path, demo)
    return {
        "statusCode": code,
        "headers": {"Content-Type": "application/json; charset=utf-8",
                    "Cache-Control": "public, max-age=30"},
        "body": json.dumps(body),
    }
