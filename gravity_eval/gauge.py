"""Run one prompt with the local Gauge CLI and collect its evidence."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess

from .snapshots import snapshot
from .isolation import gateway_image_id


ROOT = Path(__file__).resolve().parent.parent
GAUGE_CLI = ROOT / "node_modules" / "@withgauge" / "cli" / "dist" / "index.js"
RUNS = ROOT / ".gravity" / "runs"
RUNTIME_IMAGE = "gravity-eval-runtime:1"
GATEWAY_ACTIONS = ("conversion", "fixture", "blocked", "body-denied")


def prepare_workspace(workspace, prompt, codebase, agent, model, fixture, cli_version=None):
    workspace.mkdir(parents=True, exist_ok=False)
    config = {
        "version": 2,
        "inputs": {"gravity": {"type": "web-fixture", "path": "gravity-fixture.json"}},
    }
    if cli_version:
        data, integrity = snapshot(cli_version)
        (workspace / "tracking.tgz").write_bytes(data)
        (workspace / "cli-integrity.txt").write_text(integrity + "\n")
    if "repoPath" in codebase:
        path = Path(codebase["repoPath"])
        if not re.fullmatch(r"codebase-source/[A-Za-z0-9_-]+\.bundle", path.as_posix()):
            raise ValueError("Invalid catalogue bundle path.")
        source = (ROOT / path).resolve(strict=True)
        if source.parent != (ROOT / "codebase-source").resolve():
            raise ValueError("Bundle is outside the catalogue.")
        if not re.fullmatch(r"[0-9a-f]{40}", codebase["repoRef"]):
            raise ValueError("Local codebases require a pinned commit.")
        shutil.copyfile(source, workspace / "source.bundle")
        config["inputs"]["catalogue"] = {"type": "files", "paths": ["source.bundle"]}
        repo_url = "https://github.com/Gonzo-Gonzo-Gonzo/gravity-local-" + path.stem
    else:
        repo_url = codebase["repoUrl"]
    cases = {
        "version": 2,
        "cases": [{
            "key": "gravity-install",
            "prompt": prompt,
            "config": {
                "agents": [{"agent": agent, "models": [model]}],
                "sampleCount": 1,
                "repoUrl": repo_url,
                "repoRef": codebase["repoRef"],
                "inputs": list(config["inputs"]),
            },
        }],
    }
    for name, data in (
        ("gauge.json", config),
        ("case.json", cases),
        ("gravity-fixture.json", fixture),
    ):
        (workspace / name).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def runtime_image_id():
    try:
        result = subprocess.run(
            ["docker", "image", "inspect", RUNTIME_IMAGE],
            check=True,
            capture_output=True,
            text=True,
            timeout=20,
        )
        image, = json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise RuntimeError(
            f"Start Docker and build the evaluation runtime: "
            f"docker build -f Dockerfile.runtime -t {RUNTIME_IMAGE} ."
        ) from exc
    labels = image["Config"].get("Labels") or {}
    if labels.get("sh.gravity-eval.runtime") != "3":
        raise RuntimeError(f"Rebuild {RUNTIME_IMAGE} from Dockerfile.runtime.")
    return image["Id"]


def gateway_observations(path):
    """Copy structured fixture observations without gateway diagnostic logs."""
    if not path.is_file():
        return []
    observations = []
    with path.open(encoding="utf-8", errors="replace") as file:
        for line in file:
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if not isinstance(record, dict) or record.get("action") not in GATEWAY_ACTIONS:
                continue
            observation = {
                key: record[key] for key in ("action", "host", "path", "method", "status")
                if key in record and isinstance(record[key], (str, int))
            }
            if record["action"] == "conversion":
                observation["events"] = [
                    {key: row[key] for key in ("event_name", "event_id", "event_time", "attribution_fields") if key in row}
                    for row in record.get("events", []) if isinstance(row, dict)
                ]
            observations.append(observation)
    return observations


def read_evidence(workspace, summary):
    gauge_id = summary["id"]
    run = workspace / ".gauge" / "runs" / gauge_id / "attempts"
    attempts = sorted((p for p in run.glob("*") if p.name.isdecimal()), key=lambda p: int(p.name))
    session = attempts[-1] / "session" if attempts else run / "1" / "session"
    trace_path = session / "events.ndjson"
    diff_path = session / "diff.patch"
    transcript = []
    if trace_path.is_file():
        with trace_path.open(encoding="utf-8") as file:
            for line in file:
                if line.strip():
                    transcript.append(json.loads(line))

    return {
        "gauge_run_id": gauge_id,
        "outcome": summary.get("outcome"),
        "exit_reason": summary.get("detail") or summary.get("exitReason"),
        "model": summary.get("model"),
        "transcript": transcript,
        "diff": diff_path.read_text(encoding="utf-8") if diff_path.is_file() else None,
        "gateway_observations": gateway_observations(session / "gateway.log"),
    }


def simulate(run_id, prompt, codebase, agent, model, fixture, cli_version=None):
    """Use a fresh persistent Gauge workspace for the given application run."""
    if not hasattr(os, "getuid"):
        raise RuntimeError("Gauge local runs need a Unix host. On Windows, start the app inside WSL.")
    if not GAUGE_CLI.is_file():
        raise RuntimeError("Install the pinned Gauge CLI with npm ci in the app directory.")
    if agent != "CODEX_CLI" or not model.strip():
        raise ValueError("Select Codex CLI and a model for the isolated runtime.")
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", str(run_id)):
        raise ValueError("Invalid run ID.")

    # Resolve the approved image tags to immutable IDs before handing them to Gauge.
    gateway = gateway_image_id()
    runtime = runtime_image_id()
    workspace = RUNS / str(run_id)
    prepare_workspace(workspace, prompt, codebase, agent, model, fixture, cli_version)
    command = [
        "node", str(GAUGE_CLI), "run", "--local", "--apply", "case.json",
        "--gateway-image", gateway, "--runtime-image", runtime, "--yes", "-o", "json",
    ]
    try:
        result = subprocess.run(
            command, cwd=workspace, capture_output=True, encoding="utf-8", errors="replace",
            env={name: value for name, value in os.environ.items() if name != "TYPESAFE_API_KEY"},
        )
    except OSError as exc:
        raise RuntimeError("Could not start Node.js for the installed Gauge CLI.") from exc
    (workspace / "gauge.stderr.log").write_text(result.stderr, encoding="utf-8")
    (workspace / "gauge.stdout.log").write_text(result.stdout, encoding="utf-8")
    try:
        batch = json.loads(result.stdout)
        summary, = batch["runs"]
    except (ValueError, KeyError, TypeError) as exc:
        detail = result.stderr.strip().splitlines()[-4:]
        raise RuntimeError("Gauge did not complete a single local session. " + " ".join(detail)) from exc
    # Gauge can return an error status for a failed agent session with useful evidence.
    evidence = read_evidence(workspace, summary)
    if cli_version:
        evidence["cli_snapshot"] = {"version": cli_version, "integrity": (workspace / "cli-integrity.txt").read_text().strip()}
    return evidence
