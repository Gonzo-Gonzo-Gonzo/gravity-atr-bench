"""Index Gravity setup calls and their captured plans for the timeline and overview."""

import json
import re

SETUP = re.compile(r"(?:@gravity-ai/tracking(?:@\S+)?|/tmp/gravity-tracking-[\w.+-]+\.tgz)\s+setup\b[^;&|]*--discover-events\b")
PRINTED = re.compile(r"^(?:PLAN(?:_PATH)?=)?(/[^\s]+\.json)\s*$", re.M)
REDIRECT = re.compile(r""">\s*["']?(/[^\s"';&|]+\.json)""")
POINTER = re.compile(r""">\s*["']?(/[^\s"';&|]+)\s*[;\n]""")
PATH = re.compile(r"""/[^\s"'();&|]+""")


def plan_events(output):
    """None means no usable plan. An empty set is a measured zero."""
    if not isinstance(output, str) or "{" not in output:
        return None
    try:
        plan = json.loads(output[output.index("{"):output.rfind("}") + 1])
    except (ValueError, RecursionError):
        return None
    scan = plan.get("scan")
    if plan.get("event_selection") != "discover" or not isinstance(scan, dict):
        return None
    events = scan.get("events")
    if not isinstance(events, list):
        return None
    pixel = scan.get("pixel") or {}
    found = {item["event"] for item in events if isinstance(item, dict)
            and item.get("event") != "Browser pixel" and item.get("status") == "located" and isinstance(item.get("event"), str)}
    if isinstance(pixel, dict) and (pixel.get("layout") or pixel.get("existing")):
        found.add("Browser pixel")
    return found


def discovery_summary(requirements, evidence):
    events = sorted(evidence.get("transcript") or [], key=lambda e: e.get("seq", 0))
    results = {p["tool_id"]: p for e in events if (p := e.get("payload")) and
               p.get("type") == "tool_result" and p.get("tool_id")}
    attempts = []
    paths = {}
    located = set()
    for event in events:
        call = event.get("payload") or {}
        if call.get("type") != "tool_call" or not isinstance(call.get("input"), dict):
            continue
        command = call["input"].get("command")
        if not isinstance(command, str):
            continue
        result = results.get(call.get("tool_id"), {})
        output = result.get("output") or ""
        setup = SETUP.search(command)
        if setup:
            attempt = {"seq": event["seq"], "captured": False}
            attempts.append(attempt)
            for match in (PRINTED.search(output if isinstance(output, str) else ""),
                          REDIRECT.search(command[setup.end():]), POINTER.search(command[:setup.start()])):
                if match:
                    paths[match[1]] = len(attempts) - 1
        elif re.search(r"\bcat\s", command) and not result.get("is_error"):
            matches = {paths[path] for path in PATH.findall(command) if path in paths}
            if len(matches) != 1:
                continue
            attempt = attempts[matches.pop()]
            if attempt["captured"]:
                continue
        else:
            continue
        candidates = plan_events(output)
        if candidates is not None:
            attempt["captured"] = True
            if not setup:
                attempt["readSeq"] = event["seq"]
            located.update(candidates)

    expected = {item["event"] for item in requirements["eventRequirements"]
                if item["event"] != "Browser pixel" and (requirements.get("requirementsVersion", 1) >= 2
                or any(s["expectedCount"] > 0 for s in item.get("scenarios", [])))}
    return {"pixel_found": "Browser pixel" in located if any(a["captured"] for a in attempts) else None,
            "attempts": attempts, "expected": sorted(expected),
            "suggested": sorted(expected & located) if any(a["captured"] for a in attempts) else None}
