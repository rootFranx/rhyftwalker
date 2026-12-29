"""Signing in and out, and the check every other endpoint sits behind.

The session is sent in a header the page adds itself, not in a cookie. A cookie
for localhost goes to every port on localhost, including any port forwarded to
a target, and the browser would attach it to requests other pages make.
"""
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.access import exchange_link, find_grant, note_activity, revoke
from app.core.db import get_db
from app.events.bus import ACTOR
from app.models.access import AccessGrant, GrantKind

router = APIRouter(prefix="/session", tags=["session"])
_bearer = HTTPBearer(auto_error=False)


def _unauthorised(detail: str) -> HTTPException:
    return HTTPException(status_code=401, detail=detail, headers={"WWW-Authenticate": "Bearer"})


def require_access(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer), db: Session = Depends(get_db, scope="function")
) -> AccessGrant:
    if credentials is None:
        raise _unauthorised("Sign in first.")
    grant = find_grant(db, credentials.credentials)
    if grant is None:
        raise _unauthorised("This session has ended. Sign in again.")
    db.info[ACTOR] = "operator" if grant.kind == GrantKind.SESSION.value else f"token: {grant.label}"
    # Kept as it was read: signing out at the same moment deletes the row, and
    # looking at the grant after that must not fail.
    db.flush()
    db.expunge(grant)
    # Released now, so noting its use never holds up another request.
    db.commit()
    return grant


class SignIn(BaseModel):
    code: str = Field(min_length=1, max_length=200)


class SessionRead(BaseModel):
    kind: GrantKind
    label: str
    expires_at: datetime


class SessionCreated(SessionRead):
    token: str


@router.post("", response_model=SessionCreated, status_code=201)
def sign_in(payload: SignIn, db: Session = Depends(get_db, scope="function")) -> SessionCreated:
    """Exchange a one-time code from the command line for a session."""
    issued = exchange_link(db, payload.code.strip())
    if issued is None:
        raise _unauthorised("This link has been used or has expired. Create a new one.")
    token, grant = issued
    return SessionCreated(
        token=token, kind=GrantKind(grant.kind), label=grant.label, expires_at=grant.expires_at
    )


@router.get("", response_model=SessionRead)
def get_session(grant: AccessGrant = Depends(require_access)) -> SessionRead:
    return SessionRead(kind=GrantKind(grant.kind), label=grant.label, expires_at=grant.expires_at)


@router.post("/activity", status_code=204)
def report_activity(
    grant: AccessGrant = Depends(require_access), db: Session = Depends(get_db, scope="function")
) -> None:
    """The interface sends this when someone uses the mouse or keyboard, which
    is all that keeps a session from ending unused."""
    note_activity(db, grant)


@router.delete("", status_code=204)
def sign_out(grant: AccessGrant = Depends(require_access), db: Session = Depends(get_db, scope="function")) -> None:
    revoke(db, grant.id)
