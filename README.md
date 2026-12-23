# 🤖 AI Log Analyzer & MCP Triage Agent

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![MCP](https://img.shields.io/badge/MCP-Model_Context_Protocol-000000?style=for-the-badge)](https://modelcontextprotocol.io/)
[![Docker](https://img.shields.io/badge/Docker-Ready-2496ED?style=for-the-badge&logo=docker&logoColor=white)](https://www.docker.com/)
[![Tests](https://img.shields.io/badge/Unit_Tests-Passing-22C55E?style=for-the-badge)](#running-tests)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg?style=for-the-badge)](https://opensource.org/licenses/MIT)

> **Automated Service Log Analysis, Performance Regression Detection, and Root-Cause Triage Agent** implementing the **Model Context Protocol (MCP)** over JSON-RPC 2.0 stdio and a lightweight REST API. Built with zero external runtime dependencies for instant portability.

---

## 🌟 Architecture

```
  ┌─────────────────────────┐       JSON-RPC 2.0 (stdio)      ┌────────────────────────────┐
  │  AI Client / IDE Agent  │ ◄─────────────────────────────► │   MCPLogServer (MCP 2.0)   │
  └─────────────────────────┘                                 └─────────────┬──────────────┘
                                                                            │
  ┌─────────────────────────┐          HTTP / JSON            ┌─────────────▼──────────────┐
  │   Dashboards / CI/CD    │ ◄─────────────────────────────► │      LogTriageAgent        │
  └─────────────────────────┘                                 └─────────────┬──────────────┘
                                                                            │
                 ┌──────────────────────────┬───────────────────────────────┴──────────────────────┐
                 ▼                          ▼                                                      ▼
     ┌───────────────────────┐  ┌────────────────────────┐                           ┌──────────────────────────┐
     │   Structured Parser   │  │ Regression & Clustering│                           │  KnownIssueStore (SQLite)│
     │ (Timestamps, Metrics) │  │ (FPS, Frame-Time, Lat) │                           │   Cosine Similarity RAG  │
     └───────────────────────┘  └────────────────────────┘                           └──────────────────────────┘
```

---

## 🚀 Key Capabilities

1. **Model Context Protocol (MCP) Server (`src/ai_log_analyzer/mcp_server.py`):**
   - Exposes 4 standardized MCP tools via `tools/list` and `tools/call`:
     - `analyze_service_logs` — Parses logs, clusters recurring errors, and identifies affected services.
     - `detect_performance_regression` — Compares baseline vs. candidate build metrics (`fps`, `frame_time_ms`, `latency_ms`, `memory_mb`) to flag regressions.
     - `search_known_issues` — Retrieves matching historical incidents & remediations from SQLite using cosine similarity.
     - `generate_triage_report` — Produces an actionable Markdown incident report.
2. **Performance Regression Detector (`src/ai_log_analyzer/detector.py`):**
   - Normalizes volatile numbers/UUIDs/hex addresses to cluster identical stack traces and failure signatures.
   - Flags metric degradations exceeding configurable thresholds.
3. **Optional LLM Summarization Hook (`src/ai_log_analyzer/agent.py`):**
   - Supports any OpenAI-compatible endpoint via `OPENAI_API_KEY` with a deterministic offline fallback.
4. **REST API (`src/ai_log_analyzer/api.py`):**
   - `GET /health`, `GET /api/v1/issues?q=...`, `POST /api/v1/analyze`, `POST /api/v1/regressions`.

---

## ⚡ Quick Start

### 1. Run Unit & MCP Protocol Tests
```bash
python -m unittest discover -s tests -v
```

### 2. Start the MCP Server (stdio)
```bash
PYTHONPATH=src python -m ai_log_analyzer.mcp_server
```
Example MCP client configuration (`mcp_config.json`):
```json
{
  "mcpServers": {
    "ai-log-analyzer": {
      "command": "python",
      "args": ["-m", "ai_log_analyzer.mcp_server"],
      "env": { "PYTHONPATH": "src" }
    }
  }
}
```

### 3. Start the HTTP REST API (or via Docker)
```bash
PYTHONPATH=src python -m ai_log_analyzer.api
# Or with Docker:
docker build -t ai-log-analyzer-mcp .
docker run -p 8090:8090 ai-log-analyzer-mcp
```

---

## 👨‍💻 Author
**Aziz Askar** — Software Engineering Student @ Astana IT University (AITU)
- **GitHub:** [@azizaskar](https://github.com/azizaskar)
- **LinkedIn:** [linkedin.com/in/aziz-askar-a1904b43a](https://www.linkedin.com/in/aziz-askar-a1904b43a)
- **Email:** azizaskar731@gmail.com
