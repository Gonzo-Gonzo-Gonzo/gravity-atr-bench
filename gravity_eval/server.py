"""Single-user web API and background jobs for the local evaluation app."""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from .gauge import PROVIDERS, cli_login_ready, configured_api_key
from .investigation import TIMELINE_TYPES, investigate, investigator_login
from .snapshots import versions
from .judge import evaluate
from .store import ROOT, Store

STATIC = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/styles.css": ("styles.css", "text/css"),
}
MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,119}\Z")


def required_text(data, key, limit):
    value = data.get(key)
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{key} must be text between 1 and {limit} characters.")
    return value.strip()


def identifier(value):
    if type(value) is not int or not 0 < value < 2**63:
        raise ValueError("Expected a positive integer ID.")
    return value


def model_id(data):
    value = required_text(data, "model", 120)
    if not MODEL_ID.fullmatch(value):
        raise ValueError("Model must be a valid model identifier.")
    return value


DEFAULT_WORKERS = 10


def worker_count(data):
    workers = data.get("workers", DEFAULT_WORKERS)
    if type(workers) is not int or workers < 1 or workers > 100:
        raise ValueError("Parallel workers must be a whole number from 1 to 100.")
    return workers


def run_settings(data):
    agent = required_text(data, "agent", 30)
    if agent not in PROVIDERS:
        raise ValueError("Select a supported coding agent.")
    advertiser = required_text({"advertiser": data.get("advertiser", "yipee")}, "advertiser", 120)
    if not advertiser.isprintable():
        raise ValueError("Advertiser must fit on one line.")
    count = data.get("sample_size", 1)
    if type(count) is not int or not 1 <= count <= 100:
        raise ValueError("Sample size must be a whole number from 1 to 100.")
    return agent, advertiser, count, identifier(data.get("input_id"))


def run_api_key(agent, models, data):
    mode = data.get("auth_mode", "cli")
    if agent == "PI" and (mode != "api_key" or any(not model.startswith("openrouter/") for model in models)):
        raise ValueError("For Pi, select an OpenRouter model and use an OpenRouter API key.")
    if mode == "cli":
        if not cli_login_ready(agent):
            raise ValueError("An active CLI login is required for the selected coding agent.")
        return None
    if mode != "api_key":
        raise ValueError("Choose CLI login or API key.")
    if data.get("confirm_api_cost") is not True:
        raise ValueError("Confirm the provider may bill your API account before starting a run.")
    key = data.get("api_key", "")
    if not isinstance(key, str):
        raise ValueError("Enter a valid API key.")
    key = key.strip() or configured_api_key(agent)
    if agent == "PI" and not re.fullmatch(r"sk-or-v1-[0-9a-f]{64}", key):
        raise ValueError("Enter an OpenRouter API key starting with sk-or-v1-.")
    if not re.fullmatch(r"[A-Za-z0-9._~+/=-]{8,512}", key):
        raise ValueError("Enter a valid API key for the selected provider.")
    return key


class Application:
    def __init__(self, store, catalog=None, simulator=None, judge=evaluate, investigator=investigate):
        self.store = store
        self.catalog = catalog if catalog is not None else json.loads(
            (ROOT / "cases/codebases.json").read_text(encoding="utf-8")
        )
        for base in self.catalog:
            version = base.get("requirementsVersion", 1)
            if not isinstance(base.get("platform"), str) or not base["platform"].strip():
                raise ValueError(f"{base['name']} requires a platform")
            if version >= 3 or catalog is None:
                for item in base["eventRequirements"]:
                    fields = ("event", "fileHint") if version >= 4 else ("event", "fileHint", "instructions")
                    for key in fields:
                        if not isinstance(item.get(key), str) or not item[key].strip():
                            raise ValueError(f"{base['name']} / {item.get('event', '?')} requires {key}")
                    if version >= 4:
                        for key in ("musts", "mustNots"):
                            rules = item.get(key)
                            if (not isinstance(rules, list) or (key == "musts" and not rules)
                                    or any(not isinstance(rule, str) or not rule.strip() for rule in rules)):
                                raise ValueError(f"{base['name']} / {item['event']} requires valid {key}")
        self.simulator = simulator or simulate
        self.judge = judge
        self.investigator = investigator
        self.jobs = ThreadPoolExecutor(max_workers=DEFAULT_WORKERS)
        self.investigation_jobs = ThreadPoolExecutor(max_workers=1)

    def _codebase(self, name):
        selected = next((item for item in self.catalog if item["name"] == name), None)
        if selected is None:
            raise LookupError("Codebase does not exist.")
        return selected

    def launch(self, data):
        workers = worker_count(data)
        selected = self._codebase(required_text(data, "codebase", 120))
        agent, advertiser, count, input_id = run_settings(data)
        model = model_id(data)
        api_key = run_api_key(agent, [model], data)
        ids = self.store.create_samples(None, selected, agent, model, advertiser, count, input_id)
        self._queue_simulations(ids, api_key, workers)
        if "sample_size" in data:
            return {"run_ids": ids}
        return self.store.run(ids[0])

    def launch_batch(self, data):
        workers = worker_count(data)
        name = required_text(data, "name", 120)
        if not name.isprintable():
            raise ValueError("Batch name must fit on one line.")
        codebases = data.get("codebases")
        if not isinstance(codebases, list) or not codebases:
            raise ValueError("Select at least one codebase.")
        models = data.get("models")
        if not isinstance(models, list) or not models:
            raise ValueError("Select at least one model.")
        codebase_names = dict.fromkeys(required_text({"codebase": item}, "codebase", 120) for item in codebases)
        selected = [self._codebase(item) for item in codebase_names]
        models = list(dict.fromkeys(model_id({"model": item}) for item in models))
        agent, advertiser, count, input_id = run_settings(data)
        api_key = run_api_key(agent, models, data)
        batch = self.store.create_batch(name, selected, agent, models, advertiser, count, input_id)
        self._queue_simulations(batch["run_ids"], api_key, workers)
        return batch

    def rerun_batch(self, batch_id, data):
        workers = worker_count(data)
        runs = [run for run in self.store.runs() if run["batch_id"] == batch_id]
        if not runs:
            raise LookupError("Batch has no remaining runs.")
        agents = {run["agent"] for run in runs}
        if len(agents) != 1:
            raise ValueError("A batch rerun requires a single coding agent.")
        api_key = run_api_key(agents.pop(), {run["model"] for run in runs}, data)
        batch = self.store.rerun_batch(batch_id)
        self._queue_simulations(batch["run_ids"], api_key, workers)
        return batch

    def retry_failed_batch(self, batch_id, data):
        workers = worker_count(data)
        failed = [run for run in self.store.runs() if run["batch_id"] == batch_id and run["status"] == "failed"]
        if not failed:
            raise ValueError("This batch has no failed runs.")
        key = run_api_key(failed[0]["agent"], {run["model"] for run in failed}, data)
        attempts = self.store.retry_runs([run["id"] for run in failed])
        self._queue_simulations(attempts, key, workers)
        return {"id": batch_id, "run_ids": attempts}

    def retry_run(self, run_id, data):
        run = self.store.run(run_id)
        if run["status"] != "failed":
            raise ValueError("Only failed runs can be retried.")
        key = run_api_key(run["agent"], [run["model"]], data)
        attempt, = self.store.retry_runs([run_id])
        self._queue_simulations([attempt], key)
        return {"id": attempt}

    def _queue_simulations(self, run_ids, api_key, workers=DEFAULT_WORKERS):
        if workers != DEFAULT_WORKERS:
            pool = ThreadPoolExecutor(max_workers=min(workers, len(run_ids)))
            try:
                for run_id in run_ids:
                    pool.submit(self.run_simulation, run_id, api_key)
            finally:
                pool.shutdown(wait=False)
            return
        for run_id in run_ids:
            self.jobs.submit(self.run_simulation, run_id, api_key)

    def run_simulation(self, run_id, api_key=None):
        self.store.transition(run_id, ("queued",), "running")
        run = self.store.run(run_id)
        try:
            result = self.simulator(run, api_key=api_key) if api_key else self.simulator(run)
            self.store.save_evidence(run_id, result)
        except Exception as exc:
            message = str(exc)
            self.store.save_error(run_id, "failed", message.replace(api_key, "[redacted]") if api_key else message)

    def launch_evaluation(self, run_id):
        previous = self.store.run(run_id)
        if not previous["evidence"]:
            raise ValueError("Run the simulation to collect evidence before evaluating it.")
        previous_status = previous["status"]
        if previous_status not in ("ready", "complete"):
            raise ValueError("This job cannot start in its current state.")
        self.store.transition(run_id, (previous_status,), "evaluating")
        self.jobs.submit(self.run_evaluation, run_id, previous_status)
        return self.store.run(run_id)

    def launch_batch_evaluation(self, batch_id):
        jobs = self.store.start_batch_evaluation(batch_id)
        for run_id, previous_status in jobs:
            self.jobs.submit(self.run_evaluation, run_id, previous_status)
        return {"run_ids": [run_id for run_id, _ in jobs]}

    def run_evaluation(self, run_id, previous_status):
        try:
            self.store.save_evaluation(run_id, self.judge(self.store.run(run_id)))
        except Exception as exc:
            self.store.save_error(run_id, previous_status, str(exc))

    def launch_investigation(self, run_id, data):
        model = "" if data.get("model", "") == "" else model_id(data)
        run = self.store.run(run_id)
        evidence = run["evidence"] or {}
        if not (run["status"] == "failed" or evidence.get("outcome") or evidence.get("exit_reason")
                or (evidence.get("diff") or "").strip()
                or any((event.get("payload") or {}).get("type") in TIMELINE_TYPES
                       for event in evidence.get("transcript") or [])):
            raise ValueError("This run has no recorded session steps to investigate.")
        if not investigator_login():
            raise ValueError("Sign in to the Codex CLI with ChatGPT to investigate this run.")
        self.store.start_investigation(run_id, model)
        self.investigation_jobs.submit(self.run_investigation, run, model)
        return self.store.run(run_id)["investigation"]

    def run_investigation(self, run, model):
        try:
            report = self.investigator(run, model)
        except Exception as exc:
            self.store.finish_investigation(run["id"], model, error=str(exc))
        else:
            self.store.finish_investigation(run["id"], model, report=report)


def simulate(run, *, api_key=None):
    from .gauge import simulate as simulate_with_gauge
    from .isolation import GATEWAY_URL, PIXEL_ID, PIXEL_SCRIPT_URL, fixture_for
    fixture = fixture_for(run["advertiser"], "0.1.0" if run["cli_version"] == "0.1.0" else None)
    evidence = simulate_with_gauge(run["id"], run["prompt_text"], run["requirements"], run["agent"],
                                   run["model"], fixture, run["cli_version"], api_key=api_key)
    evidence["fixture_context"] = {
        "advertiser": run["advertiser"], "pixel_id": PIXEL_ID,
        "pixel_script_url": PIXEL_SCRIPT_URL, "gateway_url": GATEWAY_URL,
        "shipping": "The runtime's GitHub push is local. A compare link is simulated.",
    }
    return evidence


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.dispatch()

    def do_POST(self):
        self.dispatch()

    def do_DELETE(self):
        self.dispatch()

    def dispatch(self):
        host = self.headers.get("Host")
        allowed = {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
        origin = self.headers.get("Origin")
        if host not in allowed or (origin and origin != f"http://{host}"):
            return self.respond({"error": "Open the application on localhost."}, HTTPStatus.FORBIDDEN)
        path = urlsplit(self.path).path
        app = self.server.application
        try:
            if self.command == "GET":
                if path in STATIC:
                    name, content_type = STATIC[path]
                    return self.send_content((ROOT / "web" / name).read_bytes(), content_type)
                if path == "/api/cli-versions":
                    return self.respond(versions())
                if path == "/api/catalog":
                    return self.respond(app.catalog)
                if path == "/api/harness-credentials":
                    return self.respond({agent: {"cli": cli_login_ready(agent),
                                                 "api_key": bool(configured_api_key(agent))}
                                         for agent in PROVIDERS})
                if path == "/api/investigator-login":
                    return self.respond({"ready": bool(investigator_login())})
                if path == "/api/inputs":
                    return self.respond(app.store.inputs())
                if path == "/api/prompts":
                    return self.respond(app.store.prompts())
                if path == "/api/batches":
                    return self.respond(app.store.batches())
                if path == "/api/runs":
                    return self.respond(app.store.runs())
                if path == "/api/progress":
                    return self.respond(app.store.runs(include_effort=True, exclude_environment_failures=True))
                if match := re.fullmatch(r"/api/runs/(\d+)", path):
                    return self.respond(app.store.run(identifier(int(match[1]))))
            elif self.command == "DELETE":
                if match := re.fullmatch(r"/api/runs/(\d+)", path):
                    run_id = identifier(int(match[1]))
                    app.store.delete_run(run_id)
                    return self.respond({"deleted": run_id})
            else:
                data = self.read_json()
                if path == "/api/inputs":
                    if "prompt_text" in data:
                        return self.respond(app.store.save_input(
                            None, required_text(data, "cli_version", 100), identifier(data.get("parent_id")),
                            prompt_text=required_text(data, "prompt_text", 30000),
                            revision_comment=required_text(data, "revision_comment", 4000),
                        ))
                    return self.respond(app.store.save_input(identifier(data.get("prompt_id")),
                        required_text(data, "cli_version", 100),
                        identifier(data["parent_id"]) if data.get("parent_id") is not None else None))
                if path == "/api/prompts":
                    parent = data.get("parent_id", data.get("id"))
                    return self.respond(app.store.save_prompt(
                        required_text(data, "name", 120), required_text(data, "text", 30000),
                        identifier(parent) if parent is not None else None,
                        required_text(data, "explanation", 4000) if parent is not None else None,
                    ))
                if path == "/api/runs":
                    return self.respond(app.launch(data), HTTPStatus.ACCEPTED)
                if path == "/api/batches":
                    return self.respond(app.launch_batch(data), HTTPStatus.ACCEPTED)
                if match := re.fullmatch(r"/api/runs/(\d+)/retry", path):
                    return self.respond(app.retry_run(identifier(int(match[1])), data), HTTPStatus.ACCEPTED)
                if match := re.fullmatch(r"/api/batches/(\d+)/retry-failed", path):
                    return self.respond(app.retry_failed_batch(identifier(int(match[1])), data), HTTPStatus.ACCEPTED)
                if match := re.fullmatch(r"/api/batches/(\d+)/rerun", path):
                    return self.respond(app.rerun_batch(identifier(int(match[1])), data), HTTPStatus.ACCEPTED)
                if match := re.fullmatch(r"/api/batches/(\d+|legacy)/evaluate", path):
                    batch_id = None if match[1] == "legacy" else identifier(int(match[1]))
                    return self.respond(app.launch_batch_evaluation(batch_id), HTTPStatus.ACCEPTED)
                if match := re.fullmatch(r"/api/runs/(\d+)/evaluate", path):
                    return self.respond(app.launch_evaluation(identifier(int(match[1]))), HTTPStatus.ACCEPTED)
                if match := re.fullmatch(r"/api/runs/(\d+)/investigate", path):
                    return self.respond(app.launch_investigation(identifier(int(match[1])), data), HTTPStatus.ACCEPTED)
        except (LookupError, FileNotFoundError) as exc:
            return self.respond({"error": str(exc)}, HTTPStatus.NOT_FOUND)
        except (ValueError, UnicodeError) as exc:
            return self.respond({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        return self.respond({"error": "Route not found."}, HTTPStatus.NOT_FOUND)

    def read_json(self):
        if self.headers.get_content_type() != "application/json":
            raise ValueError("Send JSON with Content-Type application/json.")
        size = int(self.headers.get("Content-Length", "0"))
        if not 0 < size <= 131072:
            raise ValueError("Invalid request size.")
        data = json.loads(self.rfile.read(size))
        if not isinstance(data, dict):
            raise ValueError("Send a JSON object.")
        return data

    def respond(self, value, status=HTTPStatus.OK):
        self.send_content(json.dumps(value).encode("utf-8"), "application/json", status)

    def send_content(self, body, content_type, status=HTTPStatus.OK):
        self.send_response(status)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)


def serve(port):
    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        store = Store()
        store.recover_interrupted_jobs()
        server.application = Application(store)
        print(f"Gravity evaluations at http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.application.jobs.shutdown(cancel_futures=True)
            server.application.investigation_jobs.shutdown(cancel_futures=True)
