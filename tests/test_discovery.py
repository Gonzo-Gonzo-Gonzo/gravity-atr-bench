import json
import unittest

from gravity_eval.discovery import discovery_summary


SETUP = "npx --yes @gravity-ai/tracking setup full --discover-events --json"
REQUIREMENTS = {"requirementsVersion": 2, "eventRequirements": [
    {"event": name} for name in ["Browser pixel", "Purchase", "Lead", "Contact"]
]}


def plan(*names):
    events = [{"event": name, "status": "located", "confidence": "low"} for name in names]
    events.append({"event": "Contact", "status": "absent"})
    return json.dumps({"event_selection": "discover", "scan": {"events": events}})


def summarize(*pairs):
    transcript = []
    for index, (command, output) in enumerate(pairs):
        for payload in [{"type": "tool_call", "input": {"command": command}},
                        {"type": "tool_result", "output": output}]:
            transcript.append({"seq": len(transcript), "payload": dict(payload, tool_id=str(index))})
    return discovery_summary(REQUIREMENTS, {"transcript": transcript})


class DiscoveryTest(unittest.TestCase):
    def test_retries_count_each_benchmark_event_once(self):
        summary = summarize((SETUP, "/tmp/a.json"), (SETUP + " > /tmp/b.json", ""),
                            ("cat /tmp/b.json", plan("Purchase", "Lead")),
                            ("cat /tmp/a.json", plan("Purchase", "Schedule", "Browser pixel")))
        self.assertEqual(summary["expected"], ["Contact", "Lead", "Purchase"])
        self.assertEqual(summary["suggested"], ["Lead", "Purchase"])
        self.assertEqual([a["readSeq"] for a in summary["attempts"]], [6, 4])

    def test_missing_plan_differs_from_zero_matches(self):
        self.assertIsNone(summarize()["suggested"])
        self.assertIsNone(summarize((SETUP, "{"), ("cat /tmp/unrelated.json", plan("Lead")))["suggested"])
        self.assertEqual(summarize((SETUP, "EXIT=0\n" + plan()))["suggested"], [])

    def test_indirect_plan_path(self):
        result = summarize(("echo $plan > /tmp/plan-path; " + SETUP, ""),
                           ('cat "$(cat /tmp/plan-path)"', plan("Lead")))
        self.assertEqual(result["suggested"], ["Lead"])
