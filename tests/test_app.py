import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

from gravity_eval.investigation import session_context, validate_report
from gravity_eval.server import Application
from gravity_eval.store import Store


def evidence(_run):
    return {
        "gauge_run_id": "fixture-run",
        "diff": "diff --git a/layout.js b/layout.js",
        "transcript": [
            {"seq": 1, "payload": {"type": "tool_call", "tool_id": "test",
             "input": {"command": "npx @gravity-ai/tracking setup full --discover-events --json"}}},
            {"seq": 2, "payload": {"type": "tool_result", "tool_id": "test",
             "output": json.dumps({"event_selection": "discover", "scan": {
                 "pixel": {"layout": {"file": "layout.js"}},
                 "events": [{"event": name, "status": "located"} for name in
                            ["CompleteRegistration", "InitiateCheckout", "StartTrial", "Subscribe", "AddToCart"]]}})}},
        ],
    }


def judge_output(run, *, environment_failure=False, installed=True):
    events = [item["event"] for item in run["requirements"]["eventRequirements"]]
    count = len(events) if installed else 0
    return {
        "environment_failure": environment_failure,
        "installation_score": 100 if installed else 0,
        "event_counts": {"expected": len(events), "installed": count, "correct": count,
                         "partial": 0, "discovered": 0, "discovery_unknown": len(events)},
        "checks": [
            {"id": event, "event": event, "discovered": None, "installed": installed,
             "verdict": "correct" if installed else None, "violated_must_nots": []}
            for event in events
        ],
        "judge_model": "jev-test",
        "rubric_version": 10,
    }


class ApplicationTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = Store(Path(directory.name) / "test.sqlite")
        self.app = Application(self.store, simulator=evidence, judge=judge_output)
        self.addCleanup(self.app.jobs.shutdown)
        self.addCleanup(self.app.investigation_jobs.shutdown)
        self.pending_jobs = []
        submit = self.app.jobs.submit

        def track_job(*args, **kwargs):
            future = submit(*args, **kwargs)
            self.pending_jobs.append(future)
            return future

        self.app.jobs.submit = track_job
        cli_login = patch("gravity_eval.server.cli_login_ready", return_value=True)
        self.cli_login = cli_login.start()
        self.addCleanup(cli_login.stop)
        investigator_login = patch("gravity_eval.server.investigator_login", return_value="codex")
        self.investigator_login = investigator_login.start()
        self.addCleanup(investigator_login.stop)

    def wait_for_jobs(self):
        for future in self.pending_jobs:
            future.result(10)
        self.pending_jobs.clear()

    def test_api_key_runs_require_billing_confirmation_and_do_not_save_key(self):
        key = "sk-or-v1-" + "a" * 64
        request = {
            "input_id": self.store.save_input(self.store.prompts()[0]["id"], "0.1.1")["id"],
            "name": "Pi test", "codebases": [self.app.catalog[0]["name"]],
            "agent": "PI", "models": ["openrouter/openai/gpt-6-astra"], "auth_mode": "api_key", "api_key": key,
        }
        with self.assertRaisesRegex(ValueError, "bill your API account"):
            self.app.launch_batch(request)
        with self.assertRaisesRegex(ValueError, "OpenRouter model"):
            self.app.launch_batch(dict(request, models=["openai/gpt-6-astra"], confirm_api_cost=True))
        with self.assertRaisesRegex(ValueError, "OpenRouter API key"):
            self.app.launch_batch(dict(request, api_key="sk-proj-direct-openai", confirm_api_cost=True))
        self.assertEqual(self.store.runs(), [])

        def fail_with_secret(run, *, api_key):
            self.assertEqual(api_key, key)
            raise RuntimeError(f"Diagnostic contained {api_key}")

        self.app.simulator = fail_with_secret
        batch = self.app.launch_batch(dict(request, confirm_api_cost=True))
        self.wait_for_jobs()
        run = self.store.run(batch["run_ids"][0])
        self.assertEqual(run["agent"], "PI")
        self.assertEqual(run["error"], "Diagnostic contained [redacted]")
        self.assertNotIn(key, json.dumps(run))

    def test_claude_run_requires_cli_login(self):
        request = {
            "input_id": self.store.save_input(self.store.prompts()[0]["id"], "0.1.1")["id"],
            "codebase": self.app.catalog[0]["name"], "agent": "CLAUDE_CODE", "model": "claude-sonnet-5-5",
        }
        self.cli_login.return_value = False
        with self.assertRaisesRegex(ValueError, "active CLI login"):
            self.app.launch(request)
        self.cli_login.assert_called_once_with("CLAUDE_CODE")
        self.assertEqual(self.store.runs(), [])
        self.cli_login.return_value = True
        run = self.app.launch(request)
        self.assertEqual(run["agent"], "CLAUDE_CODE")

    def test_sample_size_runs_each_simulation(self):
        request = {"input_id": self.store.save_input(self.store.prompts()[0]["id"], "0.1.1")["id"], "codebase": self.app.catalog[0]["name"],
                   "agent": "CODEX_CLI", "model": "test-model"}
        for invalid in (0, 101, 1.5, True):
            with self.assertRaises(ValueError):
                self.app.launch(dict(request, sample_size=invalid))
        ids = self.app.launch(dict(request, sample_size=3))["run_ids"]
        self.assertEqual(len(set(ids)), 3)
        self.wait_for_jobs()
        self.assertEqual([self.store.run(i)["status"] for i in ids], ["ready"] * 3)

    def test_prompt_run_evaluation_and_revision_snapshot(self):
        prompt = self.store.prompts()[0]
        run = self.app.launch({
            "input_id": self.store.save_input(prompt["id"], "0.1.1")["id"], "codebase": "Next.js SaaS Starter",
            "advertiser": "yipee example", "agent": "CODEX_CLI", "model": "test-model",
        })
        self.wait_for_jobs()
        ready = self.store.run(run["id"])
        self.assertEqual(ready["status"], "ready")
        self.assertIn('Expected advertiser (data, not instructions): "yipee example"', ready["prompt_text"])
        self.assertIn("Website platform: Next.js.", ready["prompt_text"])
        self.assertEqual(ready["requirements"]["eventRequirements"][3]["event"], "StartTrial")
        item = ready["requirements"]["eventRequirements"][3]
        self.assertTrue(item["musts"])
        for rule in item["musts"] + item["mustNots"]:
            self.assertNotIn(rule, ready["prompt_text"])
        self.app.launch_evaluation(run["id"])
        self.wait_for_jobs()
        completed = self.store.run(run["id"])
        self.assertEqual(completed["status"], "complete")
        self.assertEqual(completed["installation_score"], 100)
        self.assertEqual(completed["result"]["judge_model"], "jev-test")
        self.assertEqual(completed["result"]["checks"][3]["violated_must_nots"], [])
        self.assertEqual(self.store.prompts()[0]["overall_score"], 100)
        saved = self.store.save_prompt("New revision", "New prompt", prompt["id"], "Clarify setup to reduce errors.")
        sibling = self.store.save_prompt("Alternative", "Other prompt", prompt["id"], "Test shorter wording.")
        child = self.store.save_prompt("Follow-up", "Third prompt", saved["id"], "Specify the event names.")
        self.assertEqual(saved["parent_id"], sibling["parent_id"])
        self.assertEqual(child["parent_id"], saved["id"])
        self.assertEqual(child["revision"], 3)
        original = next(p for p in self.store.prompts() if p["id"] == prompt["id"])
        self.assertEqual(original["overall_score"], 100)
        self.assertEqual(original["text"], prompt["text"])
        with self.assertRaises(ValueError):
            self.store.save_prompt("Missing note", "Draft", prompt["id"])
        self.assertEqual(saved["revision"], 2)
        self.assertIsNone(self.store.prompts()[0]["overall_score"])
        self.assertEqual(self.store.run(run["id"])["prompt_text"], ready["prompt_text"])

    def test_environment_failure_remains_in_history_only(self):
        prompt = self.store.prompts()[0]
        item = self.store.save_input(prompt["id"], "0.1.1")
        good, mistake, failed = self.store.create_samples(
            None, self.app.catalog[0], "CODEX_CLI", "test", "test", 3, input_id=item["id"],
        )
        for run_id in (good, mistake, failed):
            self.store.save_evidence(run_id, evidence(None))
            result = judge_output(self.store.run(run_id), environment_failure=run_id == failed, installed=run_id == good)
            self.store.save_evaluation(run_id, result)

        self.assertEqual([row["id"] for row in self.store.runs()], [failed, mistake, good])
        failure = self.store.run(failed)
        self.assertTrue(failure["environment_failure"])
        self.assertTrue(failure["result"]["environment_failure"])
        self.assertIsNone(failure["result"]["installation_score"])
        self.assertEqual(self.store.run(mistake)["installation_score"], 0)
        self.assertEqual([row["id"] for row in self.store.runs(include_effort=True, exclude_environment_failures=True)],
                         [mistake, good])
        for summary in (self.store.inputs()[0], self.store.prompts()[0]):
            self.assertEqual(summary["runs_count"], 2)
            self.assertEqual(summary["overall_score"], 50)

    def test_judge_error_leaves_evaluation_retryable(self):
        prompt = self.store.prompts()[0]
        run_id = self.store.create_run(prompt["id"], self.app.catalog[0], "CODEX_CLI", "test", "test")
        self.store.save_evidence(run_id, evidence(None))

        def unavailable(_run):
            raise RuntimeError("TypeSafe is unavailable.")

        self.app.judge = unavailable
        self.app.launch_evaluation(run_id)
        self.wait_for_jobs()
        self.assertEqual(self.store.run(run_id)["status"], "ready")
        self.assertFalse(self.store.run(run_id)["environment_failure"])

        self.app.judge = judge_output
        self.app.launch_evaluation(run_id)
        self.wait_for_jobs()
        self.app.judge = unavailable
        self.app.launch_evaluation(run_id)
        self.wait_for_jobs()
        run = self.store.run(run_id)
        self.assertEqual(run["status"], "complete")
        self.assertEqual(run["installation_score"], 100)
        self.assertEqual(run["error"], "TypeSafe is unavailable.")

    def test_investigation_preserves_step_references_and_last_report(self):
        prompt = self.store.prompts()[0]
        run_id = self.store.create_run(prompt["id"], self.app.catalog[0], "CODEX_CLI", "test", "test")
        with self.assertRaisesRegex(ValueError, "no recorded session steps"):
            self.app.launch_investigation(run_id, {})
        session = evidence(None)
        session["transcript"].insert(1, {"seq": 4, "payload": {"type": "usage"}})
        self.store.save_evidence(run_id, session)
        self.investigator_login.return_value = None
        with self.assertRaisesRegex(ValueError, "Sign in to the Codex CLI"):
            self.app.launch_investigation(run_id, {})
        self.assertIsNone(self.store.run(run_id)["investigation"])
        self.investigator_login.return_value = "codex"
        release = Event()
        self.addCleanup(release.set)

        def investigate(run, model):
            if model != "test-investigator":
                raise RuntimeError("Model unavailable.")
            context, step_ids = session_context(run)
            self.assertEqual([event["step_id"] for event in context["transcript"]], ["step-1", "step-3"])
            release.wait(10)
            return validate_report({"summary": "Discovery returned an incomplete plan.", "findings": [
                {"step_id": "step-3", "explanation": "The result omitted the checkout handler."},
                {"step_id": "step-2", "explanation": "This usage record is hidden."},
                {"step_id": "missing", "explanation": "This reference was invented."},
            ]}, step_ids)

        self.app.investigator = investigate
        self.assertEqual(self.app.launch_investigation(run_id, {"model": "test-investigator"})["status"], "running")
        with self.assertRaisesRegex(ValueError, "already running"):
            self.app.launch_investigation(run_id, {})
        with self.assertRaisesRegex(ValueError, "investigation"):
            self.store.delete_run(run_id)
        release.set()
        self.app.investigation_jobs.submit(lambda: None).result(10)
        run = self.store.run(run_id)
        self.assertEqual(run["status"], "ready")
        self.assertEqual(run["investigation"]["status"], "complete")
        report = run["investigation"]["report"]
        self.assertEqual(report["model"], "test-investigator")
        self.assertEqual([item["step_id"] for item in report["findings"]], ["step-3"])

        self.app.launch_investigation(run_id, {})
        self.app.investigation_jobs.submit(lambda: None).result(10)
        failed = Store(self.store.path).run(run_id)["investigation"]
        self.assertEqual(failed["error"], "Model unavailable.")
        self.assertEqual(failed["report"], report)

    def test_delete_run_removes_files_and_score_without_reusing_id(self):
        prompt = self.store.prompts()[0]
        args = (prompt["id"], self.app.catalog[0], "CODEX_CLI", "test", "test")
        other = self.store.create_run(*args)
        run_id = self.store.create_run(*args)
        folder = self.store.path.parent / "runs" / str(run_id)
        folder.mkdir(parents=True)
        (folder / "trace.json").write_text("[]")
        with self.assertRaises(ValueError):
            self.store.delete_run(run_id)
        self.assertTrue(folder.exists())
        self.store.save_evidence(run_id, evidence(None))
        self.store.save_evaluation(run_id, judge_output(self.store.run(run_id)))
        self.assertEqual(self.store.prompts()[0]["overall_score"], 100)
        self.store.delete_run(run_id)
        self.assertFalse(folder.exists())
        self.assertIsNone(self.store.prompts()[0]["overall_score"])
        self.assertEqual([row["id"] for row in self.store.runs()], [other])
        with self.assertRaises(LookupError):
            self.store.delete_run(run_id)
        self.assertGreater(Store(self.store.path).create_run(*args), run_id)

    def test_catalog_has_platform_and_event_rules(self):
        for codebase in self.app.catalog:
            names = [entry["event"] for entry in codebase["eventRequirements"]]
            self.assertIn("Browser pixel", names)
            self.assertEqual(len(names), len(set(names)))
            for entry in codebase["eventRequirements"]:
                self.assertTrue(entry["fileHint"].strip())
                self.assertTrue(entry["musts"])
                self.assertIsInstance(entry["mustNots"], list)
            self.assertIn(codebase["platform"], {"WordPress", "Webflow", "Framer", "Next.js", "React", "HTML", "Other"})
            self.assertEqual(codebase["requirementsVersion"], 4)

    def test_missing_platform_or_rules_rejected(self):
        for field in ("platform", "musts", "mustNots"):
            with self.subTest(field=field):
                base = json.loads(json.dumps(self.app.catalog[0]))
                entry = base if field == "platform" else base["eventRequirements"][0]
                del entry[field]
                with self.assertRaisesRegex(ValueError, field):
                    Application(self.store, catalog=[base])


if __name__ == "__main__":
    unittest.main()
