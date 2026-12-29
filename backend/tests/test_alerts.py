"""The life of an alert, and what does and does not need attention."""
import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.exc import OperationalError

from app.alerts import watcher as watcher_module
from app.alerts.service import evaluate
from app.alerts.watcher import AlertWatcher
from app.models.alert import Alert
from app.models.host import Host
from app.models.tunnel import Tunnel
from tests.api import API, Api
from tests.test_integrations import (  # noqa: F401 -- fixtures
    Lab,
    agent,
    ligolo_lab,
    poll,
)


@pytest.fixture
def api(db_client) -> Api:
    return Api(db_client)


@pytest.fixture
def look(db_session):
    """What the watcher does, at a time of our choosing."""

    def run(api: Api, now: datetime | None = None) -> int:
        db_session.expire_all()
        changed = evaluate(db_session, uuid.UUID(api.operation), now)
        db_session.commit()
        return changed

    return run


def alerts(api: Api, *status: str) -> list[dict]:
    return [a for a in api.get("/alerts") if not status or a["status"] in status]


def acknowledge(api: Api, *some: dict) -> list[dict]:
    seen = [{"id": a["id"], "occurrence": a["occurrences"]} for a in some]
    return api.post("/alerts/acknowledge", operation_id=api.operation, alerts=seen)


def lifecycle(api: Api) -> list[str]:
    names = ("alert_raised", "alert_acknowledged", "alert_recovered", "alert_closed")
    return [e["event_type"].removeprefix("alert_") for e in api.events(*names)]


@pytest.fixture
def tunnel(api) -> str:
    return api.tunnel(api.host("me", primary_role="operator"), api.host("pivot"))


def report(api: Api, id_: str, state: str) -> None:
    api.patch(f"/tunnels/{id_}/state", state=state)


# -- lost tunnels --------------------------------------------------------------------------


def test_a_lost_tunnel_is_one_alert_through_all_of_its_life(api, look, tunnel) -> None:
    report(api, tunnel, "connected")
    assert look(api) == 0 and alerts(api) == []
    report(api, tunnel, "disconnected")
    # However often it is looked at, and however often it is reported.
    look(api), look(api)
    report(api, tunnel, "disconnected")
    look(api)
    [first] = alerts(api)
    assert (first["kind"], first["status"], first["occurrences"]) == ("tunnel_lost", "active", 1)
    assert first["subject_id"] == tunnel and "me → pivot" in first["summary"]

    [seen] = acknowledge(api, first)
    assert seen["acknowledged_at"] and seen["acknowledged_by"] and seen["status"] == "active"
    assert acknowledge(api, first) == []
    look(api)
    assert alerts(api)[0]["acknowledged_at"]

    report(api, tunnel, "connected")
    look(api), look(api)
    [recovered] = alerts(api)
    assert recovered["id"] == first["id"] and recovered["status"] == "recovered" and recovered["ended_at"]

    # Lost again: the same alert, not seen by anyone yet.
    report(api, tunnel, "disconnected")
    look(api)
    [again] = alerts(api)
    assert again["id"] == first["id"] and again["occurrences"] == 2
    assert again["acknowledged_at"] is None and again["ended_at"] is None
    assert again["first_raised_at"] == first["first_raised_at"] < again["raised_at"]
    assert lifecycle(api) == ["raised", "acknowledged", "recovered", "raised"]


def test_an_unknown_state_neither_raises_nor_recovers(api, look, tunnel) -> None:
    look(api)
    assert alerts(api) == []
    report(api, tunnel, "disconnected")
    look(api)
    report(api, tunnel, "unknown")
    look(api)
    [alert] = alerts(api)
    assert alert["status"] == "active" and "not known" in alert["detail"]["undecided"]
    report(api, tunnel, "reachable")
    look(api)
    [alert] = alerts(api)
    assert alert["status"] == "recovered" and "undecided" not in alert["detail"]


def test_acknowledging_does_not_cover_what_came_after(api, look, tunnel) -> None:
    report(api, tunnel, "disconnected")
    look(api)
    [old] = alerts(api)
    report(api, tunnel, "connected")
    look(api)
    report(api, tunnel, "disconnected")
    look(api)
    # The page still showed the first loss.
    assert acknowledge(api, old) == []
    assert alerts(api)[0]["acknowledged_at"] is None


def test_an_alert_about_something_removed_is_closed_not_recovered(api, look, tunnel) -> None:
    report(api, tunnel, "disconnected")
    look(api)
    api.review("reject", "tunnel", tunnel)
    look(api)
    assert [a["status"] for a in alerts(api)] == ["closed"]
    assert lifecycle(api) == ["raised", "closed"]


def test_alerts_stay_with_their_operation(api, look, tunnel) -> None:
    report(api, tunnel, "disconnected")
    look(api)
    other = Api(api.client)
    look(other)
    assert alerts(other) == []
    [alert] = alerts(api)
    assert acknowledge(other, alert) == []
    counts = api.client.get(f"{API}/alerts/counts").json()
    assert {"operation_id": api.operation, "active": 1, "unacknowledged": 1} in counts
    assert other.operation not in {c["operation_id"] for c in counts}


def test_an_archived_operation_is_left_as_it_is(api, look, tunnel) -> None:
    report(api, tunnel, "disconnected")
    look(api)
    [alert] = alerts(api)
    api.set_status("archived")
    assert look(api) == 0
    seen = [{"id": alert["id"], "occurrence": 1}]
    api.post("/alerts/acknowledge", 409, operation_id=api.operation, alerts=seen)


def test_deleting_an_operation_takes_its_alerts_along(api, look, tunnel, db_session) -> None:
    report(api, tunnel, "disconnected")
    look(api)
    api.set_status("archived")
    response = api.client.post(f"{API}/operations/{api.operation}/delete", json={"confirm_name": "Op"})
    assert response.is_success, response.text
    db_session.expire_all()
    assert db_session.query(Alert).filter_by(operation_id=uuid.UUID(api.operation)).count() == 0


# -- silent tools ------------------------------------------------------------------------------


def test_a_silent_tool_makes_tunnels_unknown_and_never_disconnected(api, look, ligolo_lab) -> None:  # noqa: F811
    ligolo_lab.poll()
    look(api)
    assert alerts(api, "active") == []
    ligolo_lab.tool.down = True
    ligolo_lab.poll()
    # One failure is not silence yet.
    look(api)
    assert alerts(api, "active") == []
    ligolo_lab.poll(5)
    look(api), look(api)
    [alert] = alerts(api, "active")
    assert alert["kind"] == "tool_silent" and alert["severity"] == "warning"
    assert "does not mean disconnected" in alert["summary"]
    assert set(ligolo_lab.states().values()) == {"unknown"}
    assert all(e["payload"]["reported_state"] != "disconnected" for e in api.events("tunnel_state_reported"))

    ligolo_lab.tool.down = False
    ligolo_lab.poll()
    look(api)
    assert [(a["kind"], a["status"]) for a in alerts(api)] == [("tool_silent", "recovered")]


def test_an_agent_that_left_is_a_lost_tunnel(api, look, ligolo_lab) -> None:  # noqa: F811
    """The tool itself says so, which is something else than not hearing from it."""
    ligolo_lab.poll()
    ligolo_lab.tool.agents = {}
    ligolo_lab.poll(3)
    look(api)
    assert [a["kind"] for a in alerts(api, "active")] == ["tunnel_lost"]


def test_switching_a_silent_tool_off_closes_its_alert(api, look, ligolo_lab) -> None:  # noqa: F811
    ligolo_lab.tool.down = True
    ligolo_lab.poll(6)
    look(api)
    api.patch(f"/integrations/{ligolo_lab.id}", enabled=False)
    look(api)
    assert [a["status"] for a in alerts(api) if a["kind"] == "tool_silent"] == ["closed"]


# -- conflicts and stale records ---------------------------------------------------------------------


def _conflict(api: Api, ligolo_lab: Lab) -> str:  # noqa: F811
    """What a person confirmed and the tool reports otherwise."""
    ligolo_lab.poll()
    [interface] = [i for i in api.get("/network-interfaces") if i["ip_address"] == "10.0.0.5"]
    api.patch(f"/network-interfaces/{interface['id']}", interface_name="ens1")
    ligolo_lab.poll()
    return interface["id"]


def test_a_conflict_is_raised_with_both_sides_and_recovers_when_settled(api, look, ligolo_lab) -> None:  # noqa: F811
    interface = _conflict(api, ligolo_lab)
    look(api), look(api)
    [alert] = [a for a in alerts(api, "active") if a["kind"] == "conflict"]
    assert (alert["subject_type"], alert["subject_id"], alert["occurrences"]) == ("interface", interface, 1)
    [field] = alert["detail"]["fields"]
    assert (field["field"], field["recorded"], field["reported"]) == ("interface_name", "ens1", "eth0")
    [item] = [i for i in api.get("/attention") if i["kind"] == "conflict"]
    assert "Interface name: recorded as ens1, my ligolo reports eth0." in item["context"]
    assert item["actions"][0]["page"] == "hosts" and item["actions"][0]["values"]["sel"].startswith("host:")
    api.patch(f"/network-interfaces/{interface}", interface_name="eth0")
    ligolo_lab.poll()
    look(api)
    assert [a["status"] for a in alerts(api) if a["kind"] == "conflict"] == ["recovered"]


def test_only_records_that_matter_go_stale_loudly(api, look, db_session, tunnel) -> None:
    report(api, tunnel, "connected")
    target = api.host("scanned")
    important = api.host("important", is_important=True)
    long_ago = datetime.now(timezone.utc) - timedelta(days=3)
    for id_ in (target, important):
        host = db_session.get(Host, uuid.UUID(id_))
        host.last_observed_at = host.stale_since = long_ago
    db_session.get(Tunnel, uuid.UUID(tunnel)).state_updated_at = long_ago
    db_session.commit()
    look(api)
    stale = {a["subject_id"]: a for a in alerts(api, "active") if a["kind"] == "stale"}
    assert set(stale) == {important, tunnel}
    # Old is not the same as gone.
    assert "nothing has confirmed" in stale[tunnel]["summary"]
    report(api, tunnel, "connected")
    look(api)
    assert next(a for a in alerts(api) if a["subject_id"] == tunnel)["status"] == "recovered"


def test_a_state_goes_stale_by_the_clock_alone(api, look, tunnel) -> None:
    report(api, tunnel, "connected")
    assert look(api) == 0
    assert look(api, datetime.now(timezone.utc) + timedelta(hours=25)) == 1


# -- important hosts -----------------------------------------------------------------------------------


def _office(api: Api) -> tuple[str, str, str]:
    network = api.network("10.5.0.0/24")
    me = api.host("me", primary_role="operator")
    pivot = api.host("pivot", ip_address="10.5.0.1", network_id=network)
    db = api.host("db", ip_address="10.5.0.20", network_id=network, is_important=True)
    tunnel = api.tunnel(me, pivot, listener_port=1080)
    return me, db, tunnel


def test_the_last_route_to_an_important_host_is_missed(api, look) -> None:
    me, db, tunnel = _office(api)
    report(api, tunnel, "connected")
    look(api)
    # Remembered, but nothing to show.
    assert alerts(api) == [] and api.get("/attention") == []
    report(api, tunnel, "disconnected")
    look(api), look(api)
    found = {a["kind"]: a for a in alerts(api, "active")}
    assert set(found) == {"tunnel_lost", "host_unreachable"}
    lost = found["host_unreachable"]
    assert lost["subject_id"] == db and lost["severity"] == "critical" and "any more" in lost["summary"]
    [item] = [i for i in api.get("/attention") if i["kind"] == "host_unreachable"]
    assert any("me → pivot" in line for line in item["context"])
    assert item["actions"][0]["values"] == {"from": f"host:{me}", "to": f"host:{db}"}
    report(api, tunnel, "connected")
    look(api)
    assert {a["status"] for a in alerts(api)} == {"recovered"}


def test_a_route_that_never_was_is_not_called_lost(api, look) -> None:
    api.host("me", primary_role="operator")
    api.host("db", is_important=True)
    look(api)
    [alert] = alerts(api, "active")
    assert alert["summary"] == "No route to db is recorded." and alert["severity"] == "warning"


def test_uncertainty_about_an_important_host_is_not_a_loss(api, look) -> None:
    _, _, tunnel = _office(api)
    report(api, tunnel, "connected")
    look(api)
    report(api, tunnel, "unknown")
    look(api)
    assert alerts(api) == []


def test_a_host_no_longer_important_is_no_longer_watched(api, look) -> None:
    api.host("me", primary_role="operator")
    db = api.host("db", is_important=True)
    look(api)
    api.patch(f"/hosts/{db}", is_important=False)
    look(api)
    assert [a["status"] for a in alerts(api)] == ["closed"]


def test_without_a_starting_point_that_is_what_needs_attention(api, look) -> None:
    api.host("db", is_important=True)
    look(api)
    assert alerts(api) == []
    [item] = api.get("/attention")
    assert item["kind"] == "unwatched" and item["actions"][0]["values"] == {"primary_role": "operator"}


# -- what needs attention --------------------------------------------------------------------------------


def test_ordinary_scanned_targets_do_not_need_attention(api, look) -> None:
    network = api.network("10.0.0.0/24")
    for number in range(1, 40):
        api.host(f"target{number}", ip_address=f"10.0.0.{number}", network_id=network)
    look(api)
    assert api.get("/attention") == [] and alerts(api) == []


def test_unacknowledged_and_severe_comes_first(api, look, tunnel) -> None:
    second = api.tunnel(api.host("a"), api.host("b"))
    report(api, tunnel, "disconnected")
    report(api, second, "disconnected")
    api.patch(f"/operations/{api.operation}", ends_on="2020-01-01")
    look(api)
    acknowledge(api, next(a for a in alerts(api) if a["subject_id"] == tunnel))
    items = api.get("/attention")
    assert [i["subject"]["id"] if i["subject"] else i["kind"] for i in items] == [second, "engagement", tunnel]
    assert all(i["title"] and i["actions"] for i in items)


def test_a_lost_tunnel_says_what_needs_it(api, look, tunnel) -> None:
    far, further = (api.host(name) for name in ("far", "further"))
    second = api.tunnel(api.host("middle"), far)
    third = api.tunnel(far, further)
    for dependent, on in ((second, tunnel), (third, second)):
        api.post("/dependencies", dependent_tunnel_id=dependent, depends_on_tunnel_id=on, dependency_type="routing")
    report(api, tunnel, "disconnected")
    look(api)
    [item] = api.get("/attention")
    assert item["context"] == ["Recorded as needing it: far → further, middle → far."]


def test_a_failed_scan_needs_attention_until_one_works(api, db_session) -> None:
    from app.models.discovery import DiscoveryJob, DiscoveryScope, JobKind, JobStatus

    made = api.post("/discovery/scopes", operation_id=api.operation, cidr="10.0.0.0/29", authorised=True)

    def job(status: JobStatus, minutes: int) -> None:
        when = datetime.now(timezone.utc) - timedelta(minutes=minutes)
        db_session.add(
            DiscoveryJob(
                operation_id=uuid.UUID(api.operation), kind=JobKind.REMOTE, status=status, error="It broke",
                scope_id=db_session.get(DiscoveryScope, uuid.UUID(made["id"])).id, settings={"cidr": "10.0.0.0/29"},
                created_at=when, finished_at=when,
            )
        )  # fmt: skip
        db_session.commit()

    job(JobStatus.FAILED, 5)
    [item] = api.get("/attention")
    assert item["kind"] == "scan_failed" and item["context"] == ["It broke"]
    job(JobStatus.COMPLETED, 1)
    assert api.get("/attention") == []


def test_a_tunnel_to_an_excluded_host_is_pointed_out(api) -> None:
    network = api.network("10.0.0.0/24")
    barred = api.host("barred", ip_address="10.0.0.9", network_id=network)
    api.tunnel(api.host("me", primary_role="operator"), barred)
    api.patch(f"/operations/{api.operation}", excluded_ranges=["10.0.0.9"])
    [item] = api.get("/attention")
    assert item["severity"] == "critical" and "excluded" in item["title"]


# -- kept up to date by itself ---------------------------------------------------------------------------


def test_the_watcher_acts_on_what_was_logged(api, session_factory, db_session, tunnel) -> None:
    watcher = AlertWatcher(session_factory)
    watcher.tick()
    report(api, tunnel, "disconnected")
    db_session.commit()
    watcher.tick()
    db_session.expire_all()
    [alert] = alerts(api)
    assert alert["status"] == "active"
    watcher.tick()
    assert alerts(api)[0]["occurrences"] == 1


def test_a_change_does_not_wait_for_the_look_at_everything_else(api, session_factory, monkeypatch, tunnel) -> None:
    """With many operations the regular look takes long, and it once held up an alert for ten seconds."""
    others = [Api(api.client).operation for _ in range(12)]
    looked: list[str] = []

    def slow(_, operation_id) -> None:
        looked.append(str(operation_id))
        time.sleep(0.05)

    monkeypatch.setattr(watcher_module, "evaluate", slow)
    watcher = AlertWatcher(session_factory)
    watcher.tick()
    assert len(looked) == 13  # Something was logged in each.
    monkeypatch.setattr(watcher, "_last_full", float("-inf"))
    looked.clear()
    watcher.tick()
    assert 1 <= len(looked) < 12  # Only as many as fit in one look.
    report(api, tunnel, "disconnected")
    before = len(looked)
    watcher.tick()
    assert looked[before] == api.operation
    for _ in range(12):
        watcher.tick()
    assert set(others) <= set(looked)


def test_a_change_is_not_forgotten_when_the_database_fails(api, session_factory, monkeypatch, tunnel) -> None:
    watcher = AlertWatcher(session_factory)
    for _ in range(3):
        watcher.tick()
    report(api, tunnel, "disconnected")

    def failing(*_) -> None:
        raise OperationalError("select 1", {}, Exception("connection lost"))

    with monkeypatch.context() as broken:
        broken.setattr(watcher_module, "evaluate", failing)
        with pytest.raises(OperationalError):
            watcher.tick()
    watcher.tick()
    assert [alert["status"] for alert in alerts(api)] == ["active"]
