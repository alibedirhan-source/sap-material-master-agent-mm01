"""Milestone logging (PRD M1-M5), written only from real outcomes.

The previous implementation logged every milestone as ``achieved`` no matter
what happened. Here each call site reports the actual result, and
:meth:`MilestoneTracker.finish` logs ``missed`` for every milestone that was
never reached, with the reason.

Each event is emitted twice: as a readable log line in the PRD format and as
structured data in ``record.milestone`` (for JSON log handlers), plus an
OpenTelemetry span event when tracing is configured.
"""

from __future__ import annotations

import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from opentelemetry import trace

logger = logging.getLogger("mm01_agent.milestones")
tracer = trace.get_tracer("mm01_agent")

# (achieved text, missed text), wording from the PRD.
MILESTONES = {
    "M1": ("material basic info collected", "basic info collection incomplete"),
    "M2": ("duplicate check completed", "duplicate check failed or skipped"),
    "M3": ("all required fields collected", "field collection incomplete"),
    "M4": ("material created in SAP", "material creation failed"),
    "M5": ("session completed", "summary not delivered"),
}


@dataclass
class MilestoneEvent:
    milestone: str
    status: str  # "achieved" | "missed"
    detail: dict[str, Any]
    session_id: str
    at: float


@dataclass
class MilestoneTracker:
    session_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    started_at: float = field(default_factory=time.monotonic)
    events: list[MilestoneEvent] = field(default_factory=list)

    def achieved(self, milestone: str, **detail: Any) -> None:
        self._emit(milestone, "achieved", detail)

    def missed(self, milestone: str, **detail: Any) -> None:
        self._emit(milestone, "missed", detail)

    def status(self, milestone: str) -> str | None:
        """Latest status of a milestone, or None if never logged."""
        for event in reversed(self.events):
            if event.milestone == milestone:
                return event.status
        return None

    def elapsed_seconds(self) -> int:
        return int(time.monotonic() - self.started_at)

    def finish(self, reason: str = "session_ended") -> None:
        """Log ``missed`` for milestones that were never achieved."""
        for milestone in MILESTONES:
            if self.status(milestone) != "achieved":
                self.missed(milestone, reason=reason)

    def _emit(self, milestone: str, status: str, detail: dict[str, Any]) -> None:
        event = MilestoneEvent(milestone, status, detail, self.session_id, time.time())
        self.events.append(event)
        parts = ", ".join(f"{k}={v}" for k, v in detail.items())
        level = logging.INFO if status == "achieved" else logging.WARNING
        text = MILESTONES[milestone][0 if status == "achieved" else 1]
        logger.log(level, "%s.%s: %s — %s", milestone, status, text, parts,
                   extra={"milestone": {"session_id": self.session_id, "id": milestone,
                                        "status": status, **detail}})
        span = trace.get_current_span()
        span.add_event(f"{milestone}.{status}",
                       {"session_id": self.session_id,
                        **{k: str(v) for k, v in detail.items()}})
