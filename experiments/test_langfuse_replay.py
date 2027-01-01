"""Offline telemetry regressions using the real mocked MB-001 runner."""
import json
import os
import unittest
from unittest.mock import patch

import langfuse_replay as lf
import test_mb001


class TelemetryTest(unittest.TestCase):
    def setUp(self):
        self.runner = test_mb001.RunnerTest()
        self.runner.setUp()
        self.addCleanup(self.runner.doCleanups)
        self.runner.run_hosted()
        self.out = self.runner.out
        self.directory = self.out / "langfuse"
        self.directory.mkdir()
        self.target = ("https://example.invalid", "pk-test", "sk-test")

    def test_metadata_only_stable_plan_and_ids(self):
        checkpoint = self.out / "model-0.jsonl"
        rows = [json.loads(line) for line in checkpoint.read_text().splitlines()]
        rows[0]["response"] = "DO-NOT-EXPORT-PRIVATE-ANSWER"
        checkpoint.write_text("".join(json.dumps(row) + "\n" for row in rows))
        before = checkpoint.read_bytes()
        with patch.object(lf, "send_otlp", side_effect=AssertionError), patch.object(lf.mb001, "hosted", side_effect=AssertionError):
            plan = lf.build_plan(self.out)
            self.assertEqual(plan, lf.build_plan(self.out))
        self.assertEqual(len(plan["traces"]), 40)
        self.assertEqual(len({r["trace_id"] for r in plan["traces"]}), 40)
        self.assertEqual(len({r["external_run_id"] for r in plan["traces"]}), 2)
        encoded = json.dumps(plan)
        self.assertNotIn("DO-NOT-EXPORT-PRIVATE-ANSWER", encoded)
        self.assertNotIn("What is 17 times 6?", encoded)
        self.assertNotIn("generation_id", encoded)
        self.assertNotIn("sk-test", encoded)
        self.assertIn("discovery-unverified", encoded)
        self.assertEqual(before, checkpoint.read_bytes())
        self.assertEqual(len(self.runner.calls), 40)

    def test_partial_resume_keeps_ids_and_payload(self):
        full = lf.build_plan(self.out)
        path = self.out / "model-1.jsonl"
        original = path.read_text()
        path.write_text("\n".join(original.splitlines()[:-3]) + "\n")
        partial = lf.build_plan(self.out)
        self.assertEqual(len(partial["traces"]), 37)
        self.assertEqual(partial["traces"], full["traces"][:37])
        path.write_text(original)
        self.assertEqual(full, lf.build_plan(self.out))

    def test_delivered_rows_skipped_and_target_bound(self):
        calls = []
        plan = lf.build_plan(self.out)
        self.assertEqual(lf.dispatch(plan, self.directory, self.target, lambda _t, payload: calls.append(payload)), 40)
        self.assertEqual(lf.dispatch(plan, self.directory, self.target, lambda *_: self.fail("duplicate send")), 0)
        self.assertEqual(len(calls), 40)
        self.assertNotIn("sk-test", (self.directory / "ledger.json").read_text())
        with self.assertRaisesRegex(ValueError, "another project"):
            lf.dispatch(plan, self.directory, ("https://different.invalid", "pk-test", "sk-test"), lambda *_: self.fail("wrong project"))

    def test_uncertain_transport_reconciled_before_resume(self):
        plan = lf.build_plan(self.out)
        def fail(*_):
            raise TimeoutError("synthetic network failure")
        with self.assertRaises(TimeoutError):
            lf.dispatch(plan, self.directory, self.target, fail)
        with self.assertRaisesRegex(ValueError, "Unresolved"):
            lf.dispatch(plan, self.directory, self.target, lambda *_: self.fail("blind retry"))
        trace_id = plan["traces"][0]["trace_id"]
        lf.reconcile(self.directory, trace_id, delivered=True)
        self.assertEqual(lf.dispatch(plan, self.directory, self.target, lambda *_: None), 39)

    def test_changed_delivered_payload_fails_before_dispatch(self):
        plan = lf.build_plan(self.out)
        lf.dispatch(plan, self.directory, self.target, lambda *_: None)
        plan["traces"][0]["payload"]["resourceSpans"][0]["scopeSpans"][0]["spans"][0]["name"] = "changed"
        with self.assertRaisesRegex(ValueError, "changed"):
            lf.dispatch(plan, self.directory, self.target, lambda *_: self.fail("changed trace"))

    def test_send_requires_explicit_secure_configuration(self):
        with patch.dict(os.environ, {"LANGFUSE_BASE_URL": "http://example.invalid", "LANGFUSE_PUBLIC_KEY": "pk", "LANGFUSE_SECRET_KEY": "sk"}):
            with self.assertRaises(ValueError):
                lf.target_from_env()
        with patch.dict(os.environ, {"LANGFUSE_BASE_URL": "https://example.invalid", "LANGFUSE_PUBLIC_KEY": "pk", "LANGFUSE_SECRET_KEY": "sk"}):
            self.assertEqual(lf.target_from_env(), ("https://example.invalid", "pk", "sk"))

    def test_cli_plan_and_review_required_before_send(self):
        with patch("sys.argv", ["langfuse_replay", str(self.out), "--plan"]), patch.object(lf, "target_from_env", side_effect=AssertionError):
            lf.main()
        plan_path = self.directory / "plan.json"
        self.assertEqual(len(json.loads(plan_path.read_text())["traces"]), 40)
        plan_path.unlink()
        with patch("sys.argv", ["langfuse_replay", str(self.out), "--send"]), patch.object(lf, "target_from_env", side_effect=AssertionError):
            with self.assertRaises(SystemExit):
                lf.main()

    def test_explicit_partial_success_rejected(self):
        class Response:
            status = 200
            def __enter__(self):
                return self
            def __exit__(self, *_):
                pass
            def read(self, _):
                return b'{"partialSuccess":{"rejectedSpans":"1"}}'
        class Opener:
            def open(self, req, timeout):
                self.request = req
                return Response()
        opener = Opener()
        with patch.object(lf, "build_opener", return_value=opener):
            with self.assertRaises(ValueError):
                lf.send_otlp(self.target, {})
        self.assertEqual(opener.request.full_url, "https://example.invalid/api/public/otel/v1/traces")
        self.assertEqual(opener.request.get_header("X-langfuse-ingestion-version"), "4")


if __name__ == "__main__":
    unittest.main()
