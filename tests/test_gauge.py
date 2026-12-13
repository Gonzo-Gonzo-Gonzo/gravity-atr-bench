import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from gravity_eval import gauge


class GaugeTests(unittest.TestCase):
    def test_local_run_attaches_selected_bundle_and_advertiser_fixture(self):
        from gravity_eval.isolation import fixture_for

        catalog = json.loads((gauge.ROOT / "cases/codebases.json").read_text(encoding="utf-8"))
        base = next(entry for entry in catalog if "repoPath" in entry)
        source = gauge.ROOT / base["repoPath"]
        fixture = fixture_for("Test studio")
        with TemporaryDirectory() as directory:
            workspace = Path(directory) / "run"
            gauge.prepare_workspace(workspace, "Install tracking", base, "CODEX_CLI", "model", fixture)
            inputs = json.loads((workspace / "gauge.json").read_text())["inputs"]
            case, = json.loads((workspace / "case.json").read_text())["cases"]
            self.assertEqual(set(case["config"]["inputs"]), {"gravity", "catalogue"})
            self.assertEqual(inputs["catalogue"], {"type": "files", "paths": ["source.bundle"]})
            self.assertEqual((workspace / "source.bundle").read_bytes(), source.read_bytes())
            self.assertEqual(json.loads((workspace / inputs["gravity"]["path"]).read_text()), fixture)
            self.assertEqual(case["config"]["repoRef"], base["repoRef"])
            self.assertEqual(case["config"]["repoUrl"], "https://github.com/Gonzo-Gonzo-Gonzo/gravity-local-" + source.stem)

    def test_case_only_exposes_prompt_repo_model_and_fixture(self):
        with TemporaryDirectory() as directory:
            workspace = Path(directory) / "run"
            codebase = {
                "repoUrl": "https://github.com/Gonzo-Gonzo-Gonzo/fixture",
                "repoRef": "a" * 40,
                "eventRequirements": [{"event": "Purchase"}],
            }
            fixture = {"version": 1, "pages": []}
            gauge.prepare_workspace(
                workspace, "Set up tracking", codebase, "CODEX_CLI", "model", fixture,
            )
            case, = json.loads((workspace / "case.json").read_text())["cases"]
            self.assertEqual(case["prompt"], "Set up tracking")
            self.assertEqual(case["config"], {
                "repoUrl": codebase["repoUrl"],
                "repoRef": codebase["repoRef"],
                "agents": [{"agent": "CODEX_CLI", "models": ["model"]}],
                "inputs": ["gravity"],
                "sampleCount": 1,
            })
            self.assertNotIn("criteria", case)
            self.assertEqual(json.loads((workspace / "gravity-fixture.json").read_text()), fixture)

    def test_read_evidence_preserves_untrusted_trace_and_base_diff(self):
        with TemporaryDirectory() as directory:
            workspace = Path(directory)
            session = workspace / ".gauge" / "runs" / "test" / "attempts" / "2" / "session"
            session.mkdir(parents=True)
            event = {"seq": 20, "turn": 1, "payload": {"type": "agent_message", "text": "Done"}}
            (session / "events.ndjson").write_text(json.dumps(event) + "\n", encoding="utf-8")
            (session / "diff.patch").write_text("diff --git a/code b/code\n", encoding="utf-8")
            observations = [
                {"action": "conversion", "host": "api.trygravity.com", "path": "/gateway/events",
                 "method": "POST", "events": [{"event_name": "Purchase", "event_id": "order-1",
                                              "attribution_fields": ["grclid"]}]},
                {"action": "blocked", "host": "app.trygravity.com", "status": 403},
            ]
            (session / "gateway.log").write_text(
                "diagnostic text\n"
                + json.dumps({"action": "diagnostic"}) + "\n"
                + "\n".join(json.dumps({**row, "authorization": "excluded"}) for row in observations),
                encoding="utf-8",
            )
            evidence = gauge.read_evidence(workspace, {
                "id": "test", "outcome": "failed", "detail": "Session timed out", "model": "model",
            })
            self.assertEqual(evidence["transcript"], [event])
            self.assertEqual(evidence["diff"], "diff --git a/code b/code\n")
            self.assertEqual(evidence["gauge_run_id"], "test")
            self.assertEqual(evidence["outcome"], "failed")
            self.assertEqual(evidence["exit_reason"], "Session timed out")
            self.assertEqual(evidence["gateway_observations"], observations)

    @patch("gravity_eval.gauge.os.getuid", create=True)
    @patch("gravity_eval.gauge.gateway_image_id", side_effect=RuntimeError("Gateway unavailable"))
    @patch("gravity_eval.gauge.subprocess.run")
    def test_no_session_starts_without_verified_gateway(self, launch, verify, getuid):
        with self.assertRaisesRegex(RuntimeError, "Gateway unavailable"):
            gauge.simulate(1, "Test", {}, "CODEX_CLI", "model", {})
        verify.assert_called_once_with()
        launch.assert_not_called()
