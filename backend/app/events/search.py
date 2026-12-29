"""Finding events anywhere in the log. Nothing here writes to it."""
import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import ColumnElement, Select, Text, and_, cast, func, or_, select

from app.models.event import Event, EventSource
from app.models.host import Host, NetworkInterface
from app.models.integration import Integration
from app.models.network import Network
from app.models.tunnel import Tunnel

#: In stored JSON, the name of a field with its colon. Not what anyone searches for.
#: One field only lists the names of others.
_FIELD_NAME = r'"confirmed_fields"\s*:\s*\[[^]]*\]|"(?:[^"\\]|\\.)*"\s*:'
_UUID = r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}"
#: Something that could only be meant as part of an id.
_LIKE_AN_ID = re.compile(r"^[0-9a-f]{8}[0-9a-f-]*$", re.I)


@dataclass
class EventFilter:
    """All of what is given has to hold. Words can be in any order and place."""

    operation_id: uuid.UUID
    text: str = ""
    types: list[str] = field(default_factory=list)
    source: Optional[EventSource] = None
    record_id: Optional[uuid.UUID] = None
    since: Optional[datetime] = None
    until: Optional[datetime] = None
    #: Only state reports that came too late to be applied.
    not_applied: bool = False

    def select(self, *columns: Any) -> Select[Any]:
        stmt = select(*columns).where(Event.operation_id == self.operation_id)
        if self.types:
            stmt = stmt.where(Event.event_type.in_(self.types))
        if self.source is not None:
            stmt = stmt.where(Event.source == self.source)
        if self.record_id is not None:
            stmt = stmt.where(self._mentions(self.record_id))
        if self.since is not None:
            stmt = stmt.where(Event.occurred_at >= self.since)
        if self.until is not None:
            stmt = stmt.where(Event.occurred_at < self.until)
        if self.not_applied:
            stmt = stmt.where(Event.event_type == "tunnel_state_reported", Event.payload["applied"].as_string() == "false")
        for word in self.text.split():
            stmt = stmt.where(self._about(word))
        return stmt

    @staticmethod
    def _mentions(id_: uuid.UUID) -> ColumnElement[bool]:
        # Events older than entity_id name their record in the payload only.
        return or_(Event.entity_id == id_, cast(Event.payload, Text).contains(str(id_)))

    def _about(self, word: str) -> ColumnElement[bool]:
        """In what the event says, or in the name of what it is about."""
        said: Any = func.regexp_replace(cast(Event.payload, Text), _FIELD_NAME, " ", "g")
        if not _LIKE_AN_ID.match(word):
            # Otherwise "db" would turn up in every other id.
            said = func.regexp_replace(said, _UUID, " ", "gi")
        # JSON is stored the way it was sent, with anything but plain letters escaped.
        spellings = dict.fromkeys(json.dumps(form)[1:-1] for form in (word, word.lower(), word.upper(), word.capitalize()))
        found: list[ColumnElement[bool]] = [said.icontains(form, autoescape=True) for form in spellings]
        found.append(func.replace(Event.event_type, "_", " ").icontains(word, autoescape=True))
        found.append(Event.actor.icontains(word, autoescape=True))
        return or_(*found, Event.entity_id.in_(self._named_now(word)), Event.entity_id.in_(self._named_then(spellings)))

    def _named_now(self, word: str) -> Any:
        """Records of that name or address. Most events only refer to theirs by id."""

        def has(*columns: Any) -> ColumnElement[bool]:
            return or_(*(column.icontains(word, autoescape=True) for column in columns))

        op = self.operation_id
        hosts = (
            select(Host.id)
            .outerjoin(NetworkInterface, NetworkInterface.host_id == Host.id)
            .where(Host.operation_id == op, has(Host.hostname, Host.observed_name, NetworkInterface.ip_address))
        )
        tunnels = select(Tunnel.id).where(
            Tunnel.operation_id == op, or_(Tunnel.source_host_id.in_(hosts), Tunnel.target_host_id.in_(hosts))
        )
        networks = select(Network.id).where(Network.operation_id == op, has(Network.cidr, Network.label))
        tools = select(Integration.id).where(Integration.operation_id == op, has(Integration.name))
        return hosts.union(tunnels, networks, tools)

    def _named_then(self, spellings: Any) -> Any:
        """Records that had it when they were made, changed or removed, and may be gone."""
        earlier = Event.__table__.alias("earlier")
        copies = [cast(earlier.c.payload[name], Text) for name in ("record", "previous", "name", "hostname", "merged_record")]
        return select(earlier.c.entity_id).where(
            and_(
                earlier.c.operation_id == self.operation_id,
                earlier.c.entity_id.is_not(None),
                or_(
                    *(
                        func.regexp_replace(func.regexp_replace(copy, _FIELD_NAME, " ", "g"), _UUID, " ", "gi").icontains(
                            form, autoescape=True
                        )
                        for copy in copies
                        for form in spellings
                    )
                ),
            )
        )
