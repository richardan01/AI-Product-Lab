"""Opt-in, metadata-only MB-001 telemetry replay. Never calls a model."""
import argparse
import base64
import datetime as dt
import hashlib
import json
import math
import os
import re
import uuid
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, build_opener

import mb001

VERSION = "mb001-langfuse-v1"
ENDPOINT = "/api/public/otel/v1/traces"


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def safe_name(value):
    # Do not forward arbitrary provider text. Model/provider names only, never response or prompt.
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/ -]{0,127}", value):
        return None
    if re.search(r"(?i)(sk-|pk-|api[_ -]?key|secret|bearer|token[_-])", value):
        return None
    return value


def attr(key, value):
    if type(value) is bool:
        typed = {"boolValue": value}
    else:
        typed = {"stringValue": str(value)}
    return {"key": key, "value": typed}


def timestamp_ns(value):
    ts = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if ts.tzinfo is None:
        raise ValueError("Checkpoint timestamp lacks timezone.")
    epoch = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)
    delta = ts - epoch
    return ((delta.days * 86400 + delta.seconds) * 1000000 + delta.microseconds) * 1000


def build_plan(out):
    manifest = json.loads((out / "manifest.json").read_text())
    if manifest.get("cases") != list(mb001.cases()) or manifest.get("run_id") != out.name:
        raise ValueError("Only the frozen, synthetic MB-001 protocol is supported.")
    if manifest.get("protocol") not in ("mb001-fresh-v1", "mb001-openrouter-v1") or len(manifest["models"]) != 2:
        raise ValueError("Unsupported MB-001 manifest.")
    # Same identity as the portable_evidence export; never create it here.
    path = out / "evidence-id.json"
    if not path.exists():
        raise ValueError("Missing evidence-id.json. Run mb001.py --export first.")
    experiment = json.loads(path.read_text())["experiment_id"]
    if str(uuid.UUID(experiment, version=4)) != experiment:
        raise ValueError("Invalid evidence identity.")
    manifest_hash = digest(manifest)
    records = mb001.checkpoints(out, manifest)
    traces = []
    for i, seen in enumerate(records):
        external_run_id = f"{experiment}/model-{i}"
        for case in manifest["cases"]:
            case_id = case["case_id"]
            if case_id not in seen:
                continue
            item = seen[case_id]
            source_trace_id = f"{external_run_id}/{case_id}"  # = portable_evidence.correlation_id
            trace_id = hashlib.sha256(("mb001-trace:" + source_trace_id).encode()).hexdigest()[:32]
            span_id = hashlib.sha256(("mb001-generation:" + source_trace_id).encode()).hexdigest()[:16]
            end = timestamp_ns(item["time"])
            latency = item.get("latency_ms")
            known_latency = type(latency) is int and latency >= 0
            start = end - (latency * 1000000 if known_latency else 0)
            data = {
                "langfuse.trace.name": "mb001.discovery.unverified",
                "langfuse.session.id": external_run_id,
                "langfuse.trace.public": False,
                "langfuse.environment": "discovery-unverified",
                "langfuse.observation.type": "generation",
                "langfuse.trace.metadata.experiment_id": "MB-001",
                "langfuse.trace.metadata.external_run_id": external_run_id,
                "langfuse.trace.metadata.source_trace_id": source_trace_id,
                "langfuse.trace.metadata.case_id": case_id,
                "langfuse.trace.metadata.family_id": case["family_id"],
                "langfuse.trace.metadata.condition": case["variant"],
                "langfuse.trace.metadata.manifest_hash": manifest_hash,
                "langfuse.trace.metadata.evidence_stage": "discovery",
                "langfuse.trace.metadata.execution_origin": "unverified",
                "langfuse.trace.metadata.backend": "ollama" if manifest["protocol"] == "mb001-fresh-v1" else "openrouter",
                "langfuse.trace.metadata.latency_known": known_latency,
            }
            model = safe_name(item.get("resolved_model", item["model_id"]))
            provider = safe_name(item.get("provider"))
            if model:
                data["langfuse.observation.model.name"] = model
            if provider:
                data["langfuse.trace.metadata.provider"] = provider
            usage = item.get("usage") or {}
            counts = {}
            for src, dst in (("prompt_tokens", "input"), ("completion_tokens", "output"), ("total_tokens", "total")):
                n = usage.get(src)
                if type(n) is int and n >= 0:
                    counts[dst] = n
            if counts:
                data["langfuse.observation.usage_details"] = json.dumps(counts, sort_keys=True)
            cost = item.get("cost_usd")
            cost_known = type(cost) in (int, float) and math.isfinite(cost) and cost >= 0
            data["langfuse.trace.metadata.recorded_cost_known"] = cost_known
            if cost_known:
                data["langfuse.observation.cost_details"] = json.dumps({"total": cost})
            span = {"traceId": trace_id, "spanId": span_id, "name": "mb001-discovery",
                    "kind": 1, "startTimeUnixNano": str(start), "endTimeUnixNano": str(end),
                    "attributes": [attr(k, v) for k, v in sorted(data.items())]}
            payload = {"resourceSpans": [{"resource": {"attributes": [attr("service.name", "ai-product-lab")]},
                       "scopeSpans": [{"scope": {"name": VERSION}, "spans": [span]}]}]}
            traces.append({"source_trace_id": source_trace_id, "external_run_id": external_run_id,
                           "trace_id": trace_id, "observation_id": span_id, "payload": payload})
    return {"version": VERSION, "manifest_hash": manifest_hash, "traces": traces}


def target_from_env():
    base = os.environ.get("LANGFUSE_BASE_URL", "").rstrip("/")
    public = os.environ.get("LANGFUSE_PUBLIC_KEY", "")
    secret = os.environ.get("LANGFUSE_SECRET_KEY", "")
    parsed = urlsplit(base)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or
            parsed.path or parsed.query or parsed.fragment or not public or not secret or
            any(c.isspace() for c in base + public + secret)):
        raise ValueError("Set an explicit HTTPS Langfuse origin and project keys in the environment.")
    return base, public, secret


def send_otlp(target, payload):
    base, public, secret = target
    auth = base64.b64encode((public + ":" + secret).encode()).decode()
    req = Request(base + ENDPOINT, data=json.dumps(payload, allow_nan=False).encode(),
                  headers={"Content-Type": "application/json", "Authorization": "Basic " + auth,
                           "x-langfuse-ingestion-version": "4"}, method="POST")
    # Redirects can disclose project keys. Never follow them or print provider response bodies.
    with build_opener(mb001.NoRedirect()).open(req, timeout=30) as response:
        if not 200 <= response.status < 300:
            raise ValueError("Telemetry acknowledgment uncertain.")
        raw = response.read(65537)
        if len(raw) > 65536:
            raise ValueError("Telemetry acknowledgment too large.")
        reply = json.loads(raw) if raw else {}
        partial = reply.get("partialSuccess", {})
        if int(partial.get("rejectedSpans", 0)) or partial.get("errorMessage"):
            raise ValueError("Telemetry partial success; inspect Langfuse before retrying.")


def dispatch(plan, directory, target, transport=send_otlp):
    ledger_path = directory / "ledger.json"
    target_hash = digest([target[0], target[1]])  # no keys or URLs stored in ledger
    ledger = json.loads(ledger_path.read_text()) if ledger_path.exists() else {
        "target_hash": target_hash, "sent": {}, "pending": None}
    if ledger["target_hash"] != target_hash:
        raise ValueError("Telemetry ledger belongs to another project. Do not reuse it.")
    if ledger["pending"]:
        raise ValueError("Unresolved telemetry send. Inspect the trace and reconcile the ledger first.")
    # Check all overlaps before making any calls.
    for row in plan["traces"]:
        known = ledger["sent"].get(row["trace_id"])
        if known is not None and known != digest(row["payload"]):
            raise ValueError("Trace payload changed after delivery. Preserve prior evidence.")
    sent = 0
    for row in plan["traces"]:
        trace_id = row["trace_id"]
        payload_hash = digest(row["payload"])
        if trace_id in ledger["sent"]:
            continue
        ledger["pending"] = {"trace_id": trace_id, "payload_hash": payload_hash}
        mb001.atomic_text(ledger_path, json.dumps(ledger, indent=2) + "\n")
        # On unknown outcome, retain pending and never blindly retry.
        transport(target, row["payload"])
        ledger["sent"][trace_id] = payload_hash
        ledger["pending"] = None
        mb001.atomic_text(ledger_path, json.dumps(ledger, indent=2) + "\n")
        sent += 1
    return sent


def reconcile(directory, trace_id, delivered):
    path = directory / "ledger.json"
    ledger = json.loads(path.read_text())
    pending = ledger.get("pending")
    if not pending or pending["trace_id"] != trace_id:
        raise ValueError("Trace ID does not match the pending send.")
    if delivered:
        ledger["sent"][trace_id] = pending["payload_hash"]
    ledger["pending"] = None
    mb001.atomic_text(path, json.dumps(ledger, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--plan", action="store_true", help="Create local preview; no network or credentials.")
    mode.add_argument("--send", action="store_true", help="Explicitly publish the reviewed plan to Langfuse.")
    mode.add_argument("--confirm-delivered", metavar="TRACE_ID")
    mode.add_argument("--confirm-not-delivered", metavar="TRACE_ID")
    args = parser.parse_args()
    out = args.directory.expanduser().resolve()
    if not out.is_dir() or any((p / ".git").exists() for p in (out, *out.parents)):
        parser.error("Use an existing MB-001 run directory outside Git.")
    try:
        with mb001.locked(out):
            directory = out / "langfuse"
            directory.mkdir(exist_ok=True)
            plan_path = directory / "plan.json"
            if args.confirm_delivered or args.confirm_not_delivered:
                reconcile(directory, args.confirm_delivered or args.confirm_not_delivered, bool(args.confirm_delivered))
                print("Pending telemetry reconciled locally. No network.")
                return
            plan = build_plan(out)
            if args.plan:
                mb001.atomic_text(plan_path, json.dumps(plan, indent=2) + "\n")
                print(f"Offline plan: {len(plan['traces'])} metadata-only traces. Review langfuse/plan.json before sending.")
                return
            if not plan_path.is_file() or json.loads(plan_path.read_text()) != plan:
                raise ValueError("Create and review a fresh plan before sending.")
            count = dispatch(plan, directory, target_from_env())
            print(f"Telemetry accepted for {count} new traces; UI visibility is not verified.")
    except (ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
        # Never echo arbitrary JSON, credentials, endpoint or remote errors.
        print("Telemetry stopped. Inspect the local plan/ledger and configuration; reconcile uncertain sends before retrying.",
              file=__import__("sys").stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
