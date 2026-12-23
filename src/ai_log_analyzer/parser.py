"""Structured log parser for service, driver, and performance telemetry logs."""

from dataclasses import dataclass, field
import re
from typing import Dict, List, Optional


LOG_LINE_PATTERN = re.compile(
    r"^(?P<timestamp>\d{4}-\d{2}-\d{2}[T\s]\d{2}:\d{2}:\d{2}(?:\.\d+)?Z?)\s+"
    r"\[(?P<level>DEBUG|INFO|WARN|WARNING|ERROR|CRITICAL|FATAL)\]\s+"
    r"(?:\[(?P<service>[^\]]+)\]\s+)?"
    r"(?P<message>.*)$"
)

METRIC_PATTERN = re.compile(
    r"(?P<key>latency_ms|frame_time_ms|fps|memory_mb|gpu_util|cpu_util)\s*[=:]\s*(?P<value>\d+(?:\.\d+)?)",
    re.IGNORECASE,
)

ERROR_CODE_PATTERN = re.compile(
    r"\b(?:(?:ERR|DXGI|CUDA|HTTP|SQL)[_-]?\d{3,5}|(?:DXGI|CUDA)_ERROR_[A-Z0-9_]+)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class LogEntry:
    """Represents a single parsed log record."""

    line_number: int
    timestamp: Optional[str]
    level: str
    service: str
    message: str
    error_codes: List[str] = field(default_factory=list)
    metrics: Dict[str, float] = field(default_factory=dict)

    @property
    def is_error(self) -> bool:
        return self.level in {"ERROR", "CRITICAL", "FATAL"}

    @property
    def is_warning(self) -> bool:
        return self.level in {"WARN", "WARNING"}


def normalize_level(level: str) -> str:
    upper = level.upper()
    return "WARN" if upper == "WARNING" else upper


def parse_logs(raw_text: str) -> List[LogEntry]:
    """Parse raw multiline log text into structured LogEntry objects."""
    entries: List[LogEntry] = []
    for idx, line in enumerate(raw_text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue

        match = LOG_LINE_PATTERN.match(stripped)
        if match:
            timestamp = match.group("timestamp")
            level = normalize_level(match.group("level"))
            service = (match.group("service") or "unknown-service").strip()
            message = match.group("message").strip()
        else:
            timestamp = None
            level = "ERROR" if any(k in stripped.lower() for k in ("exception", "traceback", "fatal", "panic")) else "INFO"
            service = "unstructured"
            message = stripped

        error_codes = sorted(set(ERROR_CODE_PATTERN.findall(message)))
        metrics = {
            m.group("key").lower(): float(m.group("value"))
            for m in METRIC_PATTERN.finditer(message)
        }

        entries.append(
            LogEntry(
                line_number=idx,
                timestamp=timestamp,
                level=level,
                service=service,
                message=message,
                error_codes=error_codes,
                metrics=metrics,
            )
        )

    return entries
