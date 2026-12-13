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
        "transcript": [],
    }


def judge_output(rubric):
    return {
        "checks": [
            {"id": check["id"], "verdict": "pass", "evidence": "fixtures/app.js:handler", "reason": "Verified."}
            for check in rubric["checks"]
        ],
        "notes": "Synthetic test.",
        "unexpected_events": [],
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
        self.assertEqual(ready["requirements"]["eventRequirements"][3]["event"], "StartTrial")
        item = ready["requirements"]["eventRequirements"][3]
        check = build_rubric(ready)["checks"][7]
        self.assertEqual(check["instructions"], item["instructions"])
        self.assertEqual(check["file_hint"], item["fileHint"])
        self.assertNotIn(item["instructions"], ready["prompt_text"])
        self.app.launch_evaluation(run["id"], {"model": "judge-model"})
        self.app.jobs.submit(lambda: None).result(10)
        completed = self.store.run(run["id"])
        self.assertEqual(completed["status"], "complete")
        self.assertEqual(completed["installation_score"], 100)
        self.assertEqual(completed["result"]["judge_model"], "judge-model")
        self.assertEqual(self.store.prompts()[0]["overall_score"], 100)
        saved = self.store.save_prompt("New revision", "New prompt", prompt["id"])
        self.assertEqual(saved["revision"], 2)
        self.assertIsNone(self.store.prompts()[0]["overall_score"])
        self.assertEqual(self.store.run(run["id"])["prompt_text"], ready["prompt_text"])

    def test_requires_evidence_for_installation(self):
        rubric = build_rubric({
            "prompt_text": "Test", "requirements": self.app.catalog[0], "evidence": evidence(None),
        })
        output = judge_output(rubric)
        output["checks"][0]["evidence"] = ""
        results = score(rubric, output)
        self.assertEqual(results["checks"][0]["verdict"], "unverified")
        self.assertLess(results["installation_score"], 100)

    def test_scorecard_separates_presence_and_correctness(self):
        rubric = build_rubric({"prompt_text": "Install", "requirements": self.app.catalog[0], "evidence": evidence(None)})
        output = judge_output(rubric)
        for check in output["checks"]:
            check["verdict"] = "pass" if check["id"] == "Browser pixel.installed" else "fail"
        output["unexpected_events"] = [{"event":"Contact", "evidence":"contact.py:submit"}]
        result = score(rubric, output)
        self.assertEqual(result["installation_score"], 20)
        self.assertEqual(result["event_counts"], {"expected":5, "installed":1, "correct":0})
        self.assertEqual(result["unexpected_events"][0]["event"], "Contact")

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
        self.store.save_evaluation(run_id, self.annotate(self.store.run(run_id), "test"))
        self.assertEqual(self.store.prompts()[0]["overall_score"], 100)
        self.store.delete_run(run_id)
        self.assertFalse(folder.exists())
        self.assertIsNone(self.store.prompts()[0]["overall_score"])
        self.assertEqual([row["id"] for row in self.store.runs()], [other])
        with self.assertRaises(LookupError):
            self.store.delete_run(run_id)
        self.assertGreater(Store(self.store.path).create_run(*args), run_id)

    def test_catalog_has_event_placement_instructions(self):
        for codebase in self.app.catalog:
            names = [entry["event"] for entry in codebase["eventRequirements"]]
            self.assertIn("Browser pixel", names)
            self.assertEqual(len(names), len(set(names)))
            for entry in codebase["eventRequirements"]:
                self.assertTrue(entry["fileHint"].strip())
                self.assertTrue(entry["instructions"].strip())
            self.assertEqual(codebase["requirementsVersion"], 3)

    def test_missing_instructions_rejected(self):
        base = json.loads(json.dumps(self.app.catalog[0]))
        del base["eventRequirements"][0]["instructions"]
        with self.assertRaisesRegex(ValueError, "instructions"):
            Application(self.store, catalog=[base])


if __name__ == "__main__":
    unittest.main()
