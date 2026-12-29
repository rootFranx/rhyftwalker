"""Alerts, and what needs attention first. Raising them is not up to a client."""
import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.alerts.attention import attention, read_alert
from app.alerts.service import acknowledge
from app.api.v1.validation import require_operation
from app.core.db import get_db
from app.models.alert import Alert, AlertStatus
from app.models.operation import Operation
from app.schemas.alert import AcknowledgeRequest, AlertCount, AlertRead, AttentionItem

router = APIRouter(tags=["alerts"])


@router.get("/alerts", response_model=list[AlertRead])
def list_alerts(operation_id: uuid.UUID, db: Session = Depends(get_db, scope="function")) -> list[AlertRead]:
    """Every active one, then the latest 100 that ended."""
    own = select(Alert).where(Alert.operation_id == operation_id)
    active = db.scalars(own.where(Alert.status == AlertStatus.ACTIVE.value).order_by(Alert.raised_at.desc(), Alert.id))
    ended = db.scalars(
        own.where(Alert.status.in_((AlertStatus.RECOVERED.value, AlertStatus.CLOSED.value)))
        .order_by(Alert.ended_at.desc(), Alert.id)
        .limit(100)
    )
    return [read_alert(alert) for alert in (*active, *ended)]


@router.get("/alerts/counts", response_model=list[AlertCount])
def count_alerts(db: Session = Depends(get_db, scope="function")) -> list[AlertCount]:
    """Active alerts of every operation that has any."""
    rows = db.execute(
        select(
            Alert.operation_id,
            func.count(),
            func.count().filter(Alert.acknowledged_at.is_(None)),
        )
        .where(Alert.status == AlertStatus.ACTIVE.value)
        .group_by(Alert.operation_id)
    )
    return [AlertCount(operation_id=id_, active=active, unacknowledged=unseen) for id_, active, unseen in rows]


@router.post("/alerts/acknowledge", response_model=list[AlertRead])
def acknowledge_alerts(
    payload: AcknowledgeRequest, db: Session = Depends(get_db, scope="function")
) -> list[AlertRead]:
    """Returns those it marked. One that was raised again since it was seen is left alone."""
    require_operation(db, payload.operation_id)
    done = acknowledge(db, payload.operation_id, {item.id: item.occurrence for item in payload.alerts})
    return [read_alert(alert) for alert in done]


@router.get("/attention", response_model=list[AttentionItem])
def list_attention(
    operation_id: uuid.UUID, db: Session = Depends(get_db, scope="function")
) -> list[AttentionItem]:
    """What needs the operator, most pressing first, with why and what to do."""
    operation = db.get(Operation, operation_id)
    if operation is None:
        raise HTTPException(status_code=404, detail="Operation not found")
    return attention(db, operation)
