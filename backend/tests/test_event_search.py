"""Finding things in the whole log, not only in the part a page has loaded."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.models.event import Event, EventSource
from tests.api import API, Api


@pytest.fixture
def api(db_client) -> Api:
    return Api(db_client)


def add(db_session, api: Api, number: int, **payload) -> None:
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    db_session.add_all(
        Event(
            operation_id=uuid.UUID(api.operation), event_type="noise", payload={"n": n, **payload},
            source=EventSource.SYSTEM, occurred_at=start + timedelta(minutes=n),
        )
        for n in range(number)
    )  # fmt: skip
    db_session.commit()


def find(api: Api, q: str = "", **more) -> list[dict]:
    found = api.get("/events", q=q, limit=500, **more)
    assert api.get("/events/count", q=q, **more) == {"total": len(found)}
    return found


def test_the_oldest_event_is_found_behind_thousands(api, db_session) -> None:
    needle = api.host("needle")
    add(db_session, api, 3000)
    [event] = find(api, "needle")
    assert event["payload"]["host_id"] == needle or event["entity_id"] == needle
    assert find(api, "NEEDLE") == [event]
    assert len(api.get("/events", limit=100)) == 100
    assert api.get("/events/count")["total"] > 3000


def test_pages_of_a_search_neither_overlap_nor_leave_out(api, db_session) -> None:
    add(db_session, api, 250, what="haystack")
    add(db_session, api, 50)
    seen: list[int] = []
    before = {}
    while page := api.get("/events", q="haystack", limit=60, **before):
        seen += [e["id"] for e in page]
        before = {"before_id": seen[-1]}
    assert len(seen) == len(set(seen)) == 250 and seen == sorted(seen, reverse=True)


def test_events_are_found_by_the_name_of_what_they_are_about(api) -> None:
    me, pivot = api.host("kali"), api.host("jumpbox")
    tunnel = api.tunnel(me, pivot)
    api.patch(f"/tunnels/{tunnel}/state", state="connected")
    api.host("other")
    kinds = {e["event_type"] for e in find(api, "jumpbox")}
    # The report itself only has ids in it.
    assert "tunnel_state_reported" in kinds
    assert not any("other" in str(e["payload"]) for e in find(api, "jumpbox"))
    # Renaming does not hide what happened under the old name.
    api.patch(f"/hosts/{pivot}", hostname="gw01")
    assert {e["event_type"] for e in find(api, "jumpbox")} >= {"host_added", "host_updated"}


def test_a_removed_record_is_still_found_by_its_name(api) -> None:
    gone = api.host("shortlived")
    assert api.client.delete(f"{API}/records/host/{gone}").is_success
    assert {e["event_type"] for e in find(api, "shortlived")} == {"host_added", "record_removed"}


def test_field_names_and_ids_are_not_what_people_search_for(api) -> None:
    host = api.host("web")
    assert find(api, "hostname") == []
    assert find(api, "operation_id") == []
    # Part of an id only counts when it looks like one.
    assert {e["event_type"] for e in find(api, host)} == {"host_added"}
    assert find(api, host[:8])


@pytest.mark.parametrize("text", ["100%", "a_b", 'say "hi"', "back\\slash", "ünï", "→"])
def test_awkward_characters_are_taken_literally(api, text) -> None:
    api.host(text)
    api.host("100 a-b say hi backslash uni")
    found = find(api, text)
    assert [e["event_type"] for e in found] == ["host_added"], found


def test_all_words_have_to_fit(api) -> None:
    api.host("alpha")
    api.host("beta")
    assert len(find(api, "host added")) == 2
    assert len(find(api, "added alpha")) == 1
    assert find(api, "alpha beta") == []


def test_filters_narrow_a_search_down_together(api, db_session) -> None:
    host = api.host("alpha")
    api.patch(f"/hosts/{host}", primary_role="pivot")
    api.host("beta")
    add(db_session, api, 5, hostname="alpha")
    assert len(find(api, "alpha", event_type=["host_added"])) == 1
    assert len(find(api, event_type=["host_added", "host_updated"])) == 3
    assert len(find(api, record_id=host)) == 2
    assert len(find(api, source="system", event_type="noise")) == 5
    window = {"since": "2026-01-01T00:01:00Z", "until": "2026-01-01T00:03:00Z"}
    assert [e["payload"]["n"] for e in find(api, **window)] == [2, 1]


def test_reports_that_were_not_applied_can_be_singled_out(api) -> None:
    tunnel = api.tunnel(api.host("a"), api.host("b"))
    api.patch(f"/tunnels/{tunnel}/state", state="connected")
    late = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    api.patch(f"/tunnels/{tunnel}/state", state="disconnected", occurred_at=late)
    [event] = find(api, not_applied=True)
    assert event["payload"]["reported_state"] == "disconnected"


def test_one_operation_never_finds_the_events_of_another(api) -> None:
    api.host("secret")
    other = Api(api.client)
    assert find(other, "secret") == []


@pytest.mark.parametrize(
    "bad", [{"since": "2026-01-01T00:00:00"}, {"q": "x" * 201}, {"source": "me"}, {"q": "a\0b"}, {"limit": 501}]
)
def test_bad_filters_are_refused(api, bad) -> None:
    response = api.client.get(f"{API}/events", params={"operation_id": api.operation, **bad})
    assert response.status_code == 422


def test_searching_changes_nothing_in_the_log(api) -> None:
    api.host("alpha")
    before = api.get("/events", limit=500)
    find(api, "alpha")
    assert api.get("/events", limit=500) == before
