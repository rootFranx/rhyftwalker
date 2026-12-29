"""Taking an operation out: as JSON, as CSV and as a report. Reading only, so archived operations too."""
import json
import re
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.models.operation import Operation
from app.reporting.export import NEEDS, Table, as_csv, as_json
from app.reporting.leave_out import LeaveOut
from app.reporting.report import Report

router = APIRouter(prefix="/operations", tags=["export"])


def _operation(operation_id: uuid.UUID, db: Session = Depends(get_db, scope="function")) -> Operation:
    operation = db.get(Operation, operation_id)
    if operation is None:
        raise HTTPException(status_code=404, detail="Operation not found")
    return operation


def _leave(leave_out: list[LeaveOut] = Query(default=[], max_length=len(LeaveOut), description="What to keep out of it.")) -> frozenset[LeaveOut]:
    return frozenset(leave_out)


def _file(content: str, media_type: str, operation: Operation, ending: str) -> Response:
    """Always a download: a page made from records is never shown as a page of the API."""
    name = re.sub(r"[^a-z0-9]+", "-", operation.name.lower()).strip("-")[:60] or "operation"
    return Response(content, media_type=media_type, headers={"Content-Disposition": f'attachment; filename="{name}-{ending}"'})


@router.get("/{operation_id}/export")
def export_operation(
    operation: Operation = Depends(_operation), leave: frozenset[LeaveOut] = Depends(_leave), db: Session = Depends(get_db, scope="function")
) -> Response:
    """Everything recorded, with the ids that link it."""
    text = json.dumps(as_json(db, operation, leave), ensure_ascii=False, indent=2)
    return _file(text, "application/json", operation, "export.json")


@router.get("/{operation_id}/export/{table}.csv")
def export_table(
    table: Table, operation: Operation = Depends(_operation), leave: frozenset[LeaveOut] = Depends(_leave),
    db: Session = Depends(get_db, scope="function"),
) -> Response:  # fmt: skip
    """One inventory, for a spreadsheet."""
    if NEEDS.get(table) in leave:
        raise HTTPException(status_code=422, detail=f"The table of {table} is what was asked to be left out.")
    return _file(as_csv(db, operation, table, leave), "text/csv; charset=utf-8", operation, f"{table}.csv")


@router.get("/{operation_id}/report")
def report(
    operation: Operation = Depends(_operation), leave: frozenset[LeaveOut] = Depends(_leave), db: Session = Depends(get_db, scope="function")
) -> Response:
    """The engagement report as one HTML page."""
    return _file(Report(db, operation, leave).html(), "text/html; charset=utf-8", operation, "report.html")
