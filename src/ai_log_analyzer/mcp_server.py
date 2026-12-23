"""Model Context Protocol (MCP) JSON-RPC 2.0 server over stdio."""

import json
import sys
from typing import Any, Dict, Optional

from .agent import LogTriageAgent
from .detector import KnownIssueStore, detect_regressions


class MCPLogServer:
    """Implements MCP JSON-RPC 2.0 lifecycle and tool execution."""

    PROTOCOL_VERSION = "2024-11-05"

    def __init__(self) -> None:
        self.issue_store = KnownIssueStore()
        self.agent = LogTriageAgent(issue_store=self.issue_store)

    def get_tools_schema(self) -> list[Dict[str, Any]]:
        return [
            {
                "name": "analyze_service_logs",
                "description": "Parse raw service or game telemetry logs, cluster errors, and identify root causes.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "raw_logs": {"type": "string", "description": "Raw multiline log content"},
                    },
                    "required": ["raw_logs"],
                },
            },
            {
                "name": "detect_performance_regression",
                "description": "Compare baseline and candidate build performance metrics to detect regressions.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "baseline_metrics": {
                            "type": "object",
                            "description": "Map of metric names to baseline float arrays",
                        },
                        "candidate_metrics": {
                            "type": "object",
                            "description": "Map of metric names to candidate float arrays",
                        },
                        "threshold_percent": {
                            "type": "number",
                            "description": "Regression threshold percentage (default: 10.0)",
                        },
                    },
                    "required": ["baseline_metrics", "candidate_metrics"],
                },
            },
            {
                "name": "search_known_issues",
                "description": "Search historical incident knowledge base for matching root causes and remediations.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Error message or symptom keywords"},
                        "top_k": {"type": "integer", "description": "Max results to return (default: 3)"},
                    },
                    "required": ["query"],
                },
            },
            {
                "name": "generate_triage_report",
                "description": "Generate an actionable Markdown incident triage report from logs and optional metrics.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "raw_logs": {"type": "string", "description": "Raw multiline log content"},
                    },
                    "required": ["raw_logs"],
                },
            },
        ]

    def handle_request(self, request: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        req_id = request.get("id")
        method = request.get("method")
        params = request.get("params") or {}

        # Notifications without id do not require a response
        if req_id is None and method == "notifications/initialized":
            return None

        if method == "initialize":
            return self._ok(
                req_id,
                {
                    "protocolVersion": self.PROTOCOL_VERSION,
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "ai-log-analyzer-mcp", "version": "1.0.0"},
                },
            )

        if method == "tools/list":
            return self._ok(req_id, {"tools": self.get_tools_schema()})

        if method == "tools/call":
            tool_name = params.get("name")
            arguments = params.get("arguments") or {}
            try:
                output_text = self._call_tool(tool_name, arguments)
                return self._ok(
                    req_id,
                    {"content": [{"type": "text", "text": output_text}], "isError": False},
                )
            except Exception as exc:
                return self._ok(
                    req_id,
                    {"content": [{"type": "text", "text": f"Tool error: {exc}"}], "isError": True},
                )

        return self._error(req_id, -32601, f"Method not found: {method}")

    def _call_tool(self, name: str, args: Dict[str, Any]) -> str:
        if name == "analyze_service_logs":
            result = self.agent.analyze(raw_logs=args["raw_logs"])
            return json.dumps(result.to_dict(), indent=2)

        if name == "detect_performance_regression":
            findings = detect_regressions(
                baseline_metrics=args["baseline_metrics"],
                candidate_metrics=args["candidate_metrics"],
                threshold_percent=float(args.get("threshold_percent", 10.0)),
            )
            return json.dumps([f.to_dict() for f in findings], indent=2)

        if name == "search_known_issues":
            matches = self.issue_store.search(
                query=args["query"],
                top_k=int(args.get("top_k", 3)),
            )
            return json.dumps([m.to_dict() for m in matches], indent=2)

        if name == "generate_triage_report":
            result = self.agent.analyze(raw_logs=args["raw_logs"])
            return self.agent.to_markdown_report(result)

        raise ValueError(f"Unknown tool: {name}")

    @staticmethod
    def _ok(req_id: Any, result: Dict[str, Any]) -> Dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    @staticmethod
    def _error(req_id: Any, code: int, message: str) -> Dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}

    def run_stdio(self) -> None:
        """Read newline-delimited JSON-RPC requests from stdin and write responses to stdout."""
        for line in sys.stdin:
            stripped = line.strip()
            if not stripped:
                continue
            try:
                req = json.loads(stripped)
                resp = self.handle_request(req)
            except json.JSONDecodeError as exc:
                resp = self._error(None, -32700, f"Parse error: {exc}")
            if resp is not None:
                sys.stdout.write(json.dumps(resp) + "\n")
                sys.stdout.flush()


if __name__ == "__main__":
    MCPLogServer().run_stdio()
