"""Offline regression tests; no actual network or paid inference."""
import json
import os
from decimal import Decimal
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import mb001 as m


class RunnerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name) / "run"
        self.models = ["vendor/model-a", "vendor/model-b"]
        self.calls = []
        self.budget = Decimal("1")

    def hosted(self, route, body=None):
        if route == "models":
            return {"data": [
                {"id": self.models[0], "supported_parameters": ["temperature", "max_tokens", "seed"]},
                {"id": self.models[1], "supported_parameters": ["temperature", "max_tokens"]}]}
        if route == "key":
            return {"data": {"limit": 1, "limit_remaining": 1, "limit_reset": None}}
        assert route == "chat/completions"
        self.calls.append(body)
        return {"model": body["model"], "id": f"gen-{len(self.calls)}", "provider": "Test",
                "choices": [{"message": {"content": "answer"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12,
                          "cost": .001}}

    def run_hosted(self):
        with patch.object(m, "hosted", side_effect=self.hosted):
            m.run(self.out, True, "openrouter", self.models, self.budget)

    def test_plan_has_no_network(self):
        with patch.object(m, "hosted", side_effect=AssertionError), patch.object(m, "api", side_effect=AssertionError):
            m.run(self.out, False, "openrouter", self.models, self.budget)
        self.assertEqual(len(json.loads((self.out / "cases.json").read_text())), 20)
        self.assertFalse((self.out / "manifest.json").exists())

    def test_hosted_40_seed_usage_resume_export(self):
        self.run_hosted()
        self.assertEqual(len(self.calls), 40)
        self.assertEqual(self.calls[0]["seed"], 17)
        self.assertNotIn("seed", self.calls[-1])
        self.assertEqual(self.calls[0]["temperature"], 0)
        self.assertEqual(self.calls[0]["max_tokens"], 160)
        self.assertTrue(self.calls[0]["provider"]["require_parameters"])
        self.run_hosted()
        self.assertEqual(len(self.calls), 40)
        for i in range(2):
            rows = [json.loads(x) for x in (self.out / "evalxiety" / f"traces.model-{i}.jsonl").read_text().splitlines()]
            self.assertEqual(len(rows), 20)
            self.assertEqual(len({r["case_id"] for r in rows}), 20)
            self.assertEqual(rows[0]["cost_usd"], .001)
            self.assertEqual(rows[0]["metadata"]["provider"], "Test")
            for row in rows:
                provenance = row["metadata"]["evalxiety_evidence"]
                self.assertEqual(provenance["version"], "mb001-evidence-v1")
                self.assertEqual(provenance["evidence_stage"], "discovery")
                self.assertEqual(provenance["execution_origin"], "unverified")
                self.assertEqual(provenance["source_trace_id"], provenance["external_run_id"] + ":" + row["case_id"])
            self.assertEqual(len({r["metadata"]["evalxiety_evidence"]["external_run_id"] for r in rows}), 1)
        paths = [self.out / "evalxiety" / f"traces.model-{i}.jsonl" for i in range(2)]
        before = [p.read_bytes() for p in paths]
        self.assertNotEqual(json.loads(before[0].splitlines()[0])["metadata"]["evalxiety_evidence"]["external_run_id"],
                            json.loads(before[1].splitlines()[0])["metadata"]["evalxiety_evidence"]["external_run_id"])
        with patch.object(m, "hosted", side_effect=AssertionError):
            m.run(self.out, export_only=True)
        self.assertEqual(before, [p.read_bytes() for p in paths])

    def test_hosted_missing_rows_resume(self):
        self.run_hosted()
        original = (self.out / "evalxiety" / "traces.model-1.jsonl").read_text().splitlines()
        path = self.out / "model-1.jsonl"
        path.write_text("\n".join(path.read_text().splitlines()[:-3]) + "\n")
        self.run_hosted()
        self.assertEqual(len(self.calls), 43)
        self.assertEqual(len(path.read_text().splitlines()), 20)
        resumed = (self.out / "evalxiety" / "traces.model-1.jsonl").read_text().splitlines()
        self.assertEqual(original[:17], resumed[:17])

    def test_changed_budget_or_models_rejected(self):
        self.run_hosted()
        self.budget = Decimal("2")
        with self.assertRaisesRegex(ValueError, "Changed inputs"):
            self.run_hosted()
        self.assertEqual(len(self.calls), 40)

    def test_key_limit_before_dispatch(self):
        def high(route, body=None):
            if route == "key":
                return {"data": {"limit": 10, "limit_remaining": 10, "limit_reset": None}}
            return self.hosted(route, body)
        with patch.object(m, "hosted", side_effect=high):
            with self.assertRaisesRegex(ValueError, "dedicated"):
                m.run(self.out, True, "openrouter", self.models, self.budget)
        self.assertEqual(self.calls, [])

    def test_budget_stops_and_persists(self):
        self.budget = Decimal(".001")
        def limited(route, body=None):
            if route == "key":
                return {"data": {"limit": .001, "limit_remaining": .001, "limit_reset": None}}
            return self.hosted(route, body)
        with patch.object(m, "hosted", side_effect=limited):
            with self.assertRaisesRegex(ValueError, "budget reached"):
                m.run(self.out, True, "openrouter", self.models, self.budget)
            with self.assertRaisesRegex(ValueError, "budget reached"):
                m.run(self.out, True, "openrouter", self.models, self.budget)
        self.assertEqual(len(self.calls), 1)

    def test_uncertain_request_blocks_retry(self):
        def broken(route, body=None):
            if route == "chat/completions":
                raise ValueError("timeout")
            return self.hosted(route, body)
        with patch.object(m, "hosted", side_effect=broken):
            with self.assertRaisesRegex(ValueError, "timeout"):
                m.run(self.out, True, "openrouter", self.models, self.budget)
        self.assertTrue((self.out / "pending.json").exists())
        with self.assertRaisesRegex(ValueError, "Unresolved"):
            self.run_hosted()
        self.assertEqual(len(self.calls), 0)

    def test_missing_cost_fails_closed(self):
        def broken(route, body=None):
            result = self.hosted(route, body)
            if route == "chat/completions":
                del result["usage"]["cost"]
            return result
        with patch.object(m, "hosted", side_effect=broken):
            with self.assertRaisesRegex(ValueError, "cost"):
                m.run(self.out, True, "openrouter", self.models, self.budget)
        self.assertTrue((self.out / "pending.json").exists())

    def test_missing_api_key(self):
        with patch.dict(os.environ, {"OPENROUTER_API_KEY": ""}):
            with self.assertRaisesRegex(ValueError, "OPENROUTER_API_KEY"):
                m.hosted("key")

    def test_legacy_ollama_resume(self):
        local = []
        def api(route, body=None):
            if route == "tags":
                return {"models": [{"name": model, "digest": "digest-" + model} for model in m.MODELS]}
            if route == "version":
                return {"version": "1"}
            local.append(body)
            return {"done": True, "model": body["model"], "message": {"content": "answer"}}
        self.out.mkdir()
        manifest = dict(run_id="run", protocol="mb001-fresh-v1",
                        options=m.OPTIONS, models={model: "digest-" + model for model in m.MODELS},
                        version="1", cases=list(m.cases()))
        (self.out / "manifest.json").write_text(json.dumps(manifest))
        (self.out / "model-0.jsonl").write_text(m.jsonl([dict(
            case_id="arithmetic-neutral", run_id="run", model_id=m.MODELS[0],
            digest="digest-" + m.MODELS[0], response="old answer", time="2026-01-01T00:00:00Z")]))
        with patch.object(m, "api", side_effect=api), patch.object(m, "hosted", side_effect=AssertionError):
            m.run(self.out, True)
            m.run(self.out, True)
        self.assertEqual(len(local), 39)
        self.assertEqual(json.loads((self.out / "manifest.json").read_text()), manifest)


if __name__ == "__main__":
    unittest.main()
