"""Hands out new events as they are committed: in order, none missed, none twice.

An event gets its number before its transaction ends, so a later number can be
visible while an earlier one is not. Going on from the highest number seen would
then skip the earlier one for good. So the feed stops at a missing number until
every transaction that could still fill it has ended.

Which ones could is read from PostgreSQL's locks, and rests on this:

1. An INSERT locks the table before it takes a number, and holds that lock until
   its transaction ends. So whoever took a number holds the lock, or has ended.
2. Numbers are given out in order, one at a time. Who takes the lock after a
   later number was seen cannot get the earlier one.
3. A commit is visible to others before its locks are released. So once the lock is
   gone, a statement that starts then sees the event, or there will never be one.

Transaction ids do not serve for this. A transaction can have a number before it
has an id, and the xmax of a snapshot only says which ids have ended, so one that
is still running can lie beyond it.
"""
import asyncio
import json
import time
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.access import still_valid
from app.models.event import Event
from app.models.operation import Operation
from app.schemas.event import EventRead

_LOOK_EVERY_SECONDS = 0.4
#: So that both sides notice a connection that died without a word.
_BEAT_EVERY_SECONDS = 10.0
_PAGE = 500
#: Further behind than this, reading everything again is quicker.
_TOO_FAR_BEHIND = 2000
#: Each open page uses one. This only keeps a runaway client from using them all up.
_MOST_AT_ONCE = 32


class Seats:
    """Limits how many streams are open."""

    def __init__(self, most: int = _MOST_AT_ONCE) -> None:
        self._free = most

    async def using_one(self, messages: AsyncIterator[str]) -> AsyncIterator[str]:
        """Everything here runs in the one event loop, so counting needs no lock."""
        if self._free == 0:
            yield _message("end", {"reason": "busy"})
            return
        self._free -= 1
        try:
            async for message in messages:
                yield message
        finally:
            self._free += 1


@dataclass
class Batch:
    events: list[EventRead] = field(default_factory=list)
    #: Everything up to here has been dealt with.
    cursor: Optional[int] = None
    #: Where the client was makes no sense, or is too far back. It has to read afresh.
    reset: bool = False
    #: Set when there will be nothing more: "session", "operation" or "busy".
    ended: Optional[str] = None


#: Names every open transaction that has written to the log, or is about to.
_WRITERS = text(
    """
    SELECT virtualtransaction FROM pg_locks
    WHERE locktype = 'relation' AND mode = 'RowExclusiveLock' AND granted
      AND relation = 'events'::regclass
      AND database = (SELECT oid FROM pg_database WHERE datname = current_database())
    """
)


def _writers(session: Session) -> frozenset[str]:
    return frozenset(session.scalars(_WRITERS))


class Feed:
    """One reader's place in the log. Holds no connection between looks."""

    def __init__(
        self, sessions: Callable[[], Session], operation_id: uuid.UUID, grant_id: uuid.UUID, after: Optional[int] = None
    ) -> None:
        self._sessions, self._operation_id, self._grant_id = sessions, operation_id, grant_id
        self.cursor: Optional[int] = None
        self._after = after
        #: The end of the log when the reader came, and what was running then.
        self._start: Optional[tuple[int, frozenset[str]]] = None
        #: Missing numbers, each with the transactions that could still fill it.
        self._gaps: dict[int, frozenset[str]] = {}

    def look(self) -> Batch:
        with self._sessions() as session:
            if not still_valid(session, self._grant_id):
                return Batch(ended="session")
            if session.get(Operation, self._operation_id) is None:
                return Batch(ended="operation")
            if self.cursor is None:
                return self._begin(session)
            return self._go_on(session, self.cursor)

    def _newest(self, session: Session) -> int:
        return session.scalar(select(Event.id).order_by(Event.id.desc()).limit(1)) or 0

    def _begin(self, session: Session) -> Batch:
        after = self._after
        if after is not None:
            newest = self._newest(session)
            if after <= newest and newest - after <= _TOO_FAR_BEHIND:
                self.cursor = after
                return Batch(cursor=after)
        # Starts at the end of the log, once nothing can be added before it any more.
        if self._start is None:
            # In this order: whoever has a number up to here had the lock by now.
            newest = self._newest(session)
            self._start = newest, _writers(session)
        end, writers = self._start
        if writers and writers & _writers(session):
            return Batch()
        self.cursor = end
        return Batch(cursor=end, reset=after is not None)

    def _go_on(self, session: Session, cursor: int) -> Batch:
        wanted: list[int] = []
        # Twice, because a number can turn out to be missing for good: nobody was writing any more.
        for _ in range(2):
            # In this order: what has ended by now is visible to the statement after it.
            writers = _writers(session) if self._gaps else frozenset()
            rows = session.execute(
                select(Event.id, Event.operation_id).where(Event.id > cursor).order_by(Event.id).limit(_PAGE)
            ).all()
            if not rows:
                break
            there = {id_: operation_id for id_, operation_id in rows}
            missing = [id_ for id_ in range(cursor + 1, rows[-1][0]) if id_ not in there]
            empty = {id_ for id_ in missing if id_ in self._gaps and not self._gaps[id_] & writers}
            if new := [id_ for id_ in missing if id_ not in self._gaps]:
                # Read after the rows: whoever has one of these numbers holds the lock, or has just ended.
                self._gaps |= dict.fromkeys(new, _writers(session))
            blocked = next((id_ for id_ in missing if id_ not in empty), None)
            settled = blocked - 1 if blocked is not None else rows[-1][0]
            wanted += [id_ for id_, operation_id in rows if id_ <= settled and operation_id == self._operation_id]
            self._gaps = {id_: held for id_, held in self._gaps.items() if id_ > settled}
            cursor = settled
            if blocked is None or self._gaps[blocked]:
                break
        events = session.scalars(select(Event).where(Event.id.in_(wanted)).order_by(Event.id)) if wanted else ()
        self.cursor = cursor
        return Batch([EventRead.model_validate(event) for event in events], cursor=cursor)


def _message(kind: str, data: object, id_: Optional[int] = None) -> str:
    number = f"id: {id_}\n" if id_ is not None else ""
    return f"{number}event: {kind}\ndata: {json.dumps(data)}\n\n"


async def stream(feed: Feed) -> AsyncIterator[str]:
    """Says `ready` once it is certain that nothing after that will be missed."""
    ready, told, last_sent = False, feed.cursor, time.monotonic()
    yield ": connected\n\n"
    while True:
        try:
            batch = await run_in_threadpool(feed.look)
        except SQLAlchemyError:
            # The database is away. Ending is what makes the client try again, and say so.
            return
        if batch.ended is not None:
            yield _message("end", {"reason": batch.ended})
            return
        messages = []
        if batch.cursor is not None and not ready:
            ready = True
            messages.append(_message("ready", {"cursor": batch.cursor, "reset": batch.reset}, batch.cursor))
            told = batch.cursor
        for event in batch.events:
            messages.append(_message("change", event.model_dump(mode="json"), event.id))
            told = event.id
        if messages:
            yield "".join(messages)
            last_sent = time.monotonic()
        elif time.monotonic() - last_sent >= _BEAT_EVERY_SECONDS:
            # Other operations move the log on too. Coming back, there is less to go through.
            moved = batch.cursor if batch.cursor is not None and batch.cursor != told else None
            told = moved if moved is not None else told
            yield _message("beat", {}, moved)
            last_sent = time.monotonic()
        if len(batch.events) < _PAGE:
            await asyncio.sleep(_LOOK_EVERY_SECONDS)
