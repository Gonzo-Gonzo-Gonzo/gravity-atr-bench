"""Deny-by-default egress for a local Gauge workload's network namespace."""

import json
from pathlib import Path
from urllib.parse import unquote, urlsplit

from mitmproxy import http

from fixtures import Fixtures, normalize

UPSTREAMS = {
    "docs.trygravity.com",
    "api.openai.com",
    "chatgpt.com",
    "auth.openai.com",
    "api.anthropic.com",
    "console.anthropic.com",
    "github.com",
    "api.github.com",
    "raw.githubusercontent.com",
    "codeload.github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
    "registry.npmjs.org",
    "registry.yarnpkg.com",
    "pypi.org",
    "files.pythonhosted.org",
    "packagist.org",
    "repo.packagist.org",
    "api.wordpress.org",
    "downloads.wordpress.org",
}
POST_PATHS = {
    "/installer/cli/events",
    "/track/gr-events",
    "/track/gr-session",
    "/track/resolve-click",
    "/track/claim-click",
    "/gateway/events",
}
MAX_FIXTURE_REQUEST = 1_000_000


def event(action, flow, **fields):
    url = urlsplit(flow.request.pretty_url)
    print(json.dumps({
        "action": action, "host": url.hostname, "path": url.path,
        "method": flow.request.method, **fields,
    }), flush=True)


def respond(flow, status, body, action, content_type="application/json"):
    headers = {"Content-Type": content_type, "X-Gravity-Eval": action, "Cache-Control": "no-store"}
    origin = flow.request.headers.get("Origin")
    if origin:
        headers.update({
            "Access-Control-Allow-Origin": origin,
            "Access-Control-Allow-Credentials": "true",
            "Access-Control-Allow-Methods": "GET, HEAD, POST, OPTIONS",
            "Access-Control-Allow-Headers": "Content-Type, Authorization, X-API-Key",
            "Vary": "Origin",
        })
    flow.response = http.Response.make(status, body, headers)
    event(action, flow, status=status)


def capi_response(flow):
    try:
        data = json.loads(flow.request.content)
        rows = data["data"]
        if not isinstance(rows, list) or not 1 <= len(rows) <= 1000:
            raise ValueError
        if not all(
            isinstance(row, dict)
            and isinstance(row.get("event_name"), str) and row["event_name"]
            and isinstance(row.get("event_time"), (str, int))
            and isinstance(row.get("action_source"), str)
            and isinstance(row.get("user_data"), dict)
            for row in rows
        ):
            raise ValueError
    except (ValueError, TypeError, KeyError):
        respond(flow, 422, b'{"detail":"Invalid event payload"}', "fixture")
        return
    if not flow.request.headers.get("authorization") and not flow.request.headers.get("x-api-key"):
        respond(flow, 401, b'{"detail":"API key required"}', "fixture")
        return
    test_mode = bool(data.get("test_event_code"))
    result = {
        "events_received": len(rows),
        "events_processed": len(rows),
        "events_errored": 0,
        "results": [{
            "event_id": row.get("event_id"),
            "status": "test_ok" if test_mode else "accepted",
            "attributed": False,
            "error": None,
        } for row in rows],
        "test_mode": test_mode,
    }
    event("conversion", flow, events=[{
        "event_name": row["event_name"],
        "event_id": row.get("event_id"),
        "event_time": row["event_time"],
        "attribution_fields": sorted(key for key in row["user_data"] if key.startswith("gr")),
    } for row in rows])
    respond(flow, 200, json.dumps(result).encode(), "fixture")


class GravityPolicy:
    def __init__(self):
        compiled = json.loads(Path("/gateway/fixture.json").read_bytes())
        if compiled.get("origins") or compiled.get("searches"):
            raise ValueError("Gravity fixtures cannot redirect requests")
        self.fixtures = Fixtures(compiled)

    def running(self):
        self.fixtures.running()

    def server_connect(self, data):
        address = data.server.address
        tls_name = (data.client.sni or "").lower().rstrip(".")
        if not address or address[1] != 443 or tls_name not in UPSTREAMS:
            data.server.error = "External address denied by Gravity evaluation"
            return
        # Transparent mode starts with the original IP. Resolve the checked
        # TLS hostname independently, so a client cannot supply that IP.
        data.server.address = (tls_name, 443)

    def requestheaders(self, flow):
        flow.request.stream = True
        try:
            url = normalize(flow.request.pretty_url)
            parsed = urlsplit(url)
        except (ValueError, UnicodeError):
            respond(flow, 403, b'{"error":"invalid target"}', "blocked")
            return
        if parsed.hostname in {"registry.npmjs.org", "registry.yarnpkg.com"}:
            package_path = unquote(parsed.path).lower().rstrip("/")
            if package_path == "/@gravity-ai/tracking" or package_path.startswith("/@gravity-ai/tracking/"):
                respond(flow, 403, b'{"error":"Use the CLI snapshot supplied with this run"}', "blocked")
                return
        if parsed.scheme == "https" and parsed.hostname in UPSTREAMS and parsed.hostname == flow.client_conn.sni:
            return
        length = flow.request.headers.get("content-length", "0")
        if flow.request.headers.get("transfer-encoding") or not length.isdecimal() or int(length) > MAX_FIXTURE_REQUEST:
            event("body-denied", flow)
            flow.kill()
            return
        flow.request.stream = False
        page = self.fixtures.pages.get(url)
        if not page:
            respond(flow, 403, b'{"error":"unmatched fixture or unlisted host"}', "blocked")
            return
        method = flow.request.method
        if method == "OPTIONS" and parsed.path in POST_PATHS:
            respond(flow, 204, b"", "fixture")
            return
        if method in ("GET", "HEAD") and parsed.path not in POST_PATHS:
            respond(flow, page["status"], page["body"].encode() if method == "GET" else b"", "fixture", page["contentType"])
            return
        if method != "POST" or parsed.path not in POST_PATHS:
            respond(flow, 405, b'{"error":"fixture method denied"}', "blocked")
            return
        flow.metadata["gravity_post"] = page

    def request(self, flow):
        page = flow.metadata.get("gravity_post")
        if not page:
            return
        if urlsplit(page["url"]).path == "/gateway/events":
            capi_response(flow)
        else:
            respond(flow, page["status"], page["body"].encode(), "fixture", page["contentType"])

    def responseheaders(self, flow):
        flow.response.stream = "X-Gravity-Eval" not in flow.response.headers


addons = [GravityPolicy()]
