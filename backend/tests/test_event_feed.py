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
from sqlalchemy import create_engine, delete, select, text
from sqlalchemy import event as listeners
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


def _writer_that_seems_not_to_exist(sessions, operation: uuid.UUID, quick: Session, slow: Session) -> None:
    """`slow` takes the first number and stays open. `quick` takes the second and commits.

    But `quick` got its transaction id first. The highest id that ended is then
    lower than that of `slow`, so a snapshot's xmax does not cover it.
    """
    quick.execute(text("SELECT pg_current_xact_id()"))
    log(slow, operation, 1)
    log(quick, operation, 2)
    quick.commit()
    with sessions() as session:
        xmax = session.scalar(text("SELECT pg_snapshot_xmax(pg_current_snapshot())::text::bigint"))
    running = slow.scalar(text("SELECT pg_current_xact_id()::text::bigint"))
    assert running >= xmax, "another transaction on the server came between, so this shows nothing"


def test_a_writer_newer_than_all_that_ended_is_waited_for(sessions, operation, feed) -> None:
    with sessions() as quick, sessions() as slow:
        _writer_that_seems_not_to_exist(sessions, operation, quick, slow)
        assert [numbers(feed) for _ in range(5)] == [[]] * 5
        slow.commit()
    assert heard(feed, 2) == [1, 2]


def test_a_reader_that_comes_then_waits_for_that_writer_too(sessions, operation, access) -> None:
    with sessions() as quick, sessions() as slow:
        _writer_that_seems_not_to_exist(sessions, operation, quick, slow)
        late = Feed(sessions, operation, access[1])
        assert [late.look().cursor for _ in range(5)] == [None] * 5
        slow.commit()
    assert begin(late).events == []


def test_a_writer_stopped_right_after_taking_its_number_is_waited_for(sessions, operation, feed) -> None:
    """A real INSERT, held where it has a number but no transaction id yet."""
    # The first number of all, and one in 32 after that, does come with an id.
    add(sessions, operation, 0)
    assert heard(feed) == [0]
    with sessions() as session:
        session.execute(
            text("""
            CREATE FUNCTION hold() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
              IF NEW.event_type = 'held' THEN PERFORM pg_advisory_lock_shared(42); PERFORM pg_advisory_unlock_shared(42); END IF;
              RETURN NEW;
            END $$""")
        )
        session.execute(text("CREATE TRIGGER hold BEFORE INSERT ON events FOR EACH ROW EXECUTE FUNCTION hold()"))
        session.commit()

    def write() -> None:
        with sessions() as slow:
            slow.execute(
                text("""
                INSERT INTO events (operation_id, event_type, payload, source, occurred_at)
                VALUES (:id, 'held', '{"n": 1}', 'user', now())"""),
                {"id": operation},
            )
            slow.commit()

    writer = threading.Thread(target=write)
    with sessions() as gate:
        gate.execute(text("SELECT pg_advisory_lock(42)"))
        writer.start()
        held = text("SELECT backend_xid IS NULL FROM pg_stat_activity WHERE wait_event = 'advisory' AND datname = current_database()")
        until = time.monotonic() + 10
        with sessions() as session:
            while (without_id := session.scalar(held)) is None and time.monotonic() < until:
                session.rollback()
        assert without_id is True
        add(sessions, operation, 2)
        looks = [numbers(feed) for _ in range(5)]
        gate.execute(text("SELECT pg_advisory_unlock(42)"))
    writer.join()
    assert looks == [[]] * 5
    assert heard(feed, 2) == [1, 2]


def test_locks_are_only_looked_at_when_a_number_is_missing(sessions, operation, feed) -> None:
    asked: list[str] = []
    with sessions() as session:
        engine = session.get_bind()

    def count(*args: Any) -> None:
        asked.append(args[2])

    listeners.listen(engine, "before_cursor_execute", count)
    for number in range(5):
        add(sessions, operation, number)
        assert numbers(feed) == [number]
        assert numbers(feed) == []
    assert asked and not [statement for statement in asked if "pg_locks" in statement]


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


@pytest.mark.parametrize("workers", [2, 3, 8])
def test_many_writers_at_once_are_all_heard_exactly_once_and_in_order(sessions, operation, access, workers) -> None:
    """Writers that overlap in every way, for some seconds, with readers that stay and one that keeps reconnecting.

    With only a few there are moments when all but one have ended. Those are the difficult ones.
    """
    other = new_operation(sessions)
    readers = [Feed(sessions, operation, access[1]) for _ in range(4)]
    for reader in readers:
        begin(reader)
    failed: list[BaseException] = []
    stop = time.monotonic() + 4

    def write(worker: int) -> None:
        number = 0
        try:
            while time.monotonic() < stop:
                number += 1
                with sessions() as session:
                    if (worker + number) % 3 == 0:  # An id long before a number.
                        session.execute(text("SELECT pg_current_xact_id()"))
                        time.sleep((worker * number % 4) / 1000)
                    log(session, other if number % 5 == 4 else operation, number)
                    if number % 7 == 3:
                        log(session, operation, number)
                    time.sleep((worker * number % 5) / 1000)
                    session.rollback() if number % 6 == 5 else session.commit()
        except BaseException as error:
            failed.append(error)

    writers = [threading.Thread(target=write, args=(n,)) for n in range(workers)]
    seen: list[list[int]] = [[] for _ in readers]

    def read_all() -> None:
        for place, reader in enumerate(readers):
            seen[place] += [event.id for event in reader.look().events]
        # The last one hangs up each time, and comes back with only the last number it was told.
        readers[-1] = Feed(sessions, operation, access[1], after=readers[-1].cursor)
        readers[-1].look()

    for writer in writers:
        writer.start()
    while any(writer.is_alive() for writer in writers):
        read_all()
    assert not failed
    with sessions() as session:
        written = list(session.scalars(select(Event.id).where(Event.operation_id == operation).order_by(Event.id)))
        newest = session.scalar(select(Event.id).order_by(Event.id.desc()).limit(1))
    until = time.monotonic() + 20
    while any((reader.cursor or 0) < newest for reader in readers) and time.monotonic() < until:
        read_all()
    assert len(written) > 150
    for ids in seen:
        assert sorted(set(written) - set(ids)) == [], "lost"
        assert ids == written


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
