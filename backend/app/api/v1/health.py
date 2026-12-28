"""Whether the service is up. Open to anyone who can connect, so it says no more."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.db import get_db

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict[str, str]:
    """The process answers."""
    return {"status": "ok", "service": "rhyftwalker-backend"}


@router.get("/health/ready")
def ready(db: Session = Depends(get_db, scope="function")) -> dict[str, str]:
    """The database answers too. Used by the container health check."""
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError as error:
        raise HTTPException(status_code=503, detail="The database is not available.") from error
    return {"status": "ready"}
