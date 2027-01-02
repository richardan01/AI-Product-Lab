"""Opt-in, metadata-only MB-001 observability via the official Langfuse SDK."""
import hashlib
import os
from functools import cached_property


def fingerprint(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest() if value is not None else None


class Telemetry:
    @cached_property
    def client(self):
        from langfuse import Langfuse
        from opentelemetry.sdk.trace import TracerProvider

        # Never fall back to generic Langfuse keys or use the application's tracer provider.
        return Langfuse(public_key=os.environ["MB001_LANGFUSE_PUBLIC_KEY"],
                        secret_key=os.environ["MB001_LANGFUSE_SECRET_KEY"],
                        base_url=os.environ.get("MB001_LANGFUSE_BASE_URL") or "https://cloud.langfuse.com",
                        timeout=3, sample_rate=1, tracer_provider=TracerProvider(),
                        tracing_enabled=True, debug=False)

    def record(self, evidence):
        if os.environ.get("MB001_LANGFUSE_ENABLED") != "true":
            return "disabled"
        try:
            if not all(os.environ.get(f"MB001_LANGFUSE_{key}_KEY", "").strip()
                       for key in ("PUBLIC", "SECRET")):
                return "failed"
            metadata = {key: evidence[key] for key in ("experiment_id", "backend", "status", "latency_ms")}
            for key in ("correlation_id", "run_id", "requested_model", "resolved_model", "resolved_provider"):
                metadata[f"{key}_sha256"] = fingerprint(evidence[key])
            observation = self.client.start_observation(
                name="mb001.completion", as_type="generation", metadata=metadata,
                version=evidence["protocol"], level="ERROR" if evidence["status"] == "error" else "DEFAULT",
                usage_details={key: value for key, value in {
                    "input": evidence["usage"]["prompt_tokens"],
                    "output": evidence["usage"]["completion_tokens"],
                    "total": evidence["usage"]["total_tokens"],
                }.items() if value is not None},
                cost_details={} if evidence["cost_usd"] is None else {"total": evidence["cost_usd"]},
            )
            observation.end()
            # The SDK flush API does not return a remote delivery receipt.
            self.client.flush()
            return "submitted"
        except Exception:
            # Never log SDK exceptions, which can contain configuration or remote response bodies.
            return "failed"
