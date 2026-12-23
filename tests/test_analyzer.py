import json
import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from ai_log_analyzer.agent import LogTriageAgent
from ai_log_analyzer.detector import KnownIssueStore, cluster_errors, detect_regressions
from ai_log_analyzer.mcp_server import MCPLogServer
from ai_log_analyzer.parser import parse_logs


SAMPLE_LOGS = """
2026-12-24T01:10:01Z [INFO] [render-worker] Build 4812 initialized fps=120.5 frame_time_ms=8.3
2026-12-24T01:10:03Z [WARN] [render-worker] Shader cache miss detected frame_time_ms=14.8
2026-12-24T01:10:05Z [ERROR] [gpu-driver] DXGI_ERROR_DEVICE_HUNG timeout during shader compilation frame_time_ms=42.5
2026-12-24T01:10:06Z [ERROR] [gpu-driver] DXGI_ERROR_DEVICE_HUNG timeout during shader compilation frame_time_ms=45.0
2026-12-24T01:10:08Z [CRITICAL] [auth-gateway] HTTP_503 upstream jwt verification timeout latency_ms=1250
""".strip()


class TestParserAndDetector(unittest.TestCase):
    def test_parse_logs_extracts_levels_codes_and_metrics(self) -> None:
        entries = parse_logs(SAMPLE_LOGS)
        self.assertEqual(len(entries), 5)
        self.assertEqual(entries[2].level, "ERROR")
        self.assertEqual(entries[2].service, "gpu-driver")
        self.assertIn("DXGI_ERROR_DEVICE_HUNG", entries[2].error_codes)
        self.assertAlmostEqual(entries[2].metrics["frame_time_ms"], 42.5)
        self.assertAlmostEqual(entries[4].metrics["latency_ms"], 1250.0)

    def test_cluster_errors_groups_identical_signatures(self) -> None:
        entries = parse_logs(SAMPLE_LOGS)
        clusters = cluster_errors(entries)
        self.assertEqual(len(clusters), 2)
        self.assertEqual(clusters[0].severity, "CRITICAL")
        self.assertEqual(clusters[1].count, 2)
        self.assertEqual(clusters[1].services, ["gpu-driver"])

    def test_detect_regressions_flags_latency_and_fps_drops(self) -> None:
        baseline = {"fps": [120.0, 122.0], "frame_time_ms": [8.2, 8.4]}
        candidate = {"fps": [95.0, 97.0], "frame_time_ms": [12.0, 13.0]}
        findings = detect_regressions(baseline, candidate, threshold_percent=10.0)
        by_metric = {f.metric: f for f in findings}
        self.assertEqual(by_metric["fps"].status, "REGRESSION")
        self.assertEqual(by_metric["frame_time_ms"].status, "REGRESSION")

    def test_known_issue_store_retrieves_tdr_incident(self) -> None:
        store = KnownIssueStore()
        try:
            matches = store.search("DXGI_ERROR_DEVICE_HUNG driver timeout shader compilation")
            self.assertGreaterEqual(len(matches), 1)
            self.assertEqual(matches[0].issue_id, "INC-1042")
        finally:
            store.close()


class TestAgentAndMCPServer(unittest.TestCase):
    def test_triage_agent_end_to_end(self) -> None:
        agent = LogTriageAgent()
        result = agent.analyze(
            SAMPLE_LOGS,
            baseline_metrics={"frame_time_ms": [8.3, 8.5]},
        )
        self.assertEqual(result.total_lines, 5)
        self.assertEqual(result.error_count, 3)
        self.assertEqual(result.warning_count, 1)
        self.assertGreaterEqual(len(result.known_issue_matches), 1)
        self.assertEqual(result.regressions[0]["status"], "REGRESSION")
        md = agent.to_markdown_report(result)
        self.assertIn("# Service Log & Performance Triage Report", md)

    def test_mcp_server_protocol_lifecycle(self) -> None:
        server = MCPLogServer()

        init_resp = server.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertEqual(init_resp["result"]["serverInfo"]["name"], "ai-log-analyzer-mcp")

        list_resp = server.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        tool_names = [t["name"] for t in list_resp["result"]["tools"]]
        self.assertIn("analyze_service_logs", tool_names)
        self.assertIn("detect_performance_regression", tool_names)

        call_resp = server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "analyze_service_logs", "arguments": {"raw_logs": SAMPLE_LOGS}},
            }
        )
        self.assertFalse(call_resp["result"]["isError"])
        payload = json.loads(call_resp["result"]["content"][0]["text"])
        self.assertEqual(payload["error_count"], 3)


if __name__ == "__main__":
    unittest.main()
