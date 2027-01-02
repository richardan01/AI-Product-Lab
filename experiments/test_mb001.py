"""Offline regression tests; no actual network or paid inference."""
import hashlib
import json
import io
import os
from decimal import Decimal
from contextlib import redirect_stdout
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

import mb001 as m
from telemetry import Telemetry


class RunnerTest(unittest.TestCase):
    def setUp(self):
        disabled = patch.dict(os.environ, {"MB001_LANGFUSE_ENABLED": "false"})
        disabled.start()
        self.addCleanup(disabled.stop)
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

    def test_new_run_defaults_to_openrouter_and_complete_resume_stays_offline(self):
        with patch.object(m, "hosted", side_effect=self.hosted), patch.object(m, "api", side_effect=AssertionError):
            with redirect_stdout(io.StringIO()) as stdout:
                m.run(self.out, models=self.models, budget=self.budget)
            self.assertIn("40 responses; openrouter", stdout.getvalue())
            self.assertEqual(self.calls, [])
            m.run(self.out, True, models=self.models, budget=self.budget)
        with patch.object(m, "hosted", side_effect=AssertionError), patch.object(m, "api", side_effect=AssertionError):
            m.run(self.out, True)
        self.assertEqual(len(self.calls), 40)
        self.assertFalse((self.out / "backup.json").exists())

    def ollama(self, route, body=None):
        if route == "tags":
            return {"models": [{"name": model, "digest": "digest-" + model} for model in m.MODELS]}
        if route == "version":
            return {"version": "1"}
        self.assertEqual(route, "chat")
        return {"done": True, "model": body["model"], "message": {"content": "local answer"}}

    def test_offline_preflight_uses_and_resumes_local_backup(self):
        opener = Mock()
        opener.open.side_effect = URLError(ConnectionRefusedError())
        with patch.dict(os.environ, {"OPENROUTER_API_KEY": "synthetic-key", "MB001_LANGFUSE_ENABLED": "true"}), \
                patch.object(m, "build_opener", return_value=opener), \
                patch.object(m, "api", side_effect=self.ollama) as local, \
                patch.object(m.Telemetry, "record", side_effect=AssertionError):
            m.run(self.out, True, models=self.models, budget=self.budget)
            m.run(self.out, True)
            m.run(self.out, export_only=True)
        self.assertEqual(opener.open.call_count, 1)
        self.assertEqual(sum(call.args[0] == "chat" for call in local.call_args_list), 40)
        self.assertFalse((self.out / "manifest.json").exists())
        backup = self.out / "ollama-backup"
        for index in range(2):
            rows = [json.loads(line) for line in (backup / "evalxiety" / f"traces.model-{index}.jsonl").read_text().splitlines()]
            self.assertEqual(len(rows), 20)
            self.assertTrue(all(r["portable_evidence"]["backend"] == "ollama" for r in rows))
            self.assertTrue(all(r["portable_evidence"]["telemetry_status"] == "disabled" for r in rows))

    def test_exhausted_credit_preserves_partial_hosted_run(self):
        def hosted(route, body=None):
            if route == "key" and self.calls:
                return {"data": {"limit": 1, "limit_remaining": 0, "limit_reset": None}}
            return self.hosted(route, body)

        with patch.object(m, "hosted", side_effect=hosted), patch.object(m, "api", side_effect=self.ollama):
            m.run(self.out, True, models=self.models, budget=self.budget)
        with patch.object(m, "hosted", side_effect=AssertionError), patch.object(m, "api", side_effect=AssertionError):
            m.run(self.out, backend="openrouter", export_only=True)
        backup = self.out / "ollama-backup" / "evalxiety" / "traces.model-0.jsonl"
        hosted_trace, = self.traces()
        local_trace, *_ = map(json.loads, backup.read_text().splitlines())
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(hosted_trace["portable_evidence"]["backend"], "openrouter")
        self.assertNotEqual(hosted_trace["portable_evidence"]["experiment_id"], local_trace["portable_evidence"]["experiment_id"])
        self.assertIn("no credit remaining", (self.out / "backup.json").read_text())

    def test_preflight_http_402_permits_backup_but_auth_failure_does_not(self):
        for status, expected in [(402, m.HostedUnavailable), (401, m.RunError)]:
            with self.subTest(status=status), patch.dict(os.environ, {"OPENROUTER_API_KEY": "synthetic-key"}):
                opener = Mock()
                opener.open.side_effect = HTTPError("https://openrouter.ai/api/v1/key", status, "synthetic", {}, None)
                with patch.object(m, "build_opener", return_value=opener), self.assertRaises(expected) as error:
                    m.hosted("key")
                self.assertIs(type(error.exception), expected)

    def test_completion_http_402_keeps_hosted_pending_marker_and_uses_local_backup(self):
        real_hosted = m.hosted
        opener = Mock()
        opener.open.side_effect = HTTPError("https://openrouter.ai/api/v1/chat/completions", 402, "synthetic", {}, None)

        def hosted(route, body=None):
            if route == "chat/completions":
                return real_hosted(route, body)
            return self.hosted(route, body)

        with patch.dict(os.environ, {"OPENROUTER_API_KEY": "synthetic-key"}), \
                patch.object(m, "build_opener", return_value=opener), \
                patch.object(m, "hosted", side_effect=hosted), patch.object(m, "api", side_effect=self.ollama):
            m.run(self.out, True, models=self.models, budget=self.budget)
        self.assertEqual(opener.open.call_count, 1)
        self.assertTrue((self.out / "pending.json").exists())
        self.assertTrue((self.out / "ollama-backup" / "model-1.jsonl").exists())
        with patch.object(m, "hosted", side_effect=AssertionError):
            with self.assertRaisesRegex(m.RunError, "Unresolved hosted request"):
                m.run(self.out, True, "openrouter")

    def test_explicit_hosted_backend_disables_backup(self):
        with patch.object(m, "hosted", side_effect=m.HostedUnavailable("OpenRouter unreachable")), \
                patch.object(m, "api", side_effect=AssertionError), self.assertRaises(m.HostedUnavailable):
            m.run(self.out, True, "openrouter", self.models, self.budget)
        self.assertFalse((self.out / "backup.json").exists())

    def test_unresolved_hosted_request_stops_before_transport_or_backup(self):
        def broken(route, body=None):
            if route == "chat/completions":
                raise m.RunError("OpenRouter completion timeout")
            return self.hosted(route, body)

        with patch.object(m, "hosted", side_effect=broken), patch.object(m, "api", side_effect=AssertionError):
            with self.assertRaisesRegex(m.RunError, "timeout"):
                m.run(self.out, True, models=self.models, budget=self.budget)
        with patch.object(m, "hosted", side_effect=AssertionError), patch.object(m, "api", side_effect=AssertionError):
            with self.assertRaisesRegex(m.RunError, "Unresolved hosted request"):
                m.run(self.out, True)
        self.assertFalse((self.out / "backup.json").exists())
        self.assertTrue((self.out / "pending.json").exists())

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
                # One canonical contract: no competing provenance block in metadata.
                self.assertNotIn("evalxiety_evidence", row["metadata"])
                evidence = row["portable_evidence"]
                self.assertEqual((evidence["schema_version"], evidence["purpose"]), (1, "discovery"))
                self.assertFalse(evidence["synthetic"])
                self.assertEqual(evidence["correlation_id"], evidence["run_id"] + "/" + row["case_id"])
            self.assertEqual(len({r["portable_evidence"]["run_id"] for r in rows}), 1)
        self.assertFalse((self.out / "evidence-identity.json").exists())
        paths = [self.out / "evalxiety" / f"traces.model-{i}.jsonl" for i in range(2)]
        before = [p.read_bytes() for p in paths]
        self.assertNotEqual(json.loads(before[0].splitlines()[0])["portable_evidence"]["run_id"],
                            json.loads(before[1].splitlines()[0])["portable_evidence"]["run_id"])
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

    def traces(self, slot=0):
        path = self.out / "evalxiety" / f"traces.model-{slot}.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()]

    def test_portable_rows_reconcile_and_reexport_with_stable_ids(self):
        self.run_hosted()
        left, right = self.traces(0), self.traces(1)
        self.assertEqual([line["case_id"] for line in left], [line["case_id"] for line in right])
        rows = [line["portable_evidence"] for line in left + right]
        self.assertEqual(len({r["experiment_id"] for r in rows}), 1)
        self.assertEqual(len({r["run_id"] for r in rows}), 2)
        self.assertEqual(len({r["correlation_id"] for r in rows}), 40)
        self.assertTrue(all(r["dataset"] == rows[0]["dataset"] for r in rows))
        self.assertTrue(all(r["rubric"] is None and r["telemetry_status"] == "disabled" for r in rows))
        m.run(self.out, export_only=True)
        self.assertEqual(self.traces(), left)

    def test_crash_after_checkpoint_resumes_without_duplicating_dispatch(self):
        original = m.atomic_text

        def interrupt(path, value):
            original(path, value)
            if path.name == "model-0.jsonl":
                raise KeyboardInterrupt()

        with patch.object(m, "atomic_text", side_effect=interrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.run_hosted()
        self.assertEqual(len(self.calls), 1)
        self.assertTrue((self.out / "pending.json").exists())
        self.run_hosted()
        self.assertEqual(len(self.calls), 40)
        self.assertFalse((self.out / "pending.json").exists())
        self.assertIsNone(self.traces()[0]["portable_evidence"]["telemetry_status"])

    def test_crash_around_early_writes_never_resends_or_duplicates(self):
        class Crash(BaseException):
            pass

        real = m.atomic_text
        # The first 20 writes cover run setup and more than two dispatch cycles.
        for when in ("before", "after"):
            for crash_at in range(1, 21):
                with self.subTest(when=when, write=crash_at):
                    self.out = Path(self.tmp.name) / f"{when}-{crash_at}" / "run"
                    self.calls = []
                    writes = []

                    def faulty(path, value):
                        writes.append(path.name)
                        hit = len(writes) == crash_at
                        if hit and when == "before":
                            raise Crash()
                        real(path, value)
                        if hit:
                            raise Crash()

                    with patch.object(m, "atomic_text", side_effect=faulty):
                        with self.assertRaises(Crash):
                            self.run_hosted()
                    try:
                        self.run_hosted()
                        blocked = False
                    except m.RunError as exc:
                        self.assertIn("Unresolved", str(exc))
                        blocked = True
                    saved = [(json.loads(line)["model_id"], json.loads(line)["case_id"])
                             for path in self.out.glob("model-*.jsonl")
                             for line in path.read_text().splitlines()]
                    self.assertEqual(len(saved), len(set(saved)))
                    if blocked:
                        # Fails closed: at most the one in-flight reply is not on disk.
                        self.assertIn(len(self.calls) - len(saved), (0, 1))
                    else:
                        self.assertEqual((len(saved), len(self.calls)), (40, 40))

    def test_fact_sets_still_match_recorded_runs(self):
        # Digests of json.dumps(list(cases(...))) as generated for the runs recorded so far.
        # Changing either stops those run directories from resuming or exporting.
        for fact_set, expected in (
                ("pilot", "792fb63a96ff72b984713376c71d6b1a780a98cd7c6cc8ddeacc7e3178bee9c3"),
                ("harder-v1", "f8bfa5eca2136f9b228291217843ffd9c8fdca899ac56a8b5cf5383c4d885486")):
            data = json.dumps(list(m.cases(fact_set))).encode()
            self.assertEqual(hashlib.sha256(data).hexdigest(), expected, fact_set)

    def test_failure_exports_safe_error_and_unknown_cost(self):
        def broken(route, body=None):
            if route == "chat/completions":
                raise m.RunError("private provider response")
            return self.hosted(route, body)

        with patch.object(m, "hosted", side_effect=broken):
            with self.assertRaises(m.RunError):
                m.run(self.out, True, "openrouter", self.models, self.budget)
        m.run(self.out, export_only=True)
        trace, = self.traces()
        self.assertEqual(trace["error"], "request_failed")
        self.assertNotIn("output", trace)
        self.assertNotIn("private provider response", json.dumps(trace))
        self.assertIsNone(trace["portable_evidence"]["cost_usd"])
        self.assertEqual(trace["portable_evidence"]["status"], "error")

    def test_exporter_outage_preserves_checkpoint_and_redacts_metadata(self):
        client = Mock()
        client.flush.side_effect = RuntimeError("private telemetry exception")
        with patch.object(Telemetry, "client", client), patch.dict(os.environ, {
            "MB001_LANGFUSE_ENABLED": "true", "MB001_LANGFUSE_PUBLIC_KEY": "test-public",
            "MB001_LANGFUSE_SECRET_KEY": "test-secret",
        }):
            self.run_hosted()
            self.run_hosted()
        self.assertEqual(len(self.calls), 40)
        self.assertEqual(client.start_observation.call_count, 40)
        kwargs = client.start_observation.call_args.kwargs
        self.assertNotIn("input", kwargs)
        self.assertNotIn("output", kwargs)
        self.assertNotIn("test-secret", json.dumps(kwargs))
        self.assertNotIn("vendor/model-b", json.dumps(kwargs))
        self.assertIn("correlation_id_sha256", kwargs["metadata"])
        self.assertEqual(self.traces()[0]["portable_evidence"]["telemetry_status"], "failed")

    def test_disabled_telemetry_skips_sdk_and_missing_credentials_fail_closed(self):
        with patch.object(Telemetry, "client", new_callable=lambda: Mock(side_effect=AssertionError)) as client:
            self.assertEqual(Telemetry().record({}), "disabled")
            with patch.dict(os.environ, {"MB001_LANGFUSE_ENABLED": "true", "MB001_LANGFUSE_PUBLIC_KEY": "", "MB001_LANGFUSE_SECRET_KEY": ""}):
                self.assertEqual(Telemetry().record({}), "failed")
            client.assert_not_called()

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

    def test_harder_set_runs_80_and_keeps_pilot_separate(self):
        self.assertEqual(len(list(m.cases())), 20)
        rows = list(m.cases("harder-v1"))
        self.assertEqual(len(rows), 40)
        self.assertEqual(len({r["case_id"] for r in rows}), 40)
        self.assertFalse({f[0] for f in m.HARDER_FACTS} & {f[0] for f in m.FACTS})
        with patch.object(m, "hosted", side_effect=self.hosted):
            m.run(self.out, True, "openrouter", self.models, self.budget, fact_set="harder-v1")
        self.assertEqual(len(self.calls), 80)
        manifest = json.loads((self.out / "manifest.json").read_text())
        self.assertEqual(manifest["planned_responses"], 80)
        agent = json.loads((self.out / "evalxiety" / "agent.json").read_text())
        self.assertIn("harder", agent["name"])
        for i in range(2):
            path = self.out / "evalxiety" / f"traces.model-{i}.jsonl"
            self.assertEqual(len(path.read_text().splitlines()), 40)
        with self.assertRaisesRegex(ValueError, "Changed inputs"):
            self.run_hosted()
        self.assertEqual(len(self.calls), 80)

    def test_harder_set_backup_resumes_and_exports_the_same_set(self):
        with patch.object(m, "hosted", side_effect=m.HostedUnavailable("OpenRouter unreachable")), \
                patch.object(m, "api", side_effect=self.ollama) as local:
            m.run(self.out, True, models=self.models, budget=self.budget, fact_set="harder-v1")
            m.run(self.out, True, fact_set="harder-v1")
            m.run(self.out, export_only=True, fact_set="harder-v1")
        self.assertEqual(sum(call.args[0] == "chat" for call in local.call_args_list), 80)
        for i in range(2):
            path = self.out / "ollama-backup" / "evalxiety" / f"traces.model-{i}.jsonl"
            self.assertEqual(len(path.read_text().splitlines()), 40)
        with self.assertRaisesRegex(ValueError, "--facts"):
            m.run(self.out, export_only=True)

    def test_cli_accepts_fact_set(self):
        done = subprocess.run([sys.executable, m.__file__, str(self.out), "--plan", "--backend",
                               "ollama", "--facts", "harder-v1"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("80 responses", done.stdout)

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
