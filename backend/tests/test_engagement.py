"""What the engagement allows, enforced where it counts: before anything is contacted."""
import asyncio
from datetime import date, datetime, timedelta, timezone
from ipaddress import ip_network

import pytest

from app.discovery import jobs, probe
from app.discovery.engagement import Engagement, Window
from app.discovery.scope import ScopeError
from app.models.operation import Operation
from tests.api import API, Api
from tests.test_discovery import answers, scan, scope  # noqa: F401 -- a fixture

UTC = timezone.utc


@pytest.fixture
def api(db_client) -> Api:
    return Api(db_client)


def limits(included=(), excluded=(), starts=None, ends=None) -> Engagement:
    return Engagement(tuple(map(ip_network, included)), tuple(map(ip_network, excluded)), starts, ends)


def engage(api: Api, status: int = 200, **details) -> dict:
    return api.patch(f"/operations/{api.operation}", status, **details)


# -- the rules themselves -------------------------------------------------------------


@pytest.mark.parametrize(
    ("range_", "standing"),
    [
        ("10.0.1.0/25", "included"),
        ("10.0.0.0/24", "included"),  # By two ranges together.
        ("10.0.0.0/23", "partly_excluded"),
        ("10.0.0.0/22", "partly_outside"),
        ("192.168.0.0/24", "outside"),
        ("10.0.1.128/28", "excluded"),
        ("10.0.1.128/27", "partly_excluded"),
        ("2001:db8::/120", "outside"),
        ("0.0.0.0/0", "partly_outside"),
    ],
)
def test_how_a_range_stands_to_the_engagement(range_, standing) -> None:
    engagement = limits(["10.0.0.0/25", "10.0.0.128/25", "10.0.1.0/24"], ["10.0.1.128/28"])
    assert engagement.standing(ip_network(range_)).value == standing


def test_nothing_recorded_limits_nothing_but_exclusions_always_hold() -> None:
    assert limits().standing(ip_network("10.0.0.0/8")).value == "unstated"
    assert limits(excluded=["10.0.0.0/8"]).standing(ip_network("10.1.0.0/16")).value == "excluded"


def test_the_addresses_of_a_scan_leave_out_both_kinds_of_exclusion() -> None:
    rules = limits(excluded=["10.0.0.2/32", "10.0.0.4/30"]).rules("10.0.0.0/29", ["10.0.0.1"])
    assert [str(a) for a in rules.addresses()] == ["10.0.0.3"]
    with pytest.raises(ScopeError):
        limits(excluded=["10.0.0.0/30"]).rules("10.0.0.0/29", ["10.0.0.4/30"])


def test_the_dates_only_stop_a_scan_once_they_are_past_everywhere() -> None:
    engagement = limits(starts=date(2026, 5, 10), ends=date(2026, 5, 12))
    at = {
        datetime(2026, 5, 9, 9, 59, tzinfo=UTC): Window.BEFORE,
        datetime(2026, 5, 9, 10, 0, tzinfo=UTC): Window.OPEN,
        datetime(2026, 5, 13, 11, 59, tzinfo=UTC): Window.OPEN,
        datetime(2026, 5, 13, 12, 0, tzinfo=UTC): Window.AFTER,
    }
    assert {when: engagement.window(when) for when in at} == at


# -- details ------------------------------------------------------------------------------


def test_an_engagement_is_recorded_changed_and_logged(api) -> None:
    made = api.post(
        "/operations", name="Acme", client="Acme Ltd", reference="PO-1", starts_on="2026-01-01", ends_on="2026-02-01",
        rules_of_engagement="Not at night", notes="Call Kim first", included_ranges=["10.0.0.0/8", "10.0.0.0/8"],
        excluded_ranges=["10.0.0.1"],
    )  # fmt: skip
    assert made["included_ranges"] == ["10.0.0.0/8"] and made["excluded_ranges"] == ["10.0.0.1/32"]
    acme = Api.__new__(Api)
    acme.client, acme.operation = api.client, made["id"]
    changed = engage(acme, client="", notes="Kim is away", included_ranges=["10.0.0.0/8"])
    assert changed["client"] is None and changed["rules_of_engagement"] == "Not at night"
    [event] = acme.events("engagement_updated")
    assert event["payload"]["changes"] == {"client": None, "notes": "Kim is away"}
    assert event["payload"]["previous"] == {"client": "Acme Ltd", "notes": "Call Kim first"}


@pytest.mark.parametrize(
    "details",
    [
        {"starts_on": "2026-02-01", "ends_on": "2026-01-01"},
        {"included_ranges": ["10.0.0.5/24"]},
        {"excluded_ranges": ["example.com"]},
        {"excluded_ranges": ["::ffff:10.0.0.0/104"]},
        {"included_ranges": ["10.0.0.0/8"] * 257},
        {"starts_on": "tomorrow"},
    ],
)
def test_details_that_make_no_sense_are_refused(api, details) -> None:
    engage(api, 422, **details)
    assert api.events("engagement_updated") == []


def test_the_end_cannot_be_moved_before_a_start_recorded_earlier(api) -> None:
    engage(api, starts_on="2026-05-01")
    engage(api, 422, ends_on="2026-04-01")


# -- enforced by the server -----------------------------------------------------------------


def test_a_range_outside_or_excluded_is_not_accepted_for_scanning(api) -> None:
    engage(api, included_ranges=["10.0.0.0/24"], excluded_ranges=["10.0.0.128/25"])
    refused = {
        "192.168.1.0/28": "outside the ranges",
        "10.0.0.0/23": "Only part of",
        "10.0.0.128/28": "excluded from this engagement",
    }
    for cidr, message in refused.items():
        answer = api.post("/discovery/scopes", 422, operation_id=api.operation, cidr=cidr, authorised=True)
        assert message in str(answer["detail"]), answer
        checked = api.client.get(f"{API}/operations/{api.operation}/scope/check", params={"cidr": cidr}).json()
        # What the page warns of beforehand is what the server then does.
        assert not checked["allowed"] and message in checked["detail"]
    assert api.get("/discovery/scopes") == []
    scope(api, "10.0.0.0/28")


def test_excluded_addresses_are_never_contacted(api, answers) -> None:  # noqa: F811
    engage(api, excluded_ranges=["10.0.0.2/32", "10.0.0.4/30"])
    created = scope(api, "10.0.0.0/29", exclusions=["10.0.0.1"])
    job = scan(api, created["id"], ports=[22], connections_per_second=500)
    assert job["status"] == "completed"
    assert set(answers["contacted"]) == {"10.0.0.3"}
    # What was left out, and why, stays with the scan.
    assert set(job["settings"]["exclusions"]) == {"10.0.0.1/32", "10.0.0.2/32", "10.0.0.4/30"}


def test_a_range_accepted_earlier_is_not_scanned_once_it_is_outside(api, answers) -> None:  # noqa: F811
    created = scope(api, "10.0.0.0/29")
    engage(api, included_ranges=["10.9.0.0/16"])
    scan(api, created["id"], 422)
    engage(api, included_ranges=[], excluded_ranges=["10.0.0.0/16"])
    scan(api, created["id"], 422)
    assert answers["contacted"] == []
    report = api.client.get(f"{API}/operations/{api.operation}/scope").json()
    assert report["scan_ranges"] == [{"id": created["id"], "standing": "excluded"}]


@pytest.mark.parametrize(
    "dates", [{"ends_on": "2020-01-01"}, {"starts_on": str(date.today() + timedelta(days=5))}], ids=["over", "early"]
)
def test_nothing_is_scanned_outside_the_dates(api, answers, dates) -> None:  # noqa: F811
    created = scope(api, "10.0.0.0/29")
    engage(api, **dates)
    assert "engagement" in str(scan(api, created["id"], 422)["detail"])
    assert answers["contacted"] == []


def test_an_exclusion_added_during_a_scan_ends_it(api, session_factory, monkeypatch) -> None:
    created = scope(api, "10.0.0.0/24")
    monkeypatch.setattr(jobs, "_CHECK_SECONDS", 0.01)
    contacted = []

    async def answer_and_exclude(address: str, _port: int, _timeout: float) -> str:
        contacted.append(address)
        with session_factory() as session:
            session.get(Operation, api.operation).excluded_ranges = ["10.0.0.128/25"]
            session.commit()
        await asyncio.sleep(0.05)
        return "open"

    monkeypatch.setattr(probe, "connect", answer_and_exclude)
    job = scan(api, created["id"], ports=[22], concurrency=1)
    assert job["status"] == "stopped" and "Nothing was recorded" in job["error"]
    assert len(contacted) < 20 and api.get("/hosts") == []


def test_records_outside_the_engagement_are_pointed_out_not_hidden(api) -> None:
    engage(api, included_ranges=["10.0.0.0/8"], excluded_ranges=["10.0.0.9/32"])
    network = api.network("10.0.0.0/24")
    far = api.network("192.168.0.0/24")
    fine = api.host("fine", ip_address="10.0.0.5", network_id=network)
    barred = api.host("barred", ip_address="10.0.0.9", network_id=network)
    outside = api.host("outside", ip_address="192.168.0.7", network_id=far)
    report = api.client.get(f"{API}/operations/{api.operation}/scope").json()
    standing = {item["id"]: item["standing"] for kind in ("hosts", "networks") for item in report[kind]}
    assert standing[barred] == "excluded" and standing[outside] == standing[far] == "outside"
    assert fine not in standing
    assert len(api.get("/hosts")) == 3
