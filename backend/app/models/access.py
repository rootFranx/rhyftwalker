"""What lets a browser or a script use the API.

Only a hash of each secret is stored, so neither the database nor a copy of it
can be used to sign in. Backups leave the rows out altogether.
"""
import enum
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDPrimaryKeyMixin


LABEL_LENGTH = 100


class GrantKind(str, enum.Enum):
    #: Printed on the command line, exchanged once for a session.
    LINK = "link"
    #: One signed-in browser. Ends at expires_at, or sooner when nobody uses it.
    SESSION = "session"
    #: For a script. Ends at expires_at.
    TOKEN = "token"


class AccessGrant(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "access_grants"

    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    label: Mapped[str] = mapped_column(String(LABEL_LENGTH), nullable=False)
    secret_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    #: For a session, when someone last used the browser; for a token, the last request.
    last_used_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
