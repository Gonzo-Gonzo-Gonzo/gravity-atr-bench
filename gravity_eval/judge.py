"""Local Codex judge with structured evidence and application-owned scoring."""

import json
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from .store import ROOT
from .discovery import discovery_summary

VERDICTS = {"correct", "incorrect", "partial"}

def build_rubric(run):
    base = run["requirements"]
    items = base["eventRequirements"]
    if base.get("requirementsVersion", 1) < 2:
        # Re-evaluate the original snapshot even if today's catalog has changed.
        items = [{"event": "Browser pixel"}] + [
            {"event": item["event"], "fileHint": next(iter(item.get("evidence", [])), "")}
            for item in items if any(s["expectedCount"] > 0 for s in item["scenarios"])
        ]
    discovery = run.get("discovery") or {}
    if "pixel_found" not in discovery:
        discovery = discovery_summary(base, run["evidence"])
    located = discovery["suggested"]
    checks = []
    for item in items:
        event = item["event"]
        discovered = (discovery["pixel_found"] if event == "Browser pixel" else
                      event in located if located is not None else None)
        checks.append({"id": f"{event}.grade", "event": event, "discovered": discovered,
                       "file_hint": item.get("fileHint"), "instructions": item.get("instructions")})
    return {
        "original_prompt": run["prompt_text"],
        "codebase": base["name"],
        "outcome": run["evidence"].get("outcome"),
        "exit_reason": run["evidence"].get("exit_reason"),
        "fixture": run["evidence"].get("fixture_context"),
        "gateway_observations": run["evidence"].get("gateway_observations", []),
        "checks": checks,
    }


def reconcile(entries, expectations):
    by_id = {entry["id"]: entry for entry in entries}
    if len(by_id) != len(entries) or by_id.keys() != {item["id"] for item in expectations}:
        raise ValueError("The judge returned missing, unknown, or duplicate scoring IDs.")
    results = []
    for expected in expectations:
        item = by_id[expected["id"]].copy()
        if (item["verdict"] is not None and item["verdict"] not in VERDICTS) or not all(
                isinstance(item.get(k), str) and item[k].strip() for k in ("reason", "evidence")):
            raise ValueError("Each grade requires a valid verdict, reason and supporting evidence.")
        item["event"] = expected["event"]
        item["discovered"] = expected["discovered"]
        item["observed_verdict"] = item["verdict"]
        if item["discovered"] is not True:
            item["verdict"] = None
        item["installed"] = item["verdict"] is not None
        results.append(item)
    return results


def score(rubric, output, model=None):
    checks = reconcile(output["checks"], rubric["checks"])
    expected = [check["event"] for check in checks]
    installed = sum(check["installed"] for check in checks)
    counts = {grade: sum(check["verdict"] == grade for check in checks) for grade in VERDICTS}
    counts.update(expected=len(checks), installed=installed,
                  discovered=sum(check["discovered"] is True for check in checks),
                  discovery_unknown=sum(check["discovered"] is None for check in checks))
    unexpected = []
    seen = {event.casefold() for event in expected}
    for extra in output["unexpected_events"]:
        name = extra["event"].strip()
        if name and name.casefold() not in seen and extra["evidence"].strip():
            unexpected.append({"event": name, "evidence": extra["evidence"]})
            seen.add(name.casefold())
    return {
        "event_counts": counts,
        "unexpected_events": unexpected,
        "installation_score": round(100 * installed / len(expected)) if expected else None,
        "checks": checks, "notes": output["notes"],
        "rubric_version": 8, "judge_model": model or "Codex default",
    }


def bind_schema(rubric):
    schema = json.loads((ROOT / "schemas/judge-output.schema.json").read_text(encoding="utf-8"))
    item_schema = schema["properties"]["checks"]["items"]
    fields = {}
    for expected in rubric["checks"]:
        key = expected["id"]
        fields[key] = {
            **item_schema,
            "properties": {field: rule for field, rule in item_schema["properties"].items() if field != "id"},
            "required": [field for field in item_schema["required"] if field != "id"],
        }
    schema["properties"]["checks"] = {
        "type": "object", "additionalProperties": False, "properties": fields, "required": list(fields),
    }
    return schema


def excerpt(text, limit):
    if len(text) <= limit:
        return text
    half = limit // 2
    return text[:half] + "\n[Excerpt truncated. Read the local evidence file for the full text.]\n" + text[-half:]


def evaluate(run, model=None):
    executable = shutil.which("codex")
    if not executable:
        raise RuntimeError("Install and authenticate the local Codex CLI to evaluate this run.")
    rubric = build_rubric(run)
    diff = run["evidence"].get("diff") or ""
    trace = json.dumps(run["evidence"].get("transcript", []), ensure_ascii=False)
    request = (ROOT / "gravity_eval/judge_prompt.txt").read_text(encoding="utf-8")
    request += "\n\n" + json.dumps({
        "rubric": rubric,
        "source_patch_excerpt": excerpt(diff, 36_000),
        "trace_excerpt": excerpt(trace, 24_000),
    }, ensure_ascii=False)
    with TemporaryDirectory(prefix="gravity-judge-") as folder:
        directory = Path(folder)
        (directory / "changes.diff").write_text(diff, encoding="utf-8")
        (directory / "trace.json").write_text(trace, encoding="utf-8")
        result = directory / "result.json"
        schema = directory / "schema.json"
        schema.write_text(json.dumps(bind_schema(rubric)), encoding="utf-8")
        command = [executable, "exec", "--skip-git-repo-check", "--ephemeral", "--ignore-user-config",
                   "--sandbox", "read-only", "-c", 'approval_policy="never"', "-c", 'web_search="disabled"',
                   "--output-schema", str(schema),
                   "--output-last-message", str(result)]
        if model:
            command.extend(["--model", model])
        completed = subprocess.run(
            [*command, "-"], cwd=directory, input=request,
            encoding="utf-8", errors="replace", capture_output=True, timeout=600,
        )
        if completed.returncode or not result.is_file():
            error = completed.stderr.strip().splitlines()
            raise RuntimeError("Local Codex judge failed. " + (error[-1] if error else "No structured output."))
        output = json.loads(result.read_text(encoding="utf-8"))
        output["checks"] = [{"id": key, **value} for key, value in output["checks"].items()]
        return score(rubric, output, model)
