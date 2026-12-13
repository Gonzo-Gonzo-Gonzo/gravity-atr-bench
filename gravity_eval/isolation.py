"""Fixtures for the pinned Gauge gateway and a simulated Gravity advertiser."""

import json
from pathlib import Path
import subprocess

GATEWAY_IMAGE = "gravity-eval-gateway:1"
PIXEL_ID = "00000000-0000-4000-8000-000000000001"
GATEWAY_URL = "https://api.trygravity.com/gateway/events"
PIXEL_SCRIPT_URL = "https://code.trygravity.com/gr-pix.js"

INSTALLER_HOSTS = ("api-interface.trygravity.ai", "api-interface.trygravity.com")
EVENT_HOSTS = ("api.trygravity.com", "api.trygravity.ai")


def response(url, body=None, status=200):
    return {
        "url": url,
        "status": status,
        "contentType": "application/json",
        "body": "" if body is None else json.dumps(body, ensure_ascii=True),
    }


def fixture_for(advertiser: str, cli_version=None) -> dict:
    """Supply the CLI and pixel endpoints used by setup. Every miss is local."""
    if cli_version not in (None, "0.1.0", "0.1.1", "0.1.2"):
        raise ValueError(f"No website fixture contract for CLI {cli_version}.")
    status = {"eligible": True} if cli_version == "0.1.0" else {"local_agent_supported": True}
    pages = []
    for host in INSTALLER_HOSTS:
        base = f"https://{host}"
        pages.extend([
            response(f"{base}/installer/account", {"id": "fixture-advertiser", "name": advertiser}),
            response(f"{base}/installer/status?integration=pixel", status),
            response(f"{base}/installer/status?integration=capi", status),
            response(f"{base}/installer/agent-config?surface=website", {
                "pixel_id": PIXEL_ID,
                "pixel_script_url": PIXEL_SCRIPT_URL,
                "gateway_url": GATEWAY_URL,
            }),
            response(f"{base}/installer/cli/events", status=204),
        ])
    for host in EVENT_HOSTS:
        pages.extend([
            response(f"https://{host}/gateway/events", {"events_received": 0}),
            response(f"https://{host}/track/gr-events", {}),
            response(f"https://{host}/track/gr-session", {}),
            response(f"https://{host}/track/ga-region", {"outside_eu_uk": False}),
            response(f"https://{host}/track/resolve-click", {"matched": False}),
            response(f"https://{host}/track/claim-click", {}),
            response(f"https://{host}/track/gr-pixel-config/{PIXEL_ID}", {}),
        ])
    pixel_source = Path(__file__).resolve().parents[1] / "example_ads" / "pixel.js"
    pages.append({
        "url": PIXEL_SCRIPT_URL,
        "status": 200,
        "contentType": "application/javascript",
        "body": pixel_source.read_text(encoding="utf-8-sig"),
    })
    return {
        "version": 1,
        "pages": pages,
        "scopes": [f"https://{host}/" for host in (*INSTALLER_HOSTS, *EVENT_HOSTS, "code.trygravity.com")],
        "origins": [],
        "searches": [],
    }


def gateway_image_id() -> str:
    """Only hand Gauge an immutable copy of the gateway built for this project."""
    result = subprocess.run(
        ["docker", "image", "inspect", GATEWAY_IMAGE, "--format", "{{.Id}} {{index .Config.Labels \"sh.gravity-eval.gateway\"}}"],
        check=False,
        capture_output=True,
        text=True,
        timeout=20,
    )
    image_id, _, contract = result.stdout.strip().partition(" ")
    if result.returncode or not image_id.startswith("sha256:") or contract != "2":
        raise RuntimeError(f"Build the Gravity gateway with docker build -t {GATEWAY_IMAGE} -f Dockerfile.gateway .")
    return image_id
