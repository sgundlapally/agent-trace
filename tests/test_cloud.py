"""The hosted path, exercised against in-memory stand-ins for S3 and DynamoDB."""

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agent_trace import cli, cloud, publish
from agent_trace.adapter import read_log
from agent_trace.dynamo_store import DynamoStore
from agent_trace.pipeline import build
from agent_trace.store import SQLiteStore

RECORDED = cli.ROOT / "fixtures" / "recorded-multi-agent.jsonl"


class FakeDynamo:
    def __init__(self):
        self.rows, self.throttle_once = {}, False

    @staticmethod
    def key(item):
        return item["pk"]["S"], item["sk"]["S"]

    def put_item(self, TableName, Item):
        self.rows[self.key(Item)] = Item

    def get_item(self, TableName, Key, **_):
        found = self.rows.get(self.key(Key))
        return {"Item": found} if found else {}

    def query(self, TableName, ExpressionAttributeValues, ExclusiveStartKey=0, **_):
        pk = ExpressionAttributeValues[":pk"]["S"]
        rows = [v for (p, _), v in sorted(self.rows.items()) if p == pk]
        end = ExclusiveStartKey + 5  # small pages prove paging works
        page = {"Items": rows[ExclusiveStartKey:end]}
        if end < len(rows):
            page["LastEvaluatedKey"] = end
        return page

    def batch_write_item(self, RequestItems):
        (table, requests), = RequestItems.items()
        assert len(requests) <= 25
        if self.throttle_once:
            self.throttle_once = False
            return {"UnprocessedItems": RequestItems}
        for r in requests:
            if "PutRequest" in r:
                self.put_item(table, r["PutRequest"]["Item"])
            else:
                del self.rows[self.key(r["DeleteRequest"]["Key"])]
        return {"UnprocessedItems": {}}


class FakeS3:
    def __init__(self, body, demo="true"):
        self.body, self.demo = body, demo

    def get_object(self, Bucket, Key):
        return {"Body": io.BytesIO(self.body), "ContentLength": len(self.body), "Metadata": {"demo": self.demo}}


def by_id(rows):
    return sorted(rows, key=lambda r: r["id"])


class Store(unittest.TestCase):
    def setUp(self):
        self.db = FakeDynamo()
        self.store = DynamoStore(self.db, "t")
        self.runs, self.items = build(read_log(cli.DEMO))

    def test_empty_before_first_upload(self):
        self.assertEqual((self.store.list_items(), self.store.get_run("x")), ([], None))

    def test_matches_sqlite(self):
        self.db.throttle_once = True
        self.store.replace_all(self.runs, self.items)
        with tempfile.TemporaryDirectory() as d:
            local = SQLiteStore(Path(d) / "t.db")
            local.replace_all(self.runs, self.items)
            self.assertEqual(by_id(self.store.list_runs()), by_id(local.list_runs()))
            self.assertEqual(by_id(self.store.list_items()), by_id(local.list_items()))
            for r in self.runs:
                self.assertEqual(self.store.get_run(r.id), local.get_run(r.id))
            for i in self.items:
                self.assertEqual(self.store.get_item(i.id), local.get_item(i.id))

    def test_old_snapshots_are_cleaned_up(self):
        self.store.replace_all(self.runs, self.items)
        first = self.store.current()["snapshot"]
        for _ in range(2):
            self.store.replace_all(*build(read_log(RECORDED)))
        self.assertFalse(any(pk.startswith(first) for pk, _ in self.db.rows))
        self.assertEqual([i["key"] for i in self.store.list_items()], ["SHOP-201"])

    def test_failed_rebuild_keeps_old_data(self):
        self.store.replace_all(self.runs, self.items)
        self.runs[0].summary = "x" * 400_000
        with self.assertRaises(ValueError):
            self.store.replace_all(self.runs, [])
        self.assertEqual(len(self.store.list_items()), 3)


class Handlers(unittest.TestCase):
    def setUp(self):
        self.clients = {"dynamodb": FakeDynamo(), "s3": FakeS3(cli.DEMO.read_bytes())}
        for patch in (mock.patch.dict(cloud._clients, self.clients),
                      mock.patch.dict("os.environ", {"TABLE": "t", "BUCKET": "b"}),
                      mock.patch("builtins.print")):
            patch.start()
            self.addCleanup(patch.stop)

    def get(self, path, query=""):
        event = {"rawPath": path}
        if query:
            event["rawQueryString"] = query
        res = cloud.serve_api(event)
        return res["statusCode"], json.loads(res["body"])

    def test_upload_then_read(self):
        self.assertEqual(cloud.analyze_upload({})["items"], 3)
        _, listing = self.get("/api/items")
        self.assertTrue(listing["demo"])
        _, item = self.get(f"/api/items/{listing['items'][0]['id']}")
        self.assertEqual(self.get(f"/api/runs/{item['run_ids'][0]}")[0], 200)
        self.assertEqual(self.get("/api/runs/missing")[0], 404)
        self.assertEqual(self.get("/api/runs/" + "a" * 5000)[0], 404)

    def test_public_dashboard_is_read_only(self):
        cloud._clients["s3"] = FakeS3(RECORDED.read_bytes(), demo="false")
        cloud.analyze_upload({})
        code, dashboard = self.get("/api/dashboard")
        self.assertEqual(code, 200)
        self.assertTrue(dashboard["readOnly"])
        self.assertEqual(dashboard["apps"][0]["id"], "live")
        self.assertGreaterEqual(len(dashboard["apps"][0]["agents"]), 1)
        self.assertEqual(self.get("/api/session")[1], {"session": None, "readOnly": True})
        self.assertEqual(self.get("/api/costs", "group=agent")[1]["group"], "agent")
        self.assertEqual(self.get("/api/fleet")[0], 200)
        self.assertEqual(self.get("/api/alerts")[0], 200)
        self.assertEqual(self.get("/api/audit")[0], 200)
        self.assertEqual(self.get("/api/dependencies")[0], 200)

    def test_bad_upload_is_rejected(self):
        cloud.analyze_upload({})
        self.clients["s3"].body = b"garbage"
        with self.assertRaises(ValueError):
            cloud.analyze_upload({})
        self.assertEqual(len(self.get("/api/items")[1]["items"]), 3)


class Publish(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        self.out = self.dir / "up" / "traces.jsonl"

    def test_prepare_cleans_and_keeps_results(self):
        log = self.dir / "in.jsonl"
        text = RECORDED.read_text().replace("/repo", "/Users/someone/repo")
        extra = {"captured_at": "2026-12-30T00:00:00+00:00", "repo": "/Users/someone/repo",
                 "payload": {"hook_event_name": "postToolUse", "conversation_id": "c", "tool_name": "Shell",
                             "user_email": "a@b.c", "tool_input": {"command": "cat cfg"},
                             "tool_output": json.dumps({"output": 'password: "hunter2hunter2"', "exitCode": 0})}}
        log.write_text(text + json.dumps(extra) + "\n")
        runs, _ = publish.prepare([log], self.out)
        cleaned = self.out.read_text()
        for leaked in ("someone", "hunter2", "a@b.c"):
            self.assertNotIn(leaked, cleaned)
        self.assertEqual(runs[1].steps[0].target, "live-run/pricing.py")

    def test_publish_needs_confirmation_for_real_data(self):
        publish.prepare([RECORDED], self.out)
        with mock.patch("subprocess.run") as run:
            with self.assertRaises(ValueError):
                publish.publish(self.out, "b")
            run.assert_not_called()
            publish.publish(self.out, "b", confirm_public=True)
            self.assertIn("s3://b/incoming/traces.jsonl", run.call_args.args[0])
            publish.prepare([cli.DEMO], self.out, demo=True)
            publish.publish(self.out, "b")
            self.assertIn("demo=true", run.call_args.args[0])
