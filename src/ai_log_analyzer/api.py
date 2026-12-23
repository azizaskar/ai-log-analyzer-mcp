"""Lightweight HTTP REST API for service log triage and regression checks."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from typing import Tuple

from .agent import LogTriageAgent
from .detector import KnownIssueStore, detect_regressions


ISSUE_STORE = KnownIssueStore()
TRIAGE_AGENT = LogTriageAgent(issue_store=ISSUE_STORE)


class TriageAPIHandler(BaseHTTPRequestHandler):
    """Handles REST endpoints for health, log triage, regressions, and known issues."""

    def _send_json(self, status_code: int, payload: object) -> None:
        body = json.dumps(payload, indent=2).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> Tuple[dict, bool]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}, False
        raw = self.rfile.read(length).decode("utf-8")
        return json.loads(raw), True

    def do_GET(self) -> None:
        if self.path == "/health":
            self._send_json(200, {"status": "ok", "service": "ai-log-analyzer-mcp"})
            return

        if self.path.startswith("/api/v1/issues"):
            query = ""
            if "?q=" in self.path:
                query = self.path.split("?q=", 1)[1]
            matches = ISSUE_STORE.search(query or "timeout error latency", top_k=5, min_score=0.0)
            self._send_json(200, {"matches": [m.to_dict() for m in matches]})
            return

        self._send_json(404, {"error": "Endpoint not found"})

    def do_POST(self) -> None:
        try:
            data, ok = self._read_json_body()
            if not ok:
                self._send_json(400, {"error": "Empty JSON body"})
                return
        except json.JSONDecodeError:
            self._send_json(400, {"error": "Invalid JSON payload"})
            return

        if self.path == "/api/v1/analyze":
            raw_logs = data.get("raw_logs", "")
            if not raw_logs:
                self._send_json(400, {"error": "'raw_logs' field is required"})
                return
            result = TRIAGE_AGENT.analyze(
                raw_logs=raw_logs,
                baseline_metrics=data.get("baseline_metrics"),
                candidate_metrics=data.get("candidate_metrics"),
            )
            self._send_json(200, result.to_dict())
            return

        if self.path == "/api/v1/regressions":
            baseline = data.get("baseline_metrics")
            candidate = data.get("candidate_metrics")
            if not baseline or not candidate:
                self._send_json(400, {"error": "'baseline_metrics' and 'candidate_metrics' are required"})
                return
            findings = detect_regressions(
                baseline,
                candidate,
                threshold_percent=float(data.get("threshold_percent", 10.0)),
            )
            self._send_json(200, {"regressions": [f.to_dict() for f in findings]})
            return

        self._send_json(404, {"error": "Endpoint not found"})


def run_server(host: str = "0.0.0.0", port: int = 8090) -> None:
    server = ThreadingHTTPServer((host, port), TriageAPIHandler)
    print(f"AI Log Analyzer REST API listening on http://{host}:{port}")
    server.serve_forever()


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8090"))
    run_server(port=port)
