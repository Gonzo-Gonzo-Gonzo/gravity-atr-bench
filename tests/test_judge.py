import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from gravity_eval.judge import API_KEY_FILE, api_key, build_questions, build_rubric, evaluate, score


def example_run():
    return {
        "prompt_text": "Set up Gravity.",
        "requirements": {
            "name": "Example Shop",
            "requirementsVersion": 4,
            "eventRequirements": [
                {"event": "Purchase", "fileHint": "orders.py",
                 "musts": ["Send the total.", "Wait for settlement."],
                 "mustNots": ["Send cardholder data."]},
                {"event": "Browser pixel", "fileHint": "layout.html",
                 "musts": ["Load the pixel once."], "mustNots": []},
                {"event": "AddToCart", "fileHint": "cart.py",
                 "musts": ["Send the product ID."], "mustNots": ["Send removal events."]},
            ],
        },
        "evidence": {
            "diff": "+ send_purchase(total=invoice.total)",
            "transcript": [{"seq": 1, "payload": {"type": "agent", "text": "Implemented Purchase."}}],
            "exit_reason": "Finished",
        },
        "discovery": {"suggested": ["Purchase"], "pixel_found": False},
    }


def model_response(questions, *, defaults=0, probabilities=None, choices=None):
    probabilities = probabilities or {}
    choices = choices or {}
    return {
        "model": "jev-test",
        "answers": {
            key: {"type": "choice", "choice": choices.get(key, "unknown")}
            if question["type"] == "choice"
            else {"type": "noul", "noul": probabilities.get(key, defaults)}
            for key, question in questions.items()
        },
    }


class JevJudgeTest(unittest.TestCase):
    def test_evaluate_posts_structured_session_and_all_questions_together(self):
        run = example_run()
        rubric = build_rubric(run)
        questions = build_questions(rubric)
        body = json.dumps(model_response(questions)).encode()
        with patch("gravity_eval.judge.api_key", return_value="test-key"), patch(
            "gravity_eval.judge.urlopen", return_value=io.BytesIO(body)
        ) as open_request:
            result = evaluate(run)

        open_request.assert_called_once()
        request = open_request.call_args.args[0]
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.full_url, "https://api.typesafe.ai/v1/systemone")
        self.assertEqual(request.get_header("Authorization"), "Bearer test-key")
        payload = json.loads(request.data)
        self.assertEqual(payload["state"]["session"]["transcript"], run["evidence"]["transcript"])
        self.assertEqual(payload["state"]["session"]["diff"], run["evidence"]["diff"])
        self.assertEqual(payload["state"]["session"]["exit_reason"], "Finished")
        self.assertEqual(payload["questions"], questions)
        self.assertIn("environment_failure", questions)
        self.assertEqual(questions["event_0_discovery"]["type"], "choice")
        self.assertEqual(questions["event_0_must_1"]["instructions"]["must"], "Wait for settlement.")
        self.assertEqual(questions["event_0_must_not_0"]["instructions"]["must_not"], "Send cardholder data.")
        self.assertEqual(result["judge_model"], "jev-test")

    def test_scores_musts_must_nots_and_environment_independently(self):
        rubric = build_rubric(example_run())
        output = model_response(build_questions(rubric), defaults=0.9, probabilities={
            "environment_failure": 0.79,
            "event_1_must_0": 0.69,
            "event_2_installed": 0.2,
        })
        result = score(rubric, output)
        purchase, pixel, cart = result["checks"]
        self.assertFalse(result["environment_failure"])
        self.assertEqual(result["environment_failure_score"], 0.79)
        self.assertEqual(purchase["verdict"], "correct")
        self.assertEqual(purchase["violated_must_nots"], ["Send cardholder data."])
        self.assertEqual(pixel["verdict"], "partial")
        self.assertFalse(cart["installed"])
        self.assertIsNone(cart["verdict"])
        self.assertEqual(cart["violated_must_nots"], ["Send removal events."])
        self.assertEqual(result["event_counts"], {
            "expected": 3, "installed": 2, "correct": 1, "partial": 1,
            "discovered": 1, "discovery_unknown": 2,
        })
        self.assertEqual(result["installation_score"], 67)
        output["answers"]["environment_failure"]["noul"] = 0.80
        self.assertTrue(score(rubric, output)["environment_failure"])

    def test_discovery_combines_captured_plan_and_agent_consideration(self):
        rubric = build_rubric(example_run())
        questions = build_questions(rubric)
        result = score(rubric, model_response(questions, choices={
            "event_0_discovery": "undiscovered",
            "event_1_discovery": "discovered",
            "event_2_discovery": "undiscovered",
        }))
        self.assertEqual([check["discovered"] for check in result["checks"]], [True, True, False])
        self.assertEqual(result["event_counts"]["discovered"], 2)
        self.assertEqual(result["event_counts"]["discovery_unknown"], 0)

    def test_rejects_missing_unknown_and_invalid_answers(self):
        rubric = build_rubric(example_run())
        questions = build_questions(rubric)
        for value in (True, "0.8", -0.1, 1.1, float("nan"), None):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "invalid Noul"):
                score(rubric, model_response(questions, defaults=value))
        output = model_response(questions)
        del output["answers"]["environment_failure"]
        with self.assertRaisesRegex(ValueError, "question IDs"):
            score(rubric, output)
        output = model_response(questions)
        output["answers"]["unknown"] = {"type": "noul", "noul": 1}
        with self.assertRaisesRegex(ValueError, "question IDs"):
            score(rubric, output)
        output = model_response(questions, choices={"event_0_discovery": "other"})
        with self.assertRaisesRegex(ValueError, "invalid Choice"):
            score(rubric, output)

    def test_legacy_snapshot_uses_original_instructions_and_unknown_discovery(self):
        run = example_run()
        run["requirements"]["requirementsVersion"] = 3
        run["requirements"]["eventRequirements"] = [
            {"event": "Purchase", "fileHint": "orders.py", "instructions": "Wait for settlement."},
        ]
        del run["discovery"]
        rubric = build_rubric(run)
        questions = build_questions(rubric)
        self.assertEqual(questions["event_0_must_0"]["instructions"]["must"], "Wait for settlement.")
        result = score(rubric, model_response(questions, defaults=0.9))
        self.assertIsNone(result["checks"][0]["discovered"])
        self.assertEqual(result["checks"][0]["verdict"], "correct")

    def test_keeps_structured_tail_when_session_transcript_is_oversized(self):
        run = example_run()
        run["evidence"]["transcript"] = [
            {"seq": n, "payload": {"type": "tool_result", "output": "x" * 1000}}
            for n in range(100)
        ]
        session = build_rubric(run)["state"]["session"]
        self.assertGreater(session["transcript_entries_omitted"], 0)
        self.assertEqual(session["transcript"][0]["seq"], 0)
        self.assertEqual(session["transcript"][-1]["seq"], 99)

    def test_key_file_and_environment_precedence(self):
        with TemporaryDirectory() as directory, patch("gravity_eval.judge.Path.home", return_value=Path(directory)):
            key_file = Path(directory) / API_KEY_FILE
            key_file.parent.mkdir(parents=True)
            key_file.write_text("# key\nTYPESAFE_API_KEY='file-key'\n", encoding="utf-8")
            with patch.dict("gravity_eval.judge.os.environ", {"TYPESAFE_API_KEY": ""}):
                self.assertEqual(api_key(), "file-key")
            with patch.dict("gravity_eval.judge.os.environ", {"TYPESAFE_API_KEY": "env-key"}):
                self.assertEqual(api_key(), "env-key")

    def test_http_error_stays_a_judge_error_and_hides_remote_body(self):
        error = HTTPError(
            "https://api.typesafe.ai/v1/systemone", 401, "Unauthorized", None,
            io.BytesIO(b"secret diagnostic"),
        )
        with patch("gravity_eval.judge.api_key", return_value="test-key"), patch(
            "gravity_eval.judge.urlopen", side_effect=error
        ), self.assertRaisesRegex(RuntimeError, "^TypeSafe rejected access"):
            evaluate(example_run())


if __name__ == "__main__":
    unittest.main()
