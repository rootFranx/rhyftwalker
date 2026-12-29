"""Live events: none lost, none twice, in order, and only for those signed in.

These need transactions that really overlap, so they run on a database of their
own, and the streaming itself against a real server.
"""
import json
import threading
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from typing import Any

import httpx
import pytest
import uvicorn
from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import Session, sessionmaker

from app.alerts.watcher import AlertWatcher
from app.api.v1.background import get_session_factory
from app.core.access import issue
from app.core.db import get_db
from app.events import feed as feeds
from app.events.bus import record_event
from app.events.feed import Batch, Feed
from app.main import create_app
from app.models import AccessGrant, GrantKind
from app.models.event import Event, EventSource
from app.models.operation import Operation
from tests.api import API
from tests.test_maintenance import new_database, server  # noqa: F401 -- a fixture

INTERFACE = "http://127.0.0.1:4173"


@pytest.fixture
def sessions(server) -> Iterator[sessionmaker[Session]]:  # noqa: F811
    engine = create_engine(new_database(server))
    yield sessionmaker(engine, autoflush=False)
    engine.dispose()


@pytest.fixture
def operation(sessions) -> uuid.UUID:
    return new_operation(sessions)


@pytest.fixture
def access(sessions) -> tuple[str, uuid.UUID]:
    with sessions() as session:
        token, grant = issue(session, GrantKind.SESSION, "browser", timedelta(hours=1))
        session.commit()
        return token, grant.id


def new_operation(sessions) -> uuid.UUID:
    with sessions() as session:
        operation = Operation(name="Op")
        session.add(operation)
        session.commit()
        return operation.id


def log(session: Session, operation_id: uuid.UUID, number: int) -> int:
    operation = session.get(Operation, operation_id)
    assert operation is not None
    return record_event(
        session, operation_id=operation_id, event_type="noise", payload={"n": number}, source=EventSource.USER, about=operation
    ).id


def add(sessions, operation_id: uuid.UUID, *numbers: int) -> None:
    for number in numbers:
        with sessions() as session:
            log(session, operation_id, number)
            session.commit()


def numbers(feed: Feed) -> list[int]:
    return [event.payload["n"] for event in feed.look().events]


def heard(feed: Feed, count: int = 1) -> list[int]:
    """Looks until there are so many. Whatever else runs on the server can delay them, though never lose them."""
    found: list[int] = []
    until = time.monotonic() + 20
    while len(found) < count and time.monotonic() < until:
        found += numbers(feed)
    return found


def begin(feed: Feed) -> Batch:
    until = time.monotonic() + 20
    while (batch := feed.look()).cursor is None:
        assert time.monotonic() < until
    return batch


@pytest.fixture
def feed(sessions, operation, access) -> Feed:
    found = Feed(sessions, operation, access[1])
    begin(found)
    return found


# -- in what order things become visible ---------------------------------------------------


def test_an_event_that_commits_late_is_not_skipped(sessions, operation, feed) -> None:
    with sessions() as slow:
        log(slow, operation, 1)
        add(sessions, operation, 2, 3)
        # 2 and 3 are there, but 1 could still come.
        assert numbers(feed) == [] and numbers(feed) == []
        slow.commit()
    assert heard(feed, 3) == [1, 2, 3]
    assert numbers(feed) == []


def test_a_transaction_that_is_undone_holds_nothing_up_for_long(sessions, operation, feed) -> None:
    with sessions() as undone:
        log(undone, operation, 1)
        add(sessions, operation, 2)
        assert numbers(feed) == []
        undone.rollback()
    assert heard(feed) == [2]


def test_another_operations_open_transaction_only_holds_up_what_came_after(sessions, operation, feed) -> None:
    other = new_operation(sessions)
    add(sessions, operation, 1)
    with sessions() as slow:
        log(slow, other, 99)
        add(sessions, operation, 2)
        assert heard(feed) == [1]
        slow.commit()
    assert heard(feed) == [2]


def test_a_reader_that_comes_while_something_is_being_written_waits_for_it(sessions, operation, access) -> None:
    """Otherwise it could neither read the change in its first request nor hear of it later."""
    with sessions() as slow:
        log(slow, operation, 1)
        add(sessions, operation, 2)
        late = Feed(sessions, operation, access[1])
        assert late.look().cursor is None
        slow.commit()
    assert begin(late).events == []
    add(sessions, operation, 3)
    assert heard(late) == [3]


def test_coming_back_continues_right_after_the_last_event(sessions, operation, access) -> None:
    add(sessions, operation, 1, 2)
    with sessions() as session:
        first = session.scalar(select(Event.id).order_by(Event.id).limit(1))
    add(sessions, operation, 3, 4)
    back = Feed(sessions, operation, access[1], after=first)
    assert back.look().reset is False
    assert heard(back, 3) == [2, 3, 4]


@pytest.mark.parametrize("missed", [0, 5])
def test_a_place_that_makes_no_sense_starts_afresh(sessions, operation, access, monkeypatch, missed) -> None:
    """After a restore the log can be shorter than what a page has seen. Or it was away for too long."""
    monkeypatch.setattr(feeds, "_TOO_FAR_BEHIND", 3)
    add(sessions, operation, *range(5))
    with sessions() as session:
        newest = session.scalar(select(Event.id).order_by(Event.id.desc()).limit(1))
    back = Feed(sessions, operation, access[1], after=newest - missed if missed else newest + 100)
    batch = begin(back)
    assert batch.reset and batch.cursor == newest
    add(sessions, operation, 9)
    assert heard(back) == [9]


def test_a_long_gap_is_read_in_pages(sessions, operation, feed, monkeypatch) -> None:
    monkeypatch.setattr(feeds, "_PAGE", 4)
    add(sessions, operation, *range(11))
    seen: list[int] = []
    until = time.monotonic() + 20
    while len(seen) < 11 and time.monotonic() < until:
        found = numbers(feed)
        assert len(found) <= 4
        seen += found
    assert seen == list(range(11))


def test_many_writers_at_once_are_all_heard_exactly_once_and_in_order(sessions, operation, access) -> None:
    other = new_operation(sessions)
    readers = [Feed(sessions, operation, access[1]) for _ in range(3)]
    for reader in readers:
        begin(reader)
    failed: list[BaseException] = []

    def write(worker: int) -> None:
        try:
            for number in range(25):
                with sessions() as session:
                    log(session, other if number % 5 == 4 else operation, worker * 100 + number)
                    if number % 7 == 3:
                        log(session, operation, worker * 100 + 50 + number)
                    time.sleep((worker * number % 5) / 1000)
                    session.rollback() if number % 6 == 5 else session.commit()
        except BaseException as error:
            failed.append(error)

    writers = [threading.Thread(target=write, args=(n,)) for n in range(6)]
    for writer in writers:
        writer.start()
    seen: list[list[int]] = [[] for _ in readers]
    while any(writer.is_alive() for writer in writers):
        for ids, reader in zip(seen, readers):
            ids += [event.id for event in reader.look().events]
    assert not failed
    with sessions() as session:
        written = list(session.scalars(select(Event.id).where(Event.operation_id == operation).order_by(Event.id)))
    until = time.monotonic() + 20
    while any(len(ids) < len(written) for ids in seen) and time.monotonic() < until:
        for ids, reader in zip(seen, readers):
            ids += [event.id for event in reader.look().events]
    assert len(written) > 100
    assert all(ids == written for ids in seen)


# -- over the wire ----------------------------------------------------------------------------


@pytest.fixture
def address(sessions, monkeypatch) -> Iterator[str]:
    monkeypatch.setattr(feeds, "_BEAT_EVERY_SECONDS", 0.5)
    app = create_app()

    def own_db() -> Iterator[Session]:
        with sessions() as session:
            yield session
            session.commit()

    app.dependency_overrides[get_db] = own_db
    app.dependency_overrides[get_session_factory] = lambda: sessions
    running = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_config=None, timeout_graceful_shutdown=1))
    thread = threading.Thread(target=running.run, daemon=True)
    thread.start()
    while not running.started:
        time.sleep(0.01)
    port = running.servers[0].sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}"
    running.should_exit = True
    thread.join(timeout=10)


class Listener:
    def __init__(self, lines: Iterator[str]) -> None:
        self._lines = lines

    def next(self, *skip: str) -> tuple[str, Any]:
        kind = ""
        for line in self._lines:
            if line.startswith("event: "):
                kind = line[7:]
            elif line.startswith("data: ") and kind not in skip:
                return kind, json.loads(line[6:])
        return "closed", None


@contextmanager
def listen(address: str, token: str, operation: uuid.UUID, **params: Any) -> Iterator[Listener]:
    with httpx.stream(
        "GET", f"{address}{API}/events/stream", params={"operation_id": str(operation), **params},
        headers={"Authorization": f"Bearer {token}"}, timeout=10,
    ) as response:  # fmt: skip
        assert response.status_code == 200, response.read()
        assert response.headers["content-type"].startswith("text/event-stream")
        assert response.headers["cache-control"] == "no-store"
        yield Listener(response.iter_lines())


def test_a_change_arrives_within_two_seconds(address, sessions, operation, access) -> None:
    with listen(address, access[0], operation) as listener:
        kind, data = listener.next("beat")
        assert kind == "ready" and data["reset"] is False
        for number in range(3):
            begun = time.monotonic()
            add(sessions, operation, number)
            kind, data = listener.next("beat")
            assert (kind, data["payload"]) == ("change", {"n": number})
            assert time.monotonic() - begun < 2
        assert listener.next()[0] == "beat"


def test_a_lost_connection_is_caught_up_with(address, sessions, operation, access) -> None:
    with listen(address, access[0], operation) as listener:
        listener.next("beat")
        add(sessions, operation, 1)
        last = listener.next("beat")[1]["id"]
    add(sessions, operation, 2, 3)
    with listen(address, access[0], operation, after=last) as listener:
        assert listener.next("beat")[0] == "ready"
        assert [listener.next("beat")[1]["payload"]["n"] for _ in range(2)] == [2, 3]


def test_a_lost_tunnel_reaches_the_page_as_an_alert_in_time(address, sessions, access) -> None:
    client = httpx.Client(base_url=f"{address}{API}", headers={"Authorization": f"Bearer {access[0]}"})
    watcher = AlertWatcher(sessions)
    watcher.start()
    try:
        id_ = client.post("/operations", json={"name": "Op"}).json()["id"]
        hosts = [client.post("/hosts", json={"operation_id": id_, "hostname": h}).json()["id"] for h in "ab"]
        body = {"operation_id": id_, "tunnel_type": "socks", "technology": "manual", "source_host_id": hosts[0], "target_host_id": hosts[1]}
        tunnel = client.post("/tunnels", json=body).json()["id"]
        with listen(address, access[0], uuid.UUID(id_)) as listener:
            assert listener.next("beat")[0] == "ready"
            begun = time.monotonic()
            client.patch(f"/tunnels/{tunnel}/state", json={"state": "disconnected"})
            kinds = [listener.next("beat")[1]["event_type"] for _ in range(2)]
            assert kinds == ["tunnel_state_reported", "alert_raised"]
            assert time.monotonic() - begun < 2
    finally:
        watcher.stop()


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong"}])
def test_a_stranger_hears_nothing(address, operation, headers) -> None:
    for params in ({}, {"token": "x"}, {"access_token": "x"}):
        response = httpx.get(f"{address}{API}/events/stream", params={"operation_id": str(operation), **params}, headers=headers)
        assert response.status_code == 401


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "https://evil.example"},
        {"Sec-Fetch-Site": "cross-site"},
        {"Host": "evil.example"},
    ],
)
def test_a_hostile_page_hears_nothing_even_with_a_session(address, operation, access, headers) -> None:
    response = httpx.get(
        f"{address}{API}/events/stream", params={"operation_id": str(operation)},
        headers={"Authorization": f"Bearer {access[0]}", **headers},
    )  # fmt: skip
    assert response.status_code in (400, 403, 421), response.status_code
    assert "access-control-allow-origin" not in response.headers


def test_signing_out_ends_the_stream(address, sessions, operation, access) -> None:
    with listen(address, access[0], operation) as listener:
        listener.next("beat")
        with sessions() as session:
            session.execute(delete(AccessGrant).where(AccessGrant.id == access[1]))
            session.commit()
        add(sessions, operation, 1)
        assert listener.next("beat") == ("end", {"reason": "session"})
        assert listener.next() == ("closed", None)


def test_listening_does_not_keep_a_session_alive(address, sessions, operation, access) -> None:
    def used() -> Any:
        with sessions() as session:
            grant = session.get(AccessGrant, access[1])
            assert grant is not None
            return grant.last_used_at

    with listen(address, access[0], operation) as listener:
        listener.next("beat")
        before = used()
        for _ in range(3):
            assert listener.next()[0] == "beat"
        assert used() == before


def test_an_unknown_operation_is_said_to_be_one(address, access) -> None:
    response = httpx.get(
        f"{address}{API}/events/stream", params={"operation_id": str(uuid.uuid4())}, headers={"Authorization": f"Bearer {access[0]}"}
    )
    assert response.status_code == 404


def test_a_place_is_free_again_once_its_reader_left(address, sessions, operation, access, monkeypatch) -> None:
    from app.api.v1 import events

    monkeypatch.setattr(events._seats, "_free", 1)
    with listen(address, access[0], operation) as first:
        assert first.next("beat")[0] == "ready"
        with listen(address, access[0], operation) as second:
            assert second.next() == ("end", {"reason": "busy"})
    for _ in range(50):
        if events._seats._free == 1:
            break
        time.sleep(0.1)
    assert events._seats._free == 1


def test_open_streams_hold_no_database_connections(address, sessions, operation, access) -> None:
    """The pool is far smaller than the number of pages that may be open."""
    open_ = [listen(address, access[0], operation) for _ in range(20)]
    listeners = [item.__enter__() for item in open_]
    try:
        assert all(listener.next("beat")[0] == "ready" for listener in listeners)
        add(sessions, operation, 7)
        assert {listener.next("beat")[1]["payload"]["n"] for listener in listeners} == {7}
        assert sessions.kw["bind"].pool.checkedout() <= 5
    finally:
        for item in open_:
            item.__exit__(None, None, None)
