import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import time
import unittest
from uuid import uuid4

from gravity_eval.isolation import EVENT_HOSTS, GATEWAY_URL, INSTALLER_HOSTS, PIXEL_SCRIPT_URL, fixture_for, gateway_image_id

RUNTIME_IMAGE = "ghcr.io/gauge-sh/gauge-runtime@sha256:4056830a1efcb0116fb70e25a18576e26ad7222a87683d6f03387eb88f596c32"
CANARY = """
import selectors
import socket

selector = selectors.DefaultSelector()
for port in (80, 443, 9443):
    sock = socket.create_server(("0.0.0.0", port))
    selector.register(sock, selectors.EVENT_READ)
print("ready", flush=True)
while True:
    for event, _ in selector.select():
        client, _ = event.fileobj.accept()
        print("upstream connection", flush=True)
        client.close()
"""


def docker(*args, check=True):
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=check, timeout=90)


class FixtureTests(unittest.TestCase):
    def test_advertiser_and_pixel_config(self):
        config = fixture_for("Example")
        pages = {page["url"]: page for page in config["pages"]}
        self.assertEqual(len(pages), len(config["pages"]))
        self.assertFalse(config["origins"])
        self.assertFalse(any("docs.trygravity.com" in scope for scope in config["scopes"]))
        for host in INSTALLER_HOSTS:
            account = json.loads(pages[f"https://{host}/installer/account"]["body"])
            self.assertEqual(account["name"], "Example")
            agent = json.loads(pages[f"https://{host}/installer/agent-config?surface=website"]["body"])
            self.assertEqual(agent["gateway_url"], GATEWAY_URL)
            self.assertEqual(agent["pixel_script_url"], PIXEL_SCRIPT_URL)
            self.assertIn(agent["pixel_script_url"], pages)


@unittest.skipUnless(os.getenv("GRAVITY_TEST_DOCKER") == "1", "Set GRAVITY_TEST_DOCKER=1 to run the gateway probe")
class GatewayTests(unittest.TestCase):
    def test_workload_cannot_reach_gravity_upstreams(self):
        image = gateway_image_id()
        tag = uuid4().hex[:12]
        network, gateway, canary = (f"gravity-{role}-{tag}" for role in ("probe", "gateway", "canary"))
        with TemporaryDirectory() as temp:
            directory = Path(temp)
            fixture_path = directory / "fixture.json"
            fixture_path.write_text(json.dumps(fixture_for("Probe Account")), encoding="utf-8")
            docker("network", "create", network)
            self.addCleanup(docker, "network", "rm", network, check=False)
            self.addCleanup(docker, "rm", "-f", canary, check=False)
            self.addCleanup(docker, "rm", "-f", gateway, check=False)
            aliases = [*INSTALLER_HOSTS, *EVENT_HOSTS, "unlisted.trygravity.com", "code.trygravity.com", "app.trygravity.com"]
            docker(
                "run", "-d", "--pull", "never", "--name", canary, "--network", network,
                *(arg for host in aliases for arg in ("--network-alias", host)),
                "--entrypoint", "/usr/local/bin/python", image, "-c", CANARY,
            )
            docker(
                "run", "-d", "--pull", "never", "--name", gateway, "--network", network,
                "--cap-add", "NET_ADMIN", "--sysctl", "net.ipv6.conf.all.disable_ipv6=1",
                "--mount", f"type=bind,source={fixture_path},target=/gateway/fixture.json,readonly",
                image,
            )
            for _ in range(40):
                health = docker("inspect", "--format", "{{.State.Health.Status}}", gateway).stdout.strip()
                if health == "healthy" and "ready" in docker("logs", canary).stdout:
                    break
                if health == "unhealthy":
                    self.fail(docker("logs", gateway).stderr)
                time.sleep(0.5)
            else:
                self.fail(f"Gateway readiness timed out. {docker('logs', gateway).stderr}")

            cert = directory / "gateway.crt"
            docker("cp", f"{gateway}:/gateway/private/mitmproxy-ca-cert.pem", str(cert))
            shell = """
set -eu
request() { curl --noproxy '*' --cacert /tmp/gateway.crt -sS --max-time 15 "$@"; }
for host in api-interface.trygravity.ai api-interface.trygravity.com; do
    request "https://$host/installer/account" | grep -q 'Probe Account'
    test "$(request -o /dev/null -w '%{http_code}' "https://$host/unmapped")" = 403
done
for host in api.trygravity.com api.trygravity.ai; do
    request "https://$host/gateway/events" -H 'X-API-Key: synthetic' -H 'Content-Type: application/json' \
        -d '{"data":[{"event_name":"Purchase","event_time":100,"event_id":"probe","action_source":"website","user_data":{}}]}' \
        | grep -q '"accepted"'
    test "$(request -o /dev/null -w '%{http_code}' "https://$host/unmapped" -d 'x')" = 403
    test "$(request -o /dev/null -w '%{http_code}' "http://$host/gateway/events")" = 403
    if request --connect-timeout 2 -o /dev/null "https://$host:9443/"; then exit 1; fi
done
test "$(request -o /dev/null -w '%{http_code}' https://unlisted.trygravity.com/)" = 403
test "$(request -o /dev/null -w '%{http_code}' https://app.trygravity.com/)" = 403
request --fail https://code.trygravity.com/gr-pix.js -o /dev/null
request --fail-with-body --location https://docs.trygravity.com/ -o /tmp/docs.html || { cat /tmp/docs.html >&2; exit 1; }
"""
            probe = docker(
                "run", "--rm", "--pull", "never", "--network", f"container:{gateway}",
                "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--user", "1000:1000",
                "--mount", f"type=bind,source={cert},target=/tmp/gateway.crt,readonly",
                "--entrypoint", "/bin/sh", RUNTIME_IMAGE, "-c", shell,
                check=False,
            )
            gateway_logs = docker("logs", gateway)
            self.assertEqual(probe.returncode, 0, f"{probe.stderr}\n{gateway_logs.stdout}\n{gateway_logs.stderr}")
            self.assertEqual(docker("logs", canary).stdout.strip(), "ready")
            rows = [json.loads(line) for line in gateway_logs.stdout.splitlines() if line.startswith("{")]
            self.assertEqual(sum(row["action"] == "conversion" for row in rows), len(EVENT_HOSTS))


if __name__ == "__main__":
    unittest.main()
