"""Hands out new events as they are committed: in order, none missed, none twice.

An event gets its number before its transaction ends, so a later number can be
visible while an earlier one is not. Going on from the highest number seen would
then skip the earlier one for good. So the feed stops at a gap, until every
transaction that could still fill it has ended. A gap that is left then belongs
to a transaction that was undone, and stays empty.

This rests on two things. Every event is written after its transaction locked or
wrote a row, which gives it a transaction id (see app.events.bus.record_event).
And PostgreSQL says which ids are still in progress.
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


def _running_since(session: Session) -> int:
    """Every transaction with a lower id has ended."""
    return int(session.scalar(text("SELECT pg_snapshot_xmin(pg_current_snapshot())::text")) or 0)


def _next_transaction(session: Session) -> int:
    """No transaction with this id or a higher one existed yet."""
    return int(session.scalar(text("SELECT pg_snapshot_xmax(pg_current_snapshot())::text")) or 0)


class Feed:
    """One reader's place in the log. Holds no connection between looks."""

    def __init__(
        self, sessions: Callable[[], Session], operation_id: uuid.UUID, grant_id: uuid.UUID, after: Optional[int] = None
    ) -> None:
        self._sessions, self._operation_id, self._grant_id = sessions, operation_id, grant_id
        self.cursor: Optional[int] = None
        self._after = after
        #: The end of the log when the reader came, and what was running then.
        self._start: Optional[tuple[int, int]] = None
        #: Missing numbers, each with the transactions that could still fill it.
        self._gaps: dict[int, int] = {}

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
            self._start = self._newest(session), _next_transaction(session)
        end, running = self._start
        if _running_since(session) < running:
            return Batch()
        self.cursor = end
        return Batch(cursor=end, reset=after is not None)

    def _go_on(self, session: Session, cursor: int) -> Batch:
        # In this order: what has ended by now is visible to the statement after it.
        ended_before = _running_since(session)
        rows = session.execute(
            select(Event.id, Event.operation_id).where(Event.id > cursor).order_by(Event.id).limit(_PAGE)
        ).all()
        if not rows:
            return Batch(cursor=cursor)
        there = {id_: operation_id for id_, operation_id in rows}
        settled, wanted, now = cursor, [], None
        for id_ in range(cursor + 1, rows[-1][0] + 1):
            if id_ in there:
                if there[id_] == self._operation_id:
                    wanted.append(id_)
            else:
                if id_ not in self._gaps:
                    now = now if now is not None else _next_transaction(session)
                    self._gaps[id_] = now
                if ended_before < self._gaps[id_]:
                    break
            settled = id_
        self._gaps = {id_: since for id_, since in self._gaps.items() if id_ > settled}
        events = session.scalars(select(Event).where(Event.id.in_(wanted)).order_by(Event.id)) if wanted else ()
        self.cursor = settled
        return Batch([EventRead.model_validate(event) for event in events], cursor=settled)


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
