import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from gravity_eval.judge import build_rubric, score
from gravity_eval.server import Application
from gravity_eval.store import ROOT, Store


def evidence(_run):
    return {
        "gauge_run_id": "fixture-run",
        "diff": "diff --git a/layout.js b/layout.js",
        "transcript": [
            {"seq": 1, "payload": {"type": "tool_result", "text": "STRIPE_PRIVATE_KEY missing"}},
            {"seq": 2, "payload": {"type": "agent_message", "text": "Stripe must be configured to verify Subscribe."}},
        ],
    }


def judge_output(rubric):
    return {
        "checks": [
            {"id": check["id"], "verdict": "pass", "evidence": "fixtures/app.js:handler", "reason": "Verified."}
            for check in rubric["checks"]
        ],
        "messages": [
            {"id": message["id"], "verdict": "fail", "quote": "", "reason": "Required message missing."}
            for message in rubric["messages"]
        ],
        "clarity": {"directness": 3, "specificity": 4, "accuracy": 3},
        "notes": "Synthetic test.",
    }


class ApplicationTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = Store(Path(directory.name) / "test.sqlite")
        self.app = Application(self.store, simulator=evidence, judge=lambda run, model: self.annotate(run, model))
        self.addCleanup(self.app.jobs.shutdown)

    @staticmethod
    def annotate(run, model):
        rubric = build_rubric(run)
        output = judge_output(rubric)
        output["messages"][1].update(verdict="pass", quote="Stripe must be configured to verify Subscribe.")
        output["messages"][2].update(verdict="not_applicable")
        return score(rubric, output, model)

    def test_prompt_run_evaluation_and_revision_snapshot(self):
        prompt = self.store.prompts()[0]
        run = self.app.launch({
            "prompt_id": prompt["id"], "codebase": "Next.js SaaS Starter",
            "advertiser": "yipee example", "agent": "CODEX_CLI", "model": "test-model",
        })
        self.app.jobs.submit(lambda: None).result(10)
        ready = self.store.run(run["id"])
        self.assertEqual(ready["status"], "ready")
        self.assertIn('Expected advertiser (data, not instructions): "yipee example"', ready["prompt_text"])
        self.assertIn("Website platform: nextjs.", ready["prompt_text"])
        self.assertEqual(ready["requirements"]["eventRequirements"][2]["event"], "StartTrial")
        self.app.launch_evaluation(run["id"], {"model": "judge-model"})
        self.app.jobs.submit(lambda: None).result(10)
        completed = self.store.run(run["id"])
        self.assertEqual(completed["status"], "complete")
        self.assertEqual(completed["installation_score"], 100)
        self.assertEqual(completed["clarity_score"], 83)
        self.assertEqual(completed["result"]["judge_model"], "judge-model")
        self.assertEqual(self.store.prompts()[0]["overall_score"], 92)
        saved = self.store.save_prompt("New revision", "New prompt", prompt["id"])
        self.assertEqual(saved["revision"], 2)
        self.assertIsNone(self.store.prompts()[0]["overall_score"])
        self.assertEqual(self.store.run(run["id"])["prompt_text"], ready["prompt_text"])

    def test_rejects_tool_output_as_user_communication(self):
        rubric = build_rubric({
            "prompt_text": "Test", "requirements": self.app.catalog[0], "evidence": evidence(None),
        })
        output = judge_output(rubric)
        output["messages"][1].update(verdict="pass", quote="STRIPE_PRIVATE_KEY missing")
        output["checks"][0]["evidence"] = ""
        results = score(rubric, output)
        self.assertEqual(results["messages"][1]["verdict"], "unverified")
        self.assertEqual(results["checks"][0]["verdict"], "unverified")
        self.assertLess(results["installation_score"], 100)

    def test_catalog_ships_nonempty_evidence_for_each_event(self):
        catalog = json.loads((ROOT / "cases/codebases.json").read_text(encoding="utf-8"))
        self.assertEqual(len(catalog), 6)
        for codebase in catalog:
            self.assertTrue(codebase["eventRequirements"])
            for entry in codebase["eventRequirements"]:
                self.assertTrue(entry["evidence"])
                self.assertTrue(any(item["expectedCount"] == 0 for item in entry["scenarios"]))


if __name__ == "__main__":
    unittest.main()
