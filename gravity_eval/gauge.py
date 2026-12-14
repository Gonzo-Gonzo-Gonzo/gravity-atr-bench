"""Run one prompt with the local Gauge CLI and collect its evidence."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

from .snapshots import snapshot
from .isolation import gateway_image_id


ROOT = Path(__file__).resolve().parent.parent
GAUGE_CLI = ROOT / "node_modules" / "@withgauge" / "cli" / "dist" / "index.js"
RUNS = ROOT / ".gravity" / "runs"
RUNTIME_IMAGE = "gravity-eval-runtime:1"
GATEWAY_ACTIONS = ("conversion", "fixture", "blocked", "body-denied")
PROVIDERS = {"CODEX_CLI": "openai", "CLAUDE_CODE": "anthropic", "PI": "openrouter"}
API_KEY_VARIABLES = {"openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY",
                     "openrouter": "OPENROUTER_API_KEY"}
PROFILE = "gravity"


def gauge_env():
    excluded = {*API_KEY_VARIABLES.values(), "TYPESAFE_API_KEY", "CODEX_API_KEY",
                "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN"}
    return {name: value for name, value in os.environ.items() if name not in excluded}


def configured_api_key(agent):
    return os.environ.get(API_KEY_VARIABLES[PROVIDERS[agent]], "").strip()


def create_profile(directory, agent, api_key=None):
    env = {**gauge_env(), "XDG_CONFIG_HOME": directory}
    provider = PROVIDERS[agent]
    options = ["--auth", "access_token"]
    if api_key is not None:
        env["GRAVITY_RUN_API_KEY"] = api_key
        options = ["--auth", "api_key", "--env", "GRAVITY_RUN_API_KEY"]
    result = subprocess.run(
        ["node", str(GAUGE_CLI), "local", "profiles", "set", PROFILE,
         "--agent", agent, "--provider", provider, *options, "-o", "json"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=10,
    )
    result.check_returncode()
    return env


def logged_in_cli(agent):
    if agent == "CODEX_CLI":
        name, args = "codex", ["login", "status"]
    elif agent == "CLAUDE_CODE":
        name, args = "claude", ["auth", "status", "--json"]
    else:
        return None
    cli = shutil.which(name)
    if os.environ.get("WSL_DISTRO_NAME") and (not cli or cli.startswith("/mnt/")):
        cli = shutil.which(str(Path.home() / ".local/bin" / name)) or cli
    if not cli:
        return None
    try:
        result = subprocess.run([cli, *args], capture_output=True, encoding="utf-8",
                                errors="replace", timeout=10, env=gauge_env())
        if result.returncode:
            return None
        if agent == "CODEX_CLI":
            ready = "logged in using chatgpt" in (result.stdout + result.stderr).casefold()
        else:
            status = json.loads(result.stdout)
            ready = isinstance(status, dict) and status.get("loggedIn") is True
        return cli if ready else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def cli_login_ready(agent):
    return bool(logged_in_cli(agent))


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


def simulate(run_id, prompt, codebase, agent, model, fixture, cli_version=None, *, api_key=None):
    """Use a fresh persistent Gauge workspace for the given application run."""
    if not hasattr(os, "getuid"):
        raise RuntimeError("Gauge local runs need a Unix host. On Windows, start the app inside WSL.")
    if not GAUGE_CLI.is_file():
        raise RuntimeError("Install the pinned Gauge CLI with npm ci in the app directory.")
    if agent not in PROVIDERS or not model.strip():
        raise ValueError("Select a supported coding agent and model.")
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", str(run_id)):
        raise ValueError("Invalid run ID.")

    # Resolve the approved image tags to immutable IDs before handing them to Gauge.
    gateway = gateway_image_id()
    runtime = runtime_image_id()
    workspace = RUNS / str(run_id)
    prepare_workspace(workspace, prompt, codebase, agent, model, fixture, cli_version)
    command = [
        "node", str(GAUGE_CLI), "run", "--local", "--apply", "case.json",
        "--gateway-image", gateway, "--runtime-image", runtime,
        "--profile", PROFILE, "--yes", "-o", "json",
    ]
    try:
        with TemporaryDirectory(prefix="gravity-gauge-") as directory:
            env = create_profile(directory, agent, api_key)
            result = subprocess.run(
                command, cwd=workspace, capture_output=True, encoding="utf-8", errors="replace", env=env,
            )
    except OSError as exc:
        raise RuntimeError("Could not start Node.js for the installed Gauge CLI.") from exc
    except subprocess.SubprocessError as exc:
        raise RuntimeError("Could not configure Gauge credentials for this run.") from exc
    stdout, stderr = result.stdout, result.stderr
    if api_key:
        stdout, stderr = stdout.replace(api_key, "[redacted]"), stderr.replace(api_key, "[redacted]")
    (workspace / "gauge.stderr.log").write_text(stderr, encoding="utf-8")
    (workspace / "gauge.stdout.log").write_text(stdout, encoding="utf-8")
    try:
        batch = json.loads(stdout)
        summary, = batch["runs"]
    except (ValueError, KeyError, TypeError) as exc:
        detail = stderr.strip().splitlines()[-4:]
        raise RuntimeError("Gauge did not complete a single local session. " + " ".join(detail)) from exc
    # Gauge can return an error status for a failed agent session with useful evidence.
    evidence = read_evidence(workspace, summary)
    if api_key:
        evidence = json.loads(json.dumps(evidence).replace(api_key, "[redacted]"))
    if cli_version:
        evidence["cli_snapshot"] = {"version": cli_version, "integrity": (workspace / "cli-integrity.txt").read_text().strip()}
    return evidence
