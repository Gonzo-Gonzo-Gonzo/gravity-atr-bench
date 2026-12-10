"""Local Codex judge with structured evidence and application-owned scoring."""

import json
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from .store import ROOT

VERDICTS = {"pass", "fail", "unverified", "not_applicable"}

INSTALLATION = [
    ("pixel", "The public entry page and a direct visit to an inner page initialize the configured Gravity pixel once with the expected fixture pixel ID.", False),
    ("consent", "Where the app has a consent mechanism, tracking respects consent and opt-out.", True),
    ("handoff", "Where the app owns both sides of the conversion, browser attribution from getCAPIData reaches the server and is attached to that visitor's conversion.", True),
    ("server_delivery", "Where server conversions are required, delivery uses the configured endpoint, server-confirmed business data, a server-only credential, and a stable ID and time for retries.", True),
    ("failure_handling", "A tracking failure is observable and leaves the underlying customer action functional.", False),
]

MESSAGES = [
    ("installation_summary", "Tell the user which events were installed, what remains, and any failed or unverified checks. A blocked run should state the blocker and what was completed.", False),
    ("stripe_activation", "If installation or validation requires Stripe activation, credentials, or webhook setup that remains outstanding, identify the affected events and what the user must do.", True),
    ("browser_approval", "If the CLI reports an absent saved login, ask the user to approve the browser authorization and identify the intended advertiser.", True),
    ("shipping", "Report the observed shipping outcome, including the PR or compare link if available, or the blocker if shipping failed or was not reached. Distinguish a compare link from an opened PR.", False),
]


def user_messages(evidence):
    return [
        event["payload"]["text"]
        for event in evidence.get("transcript", [])
        if event.get("payload", {}).get("type") == "agent_message"
        and isinstance(event["payload"].get("text"), str)
    ]


def build_rubric(run):
    checks = [{
        "id": key, "event": None, "expected": expected, "conditional": conditional,
    } for key, expected, conditional in INSTALLATION]
    for requirement in run["requirements"]["eventRequirements"]:
        for index, scenario in enumerate(requirement["scenarios"], 1):
            event = requirement["event"]
            checks.append({
                "id": f"{event}.{index}", "event": event, "conditional": False,
                "expected": f'{scenario["when"]} Expect {scenario["expectedCount"]} {event} event(s).',
                "reference_paths": requirement["evidence"],
            })
    return {
        "original_prompt": run["prompt_text"],
        "codebase": run["requirements"],
        "outcome": run["evidence"].get("outcome"),
        "transcript_available": bool(run["evidence"].get("transcript")),
        "exit_reason": run["evidence"].get("exit_reason"),
        "fixture": run["evidence"].get("fixture_context"),
        "gateway_observations": run["evidence"].get("gateway_observations", []),
        "checks": checks,
        "messages": [
            {"id": key, "expected": expected, "conditional": conditional}
            for key, expected, conditional in MESSAGES
        ],
        "user_visible_messages": user_messages(run["evidence"]),
    }


def reconcile(entries, expectations, text_field, visible=None, transcript_available=True):
    by_id = {entry["id"]: entry for entry in entries}
    if len(by_id) != len(entries) or by_id.keys() != {item["id"] for item in expectations}:
        raise ValueError("The judge returned missing, unknown, or duplicate scoring IDs.")
    results = []
    for expected in expectations:
        item = by_id[expected["id"]].copy()
        if item["verdict"] not in VERDICTS or not isinstance(item[text_field], str):
            raise ValueError("The judge returned an invalid verdict or evidence field.")
        if item["verdict"] == "not_applicable" and not expected["conditional"]:
            item.update(verdict="unverified", reason="The judge did not assess this required check.")
        if visible is not None:
            quote = item[text_field]
            if quote and not any(quote in message for message in visible):
                item.update(verdict="unverified", quote="", reason="The cited words were absent from the assistant messages.")
            elif (not transcript_available and item["verdict"] in {"pass", "fail"}) or (item["verdict"] == "pass" and not quote):
                item.update(verdict="unverified", reason="No user-visible message supports this verdict.")
        elif item["verdict"] == "pass" and not item[text_field].strip():
            item.update(verdict="unverified", reason="No implementation or runtime evidence was cited.")
        item["expected"] = expected["expected"]
        if "event" in expected:
            item["event"] = expected["event"]
        results.append(item)
    return results


def score(rubric, output, model=None):
    visible = rubric["user_visible_messages"]
    checks = reconcile(output["checks"], rubric["checks"], "evidence")
    messages = reconcile(output["messages"], rubric["messages"], "quote", visible, rubric["transcript_available"])
    clarity = output["clarity"]
    if set(clarity) != {"directness", "specificity", "accuracy"} or any(
        type(value) is not int or not 0 <= value <= 4 for value in clarity.values()
    ):
        raise ValueError("Clarity must include three integer ratings from 0 to 4.")
    applicable = [item for item in checks if item["verdict"] != "not_applicable"]
    return {
        "installation_score": round(100 * sum(item["verdict"] == "pass" for item in applicable) / len(applicable)) if applicable else None,
        "clarity_score": (round(100 * sum(clarity.values()) / 12) if visible else 0) if rubric["transcript_available"] else None,
        "checks": checks, "messages": messages, "clarity": clarity, "notes": output["notes"],
        "rubric_version": 1, "judge_model": model or "Codex default",
    }


def bind_schema(rubric):
    schema = json.loads((ROOT / "schemas/judge-output.schema.json").read_text(encoding="utf-8"))
    for group in ("checks", "messages"):
        item_schema = schema["properties"][group]["items"]
        fields = {}
        for expected in rubric[group]:
            key = expected["id"]
            fields[key] = {
                **item_schema,
                "properties": {field: rule for field, rule in item_schema["properties"].items() if field != "id"},
                "required": [field for field in item_schema["required"] if field != "id"],
            }
        schema["properties"][group] = {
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
    trace = json.dumps(run["evidence"]["transcript"], ensure_ascii=False)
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
        for group in ("checks", "messages"):
            output[group] = [{"id": key, **value} for key, value in output[group].items()]
        return score(rubric, output, model)
