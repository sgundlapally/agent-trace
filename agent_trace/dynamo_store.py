"""A TraceStore backed by one DynamoDB table.

Each API route is answered with one read, because every answer is stored
ready-made:

    pk              sk      body
    current         current which snapshot is live, and whether it is demo data
    <snap>#runs     <id>    run summary
    <snap>#run      <id>    full run with steps
    <snap>#items    <id>    work item
    <snap>#item     <id>    work item with its run summaries
    <snap>#fleet    snapshot  read-only fleet answers for the public dashboard

DynamoDB has no cheap way to swap a whole table at once. So a rebuild writes
a new snapshot first and only then moves the `current` pointer. Readers see
either the old data or the new data, never a half-written mix.
"""

import json
import time
import uuid
from dataclasses import asdict

from .store import TraceStore, summarize

KINDS = ("runs", "run", "items", "item", "fleet")
MAX_BODY = 350_000  # DynamoDB rejects items over 400 KB


def _s(value):
    return {"S": value}


def _row(pk, sk, body):
    return {"pk": _s(pk), "sk": _s(sk), "body": _s(body)}


class DynamoStore(TraceStore):
    def __init__(self, client, table):
        self.client, self.table = client, table

    # --- low-level helpers ---
    def _get(self, pk, sk):
        found = self.client.get_item(TableName=self.table, Key={"pk": _s(pk), "sk": _s(sk)},
                                     ConsistentRead=True).get("Item")
        return json.loads(found["body"]["S"]) if found else None

    def _query(self, pk):
        args = {"TableName": self.table, "KeyConditionExpression": "pk = :pk",
                "ExpressionAttributeValues": {":pk": _s(pk)}, "ConsistentRead": True}
        rows = []
        while True:
            page = self.client.query(**args)
            rows += page.get("Items", [])
            if "LastEvaluatedKey" not in page:
                return rows
            args["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    def _batch(self, requests):
        for start in range(0, len(requests), 25):  # DynamoDB's batch limit
            pending = {self.table: requests[start:start + 25]}
            for attempt in range(8):
                pending = self.client.batch_write_item(RequestItems=pending).get("UnprocessedItems")
                if not pending:
                    break
                time.sleep(0.05 * 2 ** attempt)
            else:
                raise RuntimeError("DynamoDB did not accept every write.")

    def current(self):
        return self._get("current", "current") or {"snapshot": None, "previous": None, "demo": False}

    # --- TraceStore ---
    def replace_all(self, runs, items=(), demo=False, fleet=None):
        snapshot = uuid.uuid4().hex
        full = {r.id: asdict(r) for r in runs}
        summaries = {k: summarize(v) for k, v in full.items()}
        rows = []

        def add(kind, key, value):
            body = json.dumps(value)
            if len(body.encode()) > MAX_BODY:
                raise ValueError(f"{kind} {key} is too large for DynamoDB.")
            rows.append({"PutRequest": {"Item": _row(f"{snapshot}#{kind}", key, body)}})

        for key in full:
            add("runs", key, summaries[key])
            add("run", key, full[key])
        for item in {i.id: asdict(i) for i in items}.values():
            add("items", item["id"], item)
            add("item", item["id"], {**item, "runs": [summaries[r] for r in item["run_ids"]]})
        if fleet:
            add("fleet", "snapshot", fleet)

        old = self.current()
        self._batch(rows)
        pointer = {"snapshot": snapshot, "previous": old["snapshot"], "demo": demo}
        self.client.put_item(TableName=self.table, Item=_row("current", "current", json.dumps(pointer)))

        # Keep one older snapshot for readers that are mid-request.
        if old["previous"]:
            self._batch([{"DeleteRequest": {"Key": {"pk": r["pk"], "sk": r["sk"]}}}
                         for kind in KINDS for r in self._query(f"{old['previous']}#{kind}")])

    def _list(self, kind):
        snapshot = self.current()["snapshot"]
        if not snapshot:
            return []
        rows = [json.loads(r["body"]["S"]) for r in self._query(f"{snapshot}#{kind}")]
        return sorted(rows, key=lambda r: r["started_at"], reverse=True)

    def _one(self, kind, key):
        snapshot = self.current()["snapshot"]
        return self._get(f"{snapshot}#{kind}", key) if snapshot else None

    def list_runs(self):
        return self._list("runs")

    def get_run(self, run_id):
        return self._one("run", run_id)

    def list_items(self):
        return self._list("items")

    def get_item(self, item_id):
        return self._one("item", item_id)

    def get_fleet(self):
        return self._one("fleet", "snapshot")
