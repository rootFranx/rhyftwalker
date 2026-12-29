"""Issues and checks the secrets that let a browser or a script in.

RHYFTWALKER has one operator and no accounts. Whoever can run commands in its
container already controls it, so that is what signing in proves: a link is
printed there, works once, and is exchanged for a session.
"""
import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.models.access import AccessGrant, GrantKind

LINK_LIFETIME = timedelta(minutes=10)
SESSION_LIFETIME = timedelta(days=7)
SESSION_IDLE = timedelta(hours=12)
#: Use is noted at most this often, so reading does not mean writing.
_NOTE_USE_EVERY = timedelta(minutes=1)


def _hash(secret: str) -> str:
    # A plain hash is enough: these are 256 random bits, not chosen passwords.
    return hashlib.sha256(secret.encode()).hexdigest()


def issue(session: Session, kind: GrantKind, label: str, lifetime: timedelta) -> tuple[str, AccessGrant]:
    """Returns the secret, which cannot be read again."""
    now = datetime.now(timezone.utc)
    session.execute(delete(AccessGrant).where(AccessGrant.expires_at < now))
    secret = secrets.token_urlsafe(32)
    grant = AccessGrant(
        kind=kind.value, label=label, secret_hash=_hash(secret), created_at=now, expires_at=now + lifetime
    )
    session.add(grant)
    session.flush()
    return secret, grant


def exchange_link(session: Session, code: str) -> Optional[tuple[str, AccessGrant]]:
    """A session for a link that is still valid. Deleting it first is what makes
    it work once, even if two requests arrive together."""
    used = session.execute(
        delete(AccessGrant)
        .where(
            AccessGrant.secret_hash == _hash(code),
            AccessGrant.kind == GrantKind.LINK.value,
            AccessGrant.expires_at > datetime.now(timezone.utc),
        )
        .returning(AccessGrant.id)
    ).first()
    if used is None:
        return None
    return issue(session, GrantKind.SESSION, "browser", SESSION_LIFETIME)


def find_grant(session: Session, secret: str) -> Optional[AccessGrant]:
    """The session or token this secret belongs to, if it is still valid."""
    now = datetime.now(timezone.utc)
    grant = session.scalars(
        select(AccessGrant).where(
            AccessGrant.secret_hash == _hash(secret),
            AccessGrant.kind != GrantKind.LINK.value,
            AccessGrant.expires_at > now,
        )
    ).one_or_none()
    if grant is None:
        return None
    if grant.kind == GrantKind.SESSION.value:
        # The page refreshes itself, so its requests do not show anyone is there.
        # Only note_activity moves this on.
        if now - (grant.last_used_at or grant.created_at) > SESSION_IDLE:
            return None
    elif grant.last_used_at is None or now - grant.last_used_at > _NOTE_USE_EVERY:
        grant.last_used_at = now
    return grant


def still_valid(session: Session, grant_id: uuid.UUID) -> bool:
    """Whether a connection that was let in earlier may stay. Does not count as use."""
    now = datetime.now(timezone.utc)
    grant = session.get(AccessGrant, grant_id)
    if grant is None or grant.expires_at <= now:
        return False
    idle = now - (grant.last_used_at or grant.created_at)
    return grant.kind != GrantKind.SESSION.value or idle <= SESSION_IDLE


def note_activity(session: Session, grant: AccessGrant) -> None:
    """Someone is using the browser. Never moves expires_at."""
    session.execute(
        update(AccessGrant).where(AccessGrant.id == grant.id).values(last_used_at=datetime.now(timezone.utc))
    )


def list_grants(session: Session) -> list[AccessGrant]:
    return list(
        session.scalars(
            select(AccessGrant)
            .where(AccessGrant.expires_at > datetime.now(timezone.utc))
            .order_by(AccessGrant.created_at)
        )
    )


def revoke(session: Session, grant_id: Optional[uuid.UUID] = None) -> int:
    """One grant, or every one of them."""
    stmt = delete(AccessGrant)
    if grant_id is not None:
        stmt = stmt.where(AccessGrant.id == grant_id)
    return len(session.execute(stmt.returning(AccessGrant.id)).all())
