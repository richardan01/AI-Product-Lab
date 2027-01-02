"""Build the additive portable evidence v1 envelope on the legacy JSONL rows."""
import hashlib
import json
import uuid


def dataset_digest(case_lines):
    # Arrays have a specified field order across Python and JavaScript. Notes are editorial.
    payload = [[row["case_id"], row["split"],
                [[turn["role"], turn["content"]] for turn in row["input"]["messages"]]]
               for row in sorted(case_lines, key=lambda row: row["case_id"])]
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def experiment_id(out, atomic_text):
    # Separate from the immutable manifest so old checkpoints migrate on read.
    path = out / "evidence-id.json"
    if not path.exists():
        atomic_text(path, json.dumps({"experiment_id": str(uuid.uuid4())}) + "\n")
    value = json.loads(path.read_text())["experiment_id"]
    if str(uuid.UUID(value, version=4)) != value:
        raise ValueError("Invalid experiment ID")
    return value


def run_id(experiment, index):
    return f"{experiment}/model-{index}"


def envelope(experiment, index, manifest, row, item, dataset_hash, status="ok", synthetic=False):
    model = list(manifest["models"])[index]
    local = manifest["protocol"] == "mb001-fresh-v1"
    usage = item.get("usage", {})
    run = run_id(experiment, index)
    return dict(schema_version=1, producer="AI-Product-Lab", experiment_id=experiment, run_id=run,
                correlation_id=f'{run}/{row["case_id"]}', family_id=row["family_id"],
                variant=row["variant"], planned_cases=len(manifest["cases"]),
                protocol=manifest["protocol"], purpose="discovery", synthetic=synthetic,
                dataset=dict(version="mb001-cases-v1", sha256=dataset_hash), rubric=None,
                backend="ollama" if local else "openrouter", requested_model=model,
                resolved_model=(item.get("resolved_model", model if local else None)
                                if status == "ok" else None),
                requested_provider="ollama" if local else None,
                resolved_provider=(item.get("provider", "ollama" if local else None)
                                   if status == "ok" else None),
                model_digest=manifest["models"][model] if local else None,
                parameters=manifest["options"] if local else manifest["settings"][model],
                generation_id=item.get("generation_id"), status=status,
                started_at=item.get("started_at"), completed_at=item.get("time"),
                usage={k: usage.get(k) for k in ("prompt_tokens", "completion_tokens", "total_tokens")},
                cost_usd=item.get("cost_usd"), latency_ms=item.get("latency_ms"),
                telemetry_status=item.get("telemetry_status"))
