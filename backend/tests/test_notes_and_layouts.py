"""Notes on records, and the saved arrangement of the topology."""
import uuid

import pytest

from tests.api import API, Api

HOST = "host"


@pytest.fixture
def api(db_client):
    return Api(db_client)


def note(api, type_, id_, body="Reboots at 02:00"):
    return api.post("/notes", entity_type=type_, entity_id=id_, body=body)


def test_note_is_written_changed_and_removed(api):
    host = api.host("db-01")
    made = note(api, HOST, host, "  Reboots at 02:00  ")
    assert (made["body"], made["edited_at"]) == ("Reboots at 02:00", None)
    assert made["author"]
    changed = api.patch(f"/notes/{made['id']}", body="Reboots at 03:00")
    assert changed["edited_at"]
    assert [n["body"] for n in api.get("/notes")] == ["Reboots at 03:00"]
    assert api.client.delete(f"{API}/notes/{made['id']}").status_code == 204
    assert api.get("/notes") == []


def test_log_tells_of_a_note_but_never_what_it_said(api):
    host = api.host("db-01")
    made = note(api, HOST, host, "hunter2 is the password")
    api.patch(f"/notes/{made['id']}", body="forget hunter2")
    api.client.delete(f"{API}/notes/{made['id']}")
    events = api.events("note_added", "note_changed", "note_removed")
    assert [e["event_type"] for e in events] == ["note_added", "note_changed", "note_removed"]
    assert all(e["entity_id"] == host for e in events)
    assert "hunter2" not in str(api.events())


def test_saving_the_same_text_is_no_edit(api):
    made = note(api, HOST, api.host())
    assert api.patch(f"/notes/{made['id']}", body=made["body"])["edited_at"] is None
    assert api.events("note_changed") == []


def test_every_kind_of_record_can_carry_a_note(api):
    host, other = api.host("a"), api.host("b")
    network = api.network("10.0.0.0/24")
    interface = api.post("/network-interfaces", host_id=host, network_id=network, ip_address="10.0.0.5")["id"]
    tunnel = api.tunnel(host, other)
    route = api.post("/routing-entries", host_id=host, destination="10.9.0.0/16", gateway="10.0.0.1")["id"]
    for type_, id_ in ((HOST, host), ("network", network), ("interface", interface), ("tunnel", tunnel), ("route", route)):
        note(api, type_, id_)
    assert len(api.get("/notes")) == 5


@pytest.mark.parametrize("body", ["", "   ", "x" * 10_001])
def test_empty_or_endless_text_is_refused(api, body):
    api.post("/notes", 422, entity_type=HOST, entity_id=api.host(), body=body)


def test_note_on_nothing_is_refused(api):
    api.post("/notes", 404, entity_type=HOST, entity_id=str(uuid.uuid4()), body="x")
    # A network's id is no host.
    api.post("/notes", 404, entity_type=HOST, entity_id=api.network("10.0.0.0/24"), body="x")


def test_note_changes_nothing_about_the_record(api):
    host = api.host("db-01")
    before = api.one("/hosts", host)
    note(api, HOST, host)
    assert api.one("/hosts", host) == before


def test_merge_keeps_the_notes_of_both(api):
    keep, duplicate = api.host("db-01"), api.host("db-01b")
    for host in (keep, duplicate):
        api.post("/network-interfaces", host_id=host, ip_address="10.0.0.5")
    twin = next(i for i in api.get("/network-interfaces") if i["host_id"] == duplicate)["id"]
    note(api, HOST, keep, "one")
    note(api, HOST, duplicate, "two")
    note(api, "interface", twin, "three")
    api.post(f"/hosts/{keep}/merge", duplicate_id=duplicate)
    kept = next(i for i in api.get("/network-interfaces"))["id"]
    # One transaction gives them all the same time, so their order says nothing here.
    assert {n["body"]: n["entity_id"] for n in api.get("/notes")} == {"one": keep, "two": keep, "three": kept}


def test_removal_says_how_many_notes_go_and_takes_only_those(api):
    host, other = api.host("a"), api.host("b")
    interface = api.post("/network-interfaces", host_id=host, ip_address="10.0.0.5")["id"]
    note(api, HOST, host)
    note(api, "interface", interface)
    note(api, HOST, other, "stays")
    assert api.get(f"/records/host/{host}/removal")["notes"] == 2
    assert api.client.delete(f"{API}/records/host/{host}").status_code == 204
    assert [n["body"] for n in api.get("/notes")] == ["stays"]
    assert api.events("record_removed")[0]["payload"]["notes_removed"] == 2


def test_archived_operation_takes_no_notes(api):
    made = note(api, HOST, host := api.host())
    api.set_status("archived")
    api.post("/notes", 409, entity_type=HOST, entity_id=host, body="x")
    api.patch(f"/notes/{made['id']}", 409, body="y")
    assert api.client.delete(f"{API}/notes/{made['id']}").status_code == 409
    assert [n["body"] for n in api.get("/notes")] == [made["body"]]
    assert api.client.get(f"{API}/operations/{api.operation}/contents").json()["notes"] == 1


def test_deleting_an_operation_takes_its_notes_and_arrangement(api):
    note(api, HOST, api.host())
    api.patch(layout_of(api), folded=[])
    api.set_status("archived")
    response = api.client.post(f"{API}/operations/{api.operation}/delete", json={"confirm_name": "Op"})
    assert response.status_code == 204
    assert api.get("/notes") == []


def layout_of(api):
    return f"/operations/{api.operation}/layout"


CAMERA = {"position": [1.5, 200, 300], "target": [0, 0, 0]}


def test_arrangement_starts_empty_and_keeps_what_was_saved(api):
    assert api.get(layout_of(api)) == {"pins": {}, "folded": None, "camera": None}
    host, network = f"host:{uuid.uuid4()}", f"network:{uuid.uuid4()}"
    api.patch(layout_of(api), pins={host: {"x": 1.5, "z": -2}}, folded=[network])
    api.patch(layout_of(api), camera=CAMERA)
    assert api.get(layout_of(api)) == {"pins": {host: {"x": 1.5, "z": -2.0}}, "folded": [network], "camera": CAMERA}
    # Nothing folded was chosen, which is not the same as never having chosen.
    api.patch(layout_of(api), folded=[], pins={}, camera=None)
    assert api.get(layout_of(api)) == {"pins": {}, "folded": [], "camera": None}


@pytest.mark.parametrize(
    "body",
    [
        {"pins": {"host:nonsense": {"x": 1, "z": 1}}},
        {"pins": {f"tunnel:{uuid.uuid4()}": {"x": 1, "z": 1}}},
        {"pins": {f"host:{uuid.uuid4()}": {"x": 1e300, "z": 1}}},
        {"folded": ["<script>"]},
        {"camera": {"position": [0, 0], "target": [0, 0, 0]}},
        {"other": 1},
    ],
)
def test_arrangement_refuses_anything_else(api, body):
    api.patch(layout_of(api), 422, **body)


def test_arrangement_is_no_part_of_the_record(api):
    before = len(api.events())
    api.set_status("archived")
    api.patch(layout_of(api), camera=CAMERA)
    assert len(api.events()) == before + 1  # only the archiving
    assert api.client.patch(f"{API}/operations/{uuid.uuid4()}/layout", json={}).status_code == 404
