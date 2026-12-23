"""Anomaly detection, performance regression analysis, and historical issue retrieval."""

from collections import Counter, defaultdict
from dataclasses import dataclass, asdict
import math
import re
import sqlite3
from typing import Dict, List, Optional

from .parser import LogEntry


TOKEN_RE = re.compile(r"[a-z0-9_]+")


@dataclass
class IssueCluster:
    """Groups recurring errors by normalized signature."""

    signature: str
    count: int
    severity: str
    services: List[str]
    sample_message: str
    line_numbers: List[int]

    def to_dict(self) -> Dict:
        return asdict(self)


@dataclass
class RegressionFinding:
    """Represents a performance regression between baseline and candidate builds."""

    metric: str
    baseline_avg: float
    candidate_avg: float
    delta_percent: float
    status: str

    def to_dict(self) -> Dict:
        return asdict(self)


@dataclass
class KnownIssueMatch:
    """Historical incident retrieved from the knowledge base."""

    issue_id: str
    title: str
    root_cause: str
    remediation: str
    similarity_score: float

    def to_dict(self) -> Dict:
        return asdict(self)


def normalize_signature(message: str) -> str:
    """Strip volatile numbers, UUIDs, and hex addresses to cluster identical errors."""
    text = re.sub(r"\b[0-9a-f]{8,}\b", "<HEX>", message, flags=re.IGNORECASE)
    text = re.sub(r"\b\d+(?:\.\d+)?\b", "<NUM>", text)
    return text.strip()


def cluster_errors(entries: List[LogEntry]) -> List[IssueCluster]:
    """Cluster error/critical log entries by normalized message signature."""
    grouped: Dict[str, List[LogEntry]] = defaultdict(list)
    for entry in entries:
        if entry.is_error:
            grouped[normalize_signature(entry.message)].append(entry)

    clusters: List[IssueCluster] = []
    for sig, group in grouped.items():
        severities = {e.level for e in group}
        top_severity = "CRITICAL" if ("CRITICAL" in severities or "FATAL" in severities) else "ERROR"
        clusters.append(
            IssueCluster(
                signature=sig,
                count=len(group),
                severity=top_severity,
                services=sorted({e.service for e in group}),
                sample_message=group[0].message,
                line_numbers=[e.line_number for e in group],
            )
        )

    clusters.sort(key=lambda c: (0 if c.severity == "CRITICAL" else 1, -c.count))
    return clusters


def detect_regressions(
    baseline_metrics: Dict[str, List[float]],
    candidate_metrics: Dict[str, List[float]],
    threshold_percent: float = 10.0,
) -> List[RegressionFinding]:
    """Compare candidate build metrics against baseline and flag regressions."""
    findings: List[RegressionFinding] = []
    higher_is_worse = {"latency_ms", "frame_time_ms", "memory_mb", "cpu_util"}
    lower_is_worse = {"fps"}

    for metric, base_vals in baseline_metrics.items():
        cand_vals = candidate_metrics.get(metric)
        if not base_vals or not cand_vals:
            continue

        base_avg = sum(base_vals) / len(base_vals)
        cand_avg = sum(cand_vals) / len(cand_vals)
        if base_avg == 0:
            continue

        delta_pct = ((cand_avg - base_avg) / base_avg) * 100.0
        key = metric.lower()
        is_regression = False

        if key in higher_is_worse and delta_pct >= threshold_percent:
            is_regression = True
        elif key in lower_is_worse and delta_pct <= -threshold_percent:
            is_regression = True
        elif key not in higher_is_worse and key not in lower_is_worse and abs(delta_pct) >= threshold_percent:
            is_regression = True

        findings.append(
            RegressionFinding(
                metric=metric,
                baseline_avg=round(base_avg, 2),
                candidate_avg=round(cand_avg, 2),
                delta_percent=round(delta_pct, 2),
                status="REGRESSION" if is_regression else "OK",
            )
        )

    return findings


class KnownIssueStore:
    """SQLite-backed historical incident knowledge base with cosine similarity retrieval."""

    DEFAULT_ISSUES = [
        (
            "INC-1042",
            "GPU Driver Timeout / TDR Reset Under High Frame Load",
            "dxgi_error_device_hung timeout driver reset shader compilation frame_time_ms spike",
            "Shader pipeline stall or excessive draw-call queue triggered Windows TDR timeout.",
            "Enable async shader pre-caching, cap background frame queue, and profile GPU command buffer.",
        ),
        (
            "INC-1087",
            "PostgreSQL Connection Pool Exhaustion",
            "sql timeout connection pool exhausted hikari psycopg2 db latency_ms",
            "Unclosed database connections or slow unindexed queries saturated the connection pool.",
            "Add index on high-cardinality filter columns, enforce query timeout, and verify connection release.",
        ),
        (
            "INC-1103",
            "Memory Leak in Telemetry Ingestion Worker",
            "out of memory oom memory_mb leak buffer heap allocation failed",
            "Unbounded in-memory batch buffer retained references across failed retries.",
            "Bound retry queue capacity, stream large payloads, and enable periodic heap profiling.",
        ),
        (
            "INC-1159",
            "Upstream Auth / JWT Verification Latency Spike",
            "http 401 503 jwt auth token timeout latency_ms upstream gateway",
            "Auth service JWKS key rotation cache miss caused synchronous external calls per request.",
            "Cache JWKS keys with background refresh and configure circuit breaker fallback.",
        ),
    ]

    def __init__(self, db_path: str = ":memory:") -> None:
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self._init_schema()
        self._seed_defaults()

    def _init_schema(self) -> None:
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS known_issues (
                issue_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                keywords TEXT NOT NULL,
                root_cause TEXT NOT NULL,
                remediation TEXT NOT NULL
            )
            """
        )
        self.conn.commit()

    def _seed_defaults(self) -> None:
        count = self.conn.execute("SELECT COUNT(*) FROM known_issues").fetchone()[0]
        if count == 0:
            self.conn.executemany(
                "INSERT INTO known_issues (issue_id, title, keywords, root_cause, remediation) VALUES (?, ?, ?, ?, ?)",
                self.DEFAULT_ISSUES,
            )
            self.conn.commit()

    @staticmethod
    def _cosine_similarity(text_a: str, text_b: str) -> float:
        tokens_a = Counter(TOKEN_RE.findall(text_a.lower()))
        tokens_b = Counter(TOKEN_RE.findall(text_b.lower()))
        if not tokens_a or not tokens_b:
            return 0.0
        common = set(tokens_a.keys()) & set(tokens_b.keys())
        dot = sum(tokens_a[t] * tokens_b[t] for t in common)
        norm_a = math.sqrt(sum(v * v for v in tokens_a.values()))
        norm_b = math.sqrt(sum(v * v for v in tokens_b.values()))
        return dot / (norm_a * norm_b) if (norm_a and norm_b) else 0.0

    def search(self, query: str, top_k: int = 3, min_score: float = 0.05) -> List[KnownIssueMatch]:
        rows = self.conn.execute(
            "SELECT issue_id, title, keywords, root_cause, remediation FROM known_issues"
        ).fetchall()

        matches: List[KnownIssueMatch] = []
        for issue_id, title, keywords, root_cause, remediation in rows:
            score = self._cosine_similarity(query, f"{title} {keywords} {root_cause}")
            if score >= min_score:
                matches.append(
                    KnownIssueMatch(
                        issue_id=issue_id,
                        title=title,
                        root_cause=root_cause,
                        remediation=remediation,
                        similarity_score=round(score, 3),
                    )
                )

        matches.sort(key=lambda m: m.similarity_score, reverse=True)
        return matches[:top_k]

    def close(self) -> None:
        self.conn.close()
