"""AI Triage & Root-Cause Analysis Agent."""

from dataclasses import dataclass, asdict
import json
import os
from typing import Dict, List, Optional
import urllib.request

from .detector import (
    IssueCluster,
    KnownIssueMatch,
    KnownIssueStore,
    RegressionFinding,
    cluster_errors,
    detect_regressions,
)
from .parser import LogEntry, parse_logs


@dataclass
class TriageResult:
    """Complete structured output from the triage agent."""

    total_lines: int
    error_count: int
    warning_count: int
    services_affected: List[str]
    issue_clusters: List[Dict]
    known_issue_matches: List[Dict]
    regressions: List[Dict]
    summary: str

    def to_dict(self) -> Dict:
        return asdict(self)


class LogTriageAgent:
    """Orchestrates parsing, clustering, regression detection, and historical retrieval."""

    def __init__(self, issue_store: Optional[KnownIssueStore] = None) -> None:
        self.issue_store = issue_store or KnownIssueStore()

    def analyze(
        self,
        raw_logs: str,
        baseline_metrics: Optional[Dict[str, List[float]]] = None,
        candidate_metrics: Optional[Dict[str, List[float]]] = None,
    ) -> TriageResult:
        entries: List[LogEntry] = parse_logs(raw_logs)
        clusters: List[IssueCluster] = cluster_errors(entries)

        error_count = sum(1 for e in entries if e.is_error)
        warning_count = sum(1 for e in entries if e.is_warning)
        services_affected = sorted({e.service for e in entries if e.is_error or e.is_warning})

        # Retrieve historical context from top error clusters
        query_text = " ".join(c.sample_message for c in clusters[:3])
        matches: List[KnownIssueMatch] = self.issue_store.search(query_text) if query_text else []

        # Extract metrics automatically from logs if candidate_metrics not explicitly provided
        extracted_metrics: Dict[str, List[float]] = {}
        for entry in entries:
            for k, v in entry.metrics.items():
                extracted_metrics.setdefault(k, []).append(v)

        effective_candidate = candidate_metrics if candidate_metrics is not None else extracted_metrics
        regressions: List[RegressionFinding] = (
            detect_regressions(baseline_metrics, effective_candidate)
            if baseline_metrics and effective_candidate
            else []
        )

        summary = self._build_summary(
            total_lines=len(entries),
            error_count=error_count,
            warning_count=warning_count,
            clusters=clusters,
            matches=matches,
            regressions=regressions,
        )

        return TriageResult(
            total_lines=len(entries),
            error_count=error_count,
            warning_count=warning_count,
            services_affected=services_affected,
            issue_clusters=[c.to_dict() for c in clusters],
            known_issue_matches=[m.to_dict() for m in matches],
            regressions=[r.to_dict() for r in regressions],
            summary=summary,
        )

    def _build_summary(
        self,
        total_lines: int,
        error_count: int,
        warning_count: int,
        clusters: List[IssueCluster],
        matches: List[KnownIssueMatch],
        regressions: List[RegressionFinding],
    ) -> str:
        """Generate an actionable executive summary, optionally enhanced by an LLM if configured."""
        api_key = os.getenv("OPENAI_API_KEY")
        if api_key and clusters:
            llm_summary = self._try_llm_summary(api_key, clusters, matches, regressions)
            if llm_summary:
                return llm_summary

        parts = [f"Analyzed {total_lines} log entries: {error_count} errors, {warning_count} warnings."]
        if clusters:
            top = clusters[0]
            parts.append(
                f"Primary failure cluster ({top.severity}, {top.count}x) in [{', '.join(top.services)}]: {top.sample_message}"
            )
        if matches:
            best = matches[0]
            parts.append(
                f"Closest historical incident: {best.issue_id} ({best.title}) — Recommended action: {best.remediation}"
            )
        reg_alerts = [r for r in regressions if r.status == "REGRESSION"]
        if reg_alerts:
            reg_str = ", ".join(f"{r.metric} ({r.delta_percent:+.1f}%)" for r in reg_alerts)
            parts.append(f"Performance regressions detected: {reg_str}.")
        return " ".join(parts)

    @staticmethod
    def _try_llm_summary(
        api_key: str,
        clusters: List[IssueCluster],
        matches: List[KnownIssueMatch],
        regressions: List[RegressionFinding],
    ) -> Optional[str]:
        """Optional OpenAI-compatible summarization hook with safe fallback."""
        base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
        prompt = (
            "Summarize these service log findings in 3 concise actionable sentences:\n"
            f"Top Errors: {[c.to_dict() for c in clusters[:3]]}\n"
            f"Known Issues: {[m.to_dict() for m in matches[:2]]}\n"
            f"Regressions: {[r.to_dict() for r in regressions]}"
        )
        payload = json.dumps(
            {
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": 180,
                "temperature": 0.2,
            }
        ).encode("utf-8")

        req = urllib.request.Request(
            f"{base_url}/chat/completions",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                body = json.loads(resp.read().decode("utf-8"))
                return body["choices"][0]["message"]["content"].strip()
        except Exception:
            return None

    @staticmethod
    def to_markdown_report(result: TriageResult) -> str:
        """Render a clean Markdown report suitable for dashboards or PR/issue comments."""
        lines = [
            "# Service Log & Performance Triage Report",
            "",
            f"**Summary:** {result.summary}",
            "",
            f"- **Total Log Lines:** {result.total_lines}",
            f"- **Errors:** {result.error_count} | **Warnings:** {result.warning_count}",
            f"- **Affected Services:** {', '.join(result.services_affected) or 'None'}",
            "",
            "## Top Error Clusters",
        ]
        if not result.issue_clusters:
            lines.append("- No critical or error clusters detected.")
        else:
            for c in result.issue_clusters[:5]:
                lines.append(f"- **[{c['severity']}] ({c['count']}x)** `{', '.join(c['services'])}`: {c['sample_message']}")

        lines.extend(["", "## Historical Root-Cause Matches"])
        if not result.known_issue_matches:
            lines.append("- No matching historical incidents found.")
        else:
            for m in result.known_issue_matches:
                lines.append(
                    f"- **{m['issue_id']} — {m['title']}** (score: {m['similarity_score']})\n"
                    f"  - *Root Cause:* {m['root_cause']}\n"
                    f"  - *Remediation:* {m['remediation']}"
                )

        if result.regressions:
            lines.extend(["", "## Performance Regression Check"])
            for r in result.regressions:
                lines.append(
                    f"- **{r['metric']}**: baseline `{r['baseline_avg']}` -> candidate `{r['candidate_avg']}` "
                    f"(`{r['delta_percent']:+.2f}%`) — **{r['status']}**"
                )

        return "\n".join(lines)
