"""Deterministic tunnel-state application.

Implements decision 3 from your Phase 0 approval: a tunnels materialized
state is only overwritten by a report that is at least as new (by its
source-reported occurred_at) as the report currently reflected in it. A
stale or conflicting report is never silently dropped -- it is still
appended to the Event log (app.events.bus.record_event) with its outcome
recorded in the payload, so it stays available for investigation
(Risk 5 / Section 17 of the architecture review).
"""
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.events.bus import record_event
from app.models.event import EventSource
from app.models.tunnel import Tunnel, TunnelState


class TunnelNotFoundError(Exception):
    pass


def apply_tunnel_state_report(
    session: Session,
    *,
    tunnel_id: uuid.UUID,
    reported_state: TunnelState,
    source: EventSource,
    occurred_at: Optional[datetime] = None,
    reporter: str = "manual",
) -> dict[str, Any]:
    """Apply (or reject as stale) one state report for a tunnel.

    Returns {"applied": bool, "reason": str | None, "tunnel_id": str,
    "state": str}.
    """
    occurred_at = occurred_at or datetime.now(timezone.utc)

    # Row-locked read: two near-simultaneous reports for the same tunnel
    # are serialized here rather than racing each other.
    tunnel = session.execute(
        select(Tunnel).where(Tunnel.id == tunnel_id).with_for_update()
    ).scalar_one_or_none()
    if tunnel is None:
        raise TunnelNotFoundError(f"Tunnel {tunnel_id} not found")

    is_stale = tunnel.state_updated_at is not None and occurred_at < tunnel.state_updated_at
    applied = not is_stale

    if applied:
        tunnel.state = reported_state
        tunnel.state_updated_at = occurred_at

    record_event(
        session,
        operation_id=tunnel.operation_id,
        event_type="tunnel_state_reported",
        source=source,
        about=tunnel,
        occurred_at=occurred_at,
        payload={
            "tunnel_id": str(tunnel_id),
            "reported_state": reported_state.value,
            "reporter": reporter,
            "applied": applied,
            "reason": None if applied else "stale_relative_to_current_state",
            "current_state_at_report_time": tunnel.state.value,
        },
    )

    return {
        "applied": applied,
        "reason": None if applied else "stale_relative_to_current_state",
        "tunnel_id": str(tunnel_id),
        "state": tunnel.state.value,
    }
