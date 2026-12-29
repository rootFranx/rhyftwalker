"""Exports and the report: that they say what is recorded, how it is known, and nothing that was to stay out."""
import csv
import io
import json
import re
import uuid
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from types import SimpleNamespace
from xml.etree import ElementTree

import pytest
from sqlalchemy import func, select

from app.alerts.service import evaluate
from app.ingest.reconcile import reconcile
from app.ingest.records import ObservedHost, ObservedInterface, Snapshot, Source
from app.models import Event, Integration, IntegrationKind, SourceKind, Tunnel, TunnelState
from app.models.event import EventSource
from app.reporting.export import TABLES
from app.reporting.leave_out import LeaveOut
from app.services.tunnel_state_service import apply_tunnel_state_report
from tests.api import API, Api

MAC = "00:50:56:ab:cd:ef"


@pytest.fixture
def api(db_client):
    return Api(db_client)


def scan(session, api, network, *addresses, open_ports=(22, 443), name="scan of 10.0.0.0/24", at=None, mac=None, hostname=None):
    """What a scan or collection of these addresses would have left behind."""
    reconcile(
        session, uuid.UUID(api.operation),
        Snapshot(
            source=Source(SourceKind.DISCOVERY, f"scope:{name}", name), observed_at=at or datetime.now(timezone.utc),
            hosts=[ObservedHost(key=a, observed_name=a, hostname=hostname, details={"open_ports": list(open_ports), "refused_ports": [23]}) for a in addresses],
            interfaces=[ObservedInterface(host_key=a, address=a, network_id=uuid.UUID(network), mac=mac) for a in addresses],
        ),
    )  # fmt: skip


@pytest.fixture
def lab(api, db_session):
    """operator -t1-> pivot, which is on a LAN with a scanned server, and a tunnel in doubt beside it."""
    api.client.patch(
        f"{API}/operations/{api.operation}",
        json={"client": "Acme Secret Corp", "reference": "ACME-7", "description": "Quiet work", "rules_of_engagement": "Not on Sundays", "included_ranges": ["10.0.0.0/16"]},
    )
    lan = api.network("10.0.0.0/24", label="Servers", is_target_scope=True)
    operator = api.host("kali", primary_role="operator")
    pivot = api.host("jump", primary_role="pivot", ip_address="10.0.0.5", network_id=lan)
    vault = api.host("vault", primary_role="target", is_important=True, ip_address="10.0.0.9", network_id=lan)
    island = api.host("island", primary_role="target", is_important=True, ip_address="172.16.0.9")
    t1 = api.tunnel(operator, pivot, listener_port=1080, listener_protocol="tcp")
    t2 = api.tunnel(pivot, vault)
    api.patch(f"/tunnels/{t1}/state", state="connected", reporter="lead.person")
    api.post("/dependencies", dependent_tunnel_id=t2, depends_on_tunnel_id=t1, dependency_type="routing")
    api.post("/notes", entity_type="host", entity_id=vault, body="Backups run at 02:00 <b>daily</b>")
    scan(db_session, api, lan, "10.0.0.20", mac=MAC)
    return SimpleNamespace(lan=lan, operator=operator, pivot=pivot, vault=vault, island=island, t1=t1, t2=t2)


def fetch(api, path, *leave, status=200):
    response = api.client.get(f"{API}/operations/{api.operation}{path}", params=[("leave_out", item) for item in leave])
    assert response.status_code == status, response.text
    return response


def rows(api, table, *leave):
    return list(csv.DictReader(io.StringIO(fetch(api, f"/export/{table}.csv", *leave).text.removeprefix("\ufeff"))))


class Text(HTMLParser):
    """What a reader sees, by section, and every tag there is."""

    def __init__(self, page: str) -> None:
        super().__init__()
        self.sections: dict[str, str] = {}
        self.tags: list[tuple[str, dict[str, str | None]]] = []
        self.here, self.quiet = "", False
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
        if tag in ("section", "header"):
            self.here = dict(attrs).get("id") or tag
        self.quiet = tag in ("style", "title")

    def handle_endtag(self, tag):
        self.quiet = False

    def handle_data(self, data):
        if not self.quiet:
            self.sections[self.here] = self.sections.get(self.here, "") + data


def tunnel_row(api, name):
    """Its row in the table of tunnels, without markup. The order of tunnels made at one moment is not fixed."""
    table = fetch(api, "/report").text.split("<h3>Tunnels</h3>")[1].split("</table>")[0]
    return next(re.sub(r"<[^>]+>", " ", row) for row in table.split("<tr>") if name in row)


def report(api, *leave):
    return Text(fetch(api, "/report", *leave).text)


# -- json ------------------------------------------------------------------


def test_json_holds_every_record_with_ids_that_match(api, lab):
    data = fetch(api, "/export").json()
    assert (data["format"], data["format_version"]) == ("rhyftwalker-export", 1)
    assert data["made_at"] and data["left_out"] == []
    assert data["counts"] == {name: len(data[name]) for name in data["counts"]}
    for name, path in (("hosts", "/hosts"), ("networks", "/networks"), ("interfaces", "/network-interfaces"), ("tunnels", "/tunnels"), ("dependencies", "/dependencies"), ("notes", "/notes"), ("observations", "/observations")):
        assert data[name] == api.get(path), name
    hosts, networks, tunnels = ({item["id"] for item in data[name]} for name in ("hosts", "networks", "tunnels"))
    assert all(i["host_id"] in hosts and i["network_id"] in {*networks, None} for i in data["interfaces"])
    assert all(t["source_host_id"] in hosts and t["target_host_id"] in {*hosts, None} for t in data["tunnels"])
    assert all({d["dependent_tunnel_id"], d["depends_on_tunnel_id"]} <= tunnels for d in data["dependencies"])


def test_the_log_is_exported_whole_and_in_order(api, lab, db_session):
    data = fetch(api, "/export").json()
    ids = [event["id"] for event in data["events"]]
    assert ids == sorted(ids) and ids[-1] == data["latest_event_id"]
    assert len(ids) == db_session.scalar(select(func.count()).select_from(Event).where(Event.operation_id == uuid.UUID(api.operation)))


def test_nothing_in_an_export_points_at_a_rejected_record(api, lab, db_session):
    host = next(h["id"] for h in api.get("/hosts") if h["observed_name"] == "10.0.0.20")
    api.post("/notes", entity_type="host", entity_id=host, body="noise")
    api.review("reject", "host", host)
    data = fetch(api, "/export").json()
    assert host not in json.dumps({name: data[name] for name in ("hosts", "interfaces", "observations", "notes")})
    # The host and its interface.
    assert data["rejected_records"] == 2


def test_how_a_tool_is_reached_is_never_exported(api, lab, db_session):
    db_session.add(
        Integration(
            operation_id=uuid.UUID(api.operation), kind=IntegrationKind.LIGOLO, name="proxy", host_id=uuid.UUID(lab.operator),
            config={"url": "http://192.0.2.77:8080", "username": "admin", "password_file": "ligolo.secret"},
            last_error="could not reach http://192.0.2.77:8080", warnings=["192.0.2.77 is odd"],
        )
    )  # fmt: skip
    db_session.add(
        Event(
            operation_id=uuid.UUID(api.operation), event_type="integration_failed", source=EventSource.SYSTEM,
            payload={"name": "proxy", "error": "no answer from 192.0.2.77"}, occurred_at=datetime.now(timezone.utc),
        )
    )  # fmt: skip
    db_session.flush()
    everything = [fetch(api, "/export").text, fetch(api, "/report").text, *(fetch(api, f"/export/{t}.csv").text for t in TABLES)]
    for text in everything:
        assert "192.0.2.77" not in text and "ligolo.secret" not in text
    assert fetch(api, "/export").json()["tools"][0]["name"] == "proxy"


# -- leaving things out ------------------------------------------------------

SECRETS = {
    "client": ["Acme Secret Corp", "ACME-7", "Quiet work", "Not on Sundays"],
    "notes": ["Backups run at 02:00"],
    "people": ["lead.person"],
    "mac": [MAC],
    "evidence": ["refused_ports"],
    "events": ["tunnel_state_reported"],
}


@pytest.mark.parametrize("what", [item.value for item in LeaveOut])
def test_what_is_left_out_is_nowhere(api, lab, what):
    full = fetch(api, "/export").text
    assert all(secret in full for secret in SECRETS[what])
    tables = [t for t in TABLES if t not in ({"notes": "notes", "evidence": "ports", "events": "events"}.get(what),)]
    texts = [fetch(api, "/export", what).text, fetch(api, "/report", what).text, *(fetch(api, f"/export/{t}.csv", what).text for t in tables)]
    for text in texts:
        for secret in SECRETS[what]:
            assert secret not in text
    assert json.loads(texts[0])["left_out"] == [what]
    assert "Left out on request" in report(api, what).sections["header"]


def test_everything_can_be_left_out_at_once(api, lab):
    every = [item.value for item in LeaveOut]
    text = fetch(api, "/export", *every).text + fetch(api, "/report", *every).text
    assert not [secret for secrets in SECRETS.values() for secret in secrets if secret in text]
    assert "10.0.0.9" in text


def test_a_mac_address_is_also_removed_from_old_values_and_free_text(api, lab):
    api.post("/notes", entity_type="host", entity_id=lab.vault, body=f"Its card is {MAC.upper()}")
    api.post("/notes", entity_type="host", entity_id=lab.vault, body="or 00-50-56-AB-CD-EF")
    api.post("/notes", entity_type="host", entity_id=lab.vault, body="The switch prints 0050.56AB.cdef. Build 1.2024.1001.2000 stays")
    text = (fetch(api, "/export", "mac").text + fetch(api, "/report", "mac").text + fetch(api, "/export/notes.csv", "mac").text).lower()
    assert MAC not in text and "00-50-56-ab-cd-ef" not in text and "0050.56ab.cdef" not in text
    assert "1.2024.1001.2000" in text
    assert "its card is [left out]" in text


def test_leaving_out_the_client_keeps_the_notes_of_operators(api, lab):
    data = fetch(api, "/export", "client").json()
    assert data["notes"] == api.get("/notes")
    assert "notes" not in data["operation"]


def test_every_list_that_is_counted_is_there(api, lab):
    for what in LeaveOut:
        data = fetch(api, "/export", what.value).json()
        assert data["counts"] == {name: len(data[name]) for name in data["counts"]}, what


def test_what_sources_disagree_on_is_left_out_with_the_evidence(api, lab, db_session):
    host = api.host("mail", ip_address="10.0.0.30", network_id=lab.lan)
    scan(db_session, api, lab.lan, "10.0.0.30", hostname="other-name")
    evaluate(db_session, uuid.UUID(api.operation))
    assert any(alert["subject_id"] == host and alert["kind"] == "conflict" for alert in fetch(api, "/export").json()["alerts"])
    assert "other-name" in fetch(api, "/export").text
    assert "other-name" not in fetch(api, "/export", "evidence").text + fetch(api, "/report", "evidence").text


def test_a_field_left_out_is_absent_and_not_blank(api, lab):
    assert "mac_address" in rows(api, "interfaces")[0]
    assert "mac_address" not in rows(api, "interfaces", "mac")[0]
    assert all("mac_address" not in item for item in fetch(api, "/export", "mac").json()["interfaces"])
    assert "author" not in rows(api, "notes", "people")[0]


def test_a_table_that_is_left_out_is_refused_and_so_is_an_unknown_one(api, lab):
    fetch(api, "/export/notes.csv", "notes", status=422)
    fetch(api, "/export/secrets.csv", status=422)
    fetch(api, "/export", "everything", status=422)


# -- csv -----------------------------------------------------------------------


def test_every_table_agrees_with_the_json(api, lab):
    data = fetch(api, "/export").json()
    for table in TABLES:
        found = rows(api, table)
        if table != "ports":
            assert [row["id"] for row in found] == [str(i["id"]) for i in data["routing_entries" if table == "routes" else table]], table
    tunnel = next(row for row in rows(api, "tunnels") if row["id"] == lab.t1)
    assert (tunnel["name"], tunnel["kind"], tunnel["state"]) == ("kali → jump", "manual socks :1080/tcp", "connected")
    assert [(r["port"], r["answer"]) for r in rows(api, "ports")] == [("22", "open"), ("443", "open"), ("23", "refused")]
    assert next(row for row in rows(api, "networks"))["hosts"] == "3"


@pytest.mark.parametrize("name", ["=HYPERLINK(1)", "+1", "-1", "@SUM(A1)", " =1"])
def test_a_name_that_looks_like_a_formula_stays_text(api, name, db_session):
    network = api.network("10.0.0.0/24")
    scan(db_session, api, network, "10.0.0.7", hostname=name)
    row = rows(api, "hosts")[0]
    assert row["name"].startswith("'") and row["name"].endswith(name.strip())


def test_an_empty_operation_still_has_headers_and_a_report(api):
    for table in ("hosts", "tunnels", "ports", "notes"):
        text = fetch(api, f"/export/{table}.csv").text
        assert text.startswith("\ufeff") and len(text.splitlines()) == 1
    page = report(api)
    assert "Nothing is recorded yet" in page.sections["summary"]
    assert "No infrastructure is recorded" in page.sections["topology"]


# -- report ----------------------------------------------------------------------


def test_the_report_has_every_section(api, lab):
    page = report(api)
    assert list(page.sections)[-9:] == ["scope", "summary", "topology", "infrastructure", "routes", "failure", "findings", "timeline", "limits"]
    assert all(page.sections[name].strip() for name in page.sections if name)
    assert "Acme Secret Corp" in page.sections["header"]
    assert "Not on Sundays" in page.sections["scope"]


def test_the_report_needs_and_runs_nothing(api, lab):
    page = report(api)
    assert {tag for tag, _ in page.tags}.isdisjoint({"script", "link", "img", "iframe", "object", "form", "base"})
    for _, attrs in page.tags:
        assert not any(name.startswith("on") for name in attrs)
        assert (attrs.get("href") or "#").startswith("#")
    assert "url(" not in fetch(api, "/report").text
    assert fetch(api, "/report").headers["content-disposition"].startswith("attachment")


def test_nothing_recorded_becomes_markup(api):
    bad = '"><script>alert(1)</script><img src=x onerror=alert(1)>'
    network = api.network("10.0.0.0/24", label=bad)
    host = api.host(bad[:200], primary_role="operator", ip_address="10.0.0.1", network_id=network)
    api.post("/notes", entity_type="host", entity_id=host, body=bad)
    api.client.patch(f"{API}/operations/{api.operation}", json={"name": bad, "client": bad})
    page = report(api)
    assert {"script", "img"}.isdisjoint({tag for tag, _ in page.tags})
    assert bad in page.sections["infrastructure"]


def test_each_statement_says_how_it_is_known(api, lab):
    page = report(api)
    table = page.sections["infrastructure"]
    assert "observed, not reviewed" in table
    by_name = {name: fetch(api, "/report").text.split(f"<strong>{name}</strong>")[1].split("</tr>")[0] for name in ("vault", "10.0.0.20")}
    assert "entered by hand" in by_name["vault"] and "observed" not in by_name["vault"]
    assert "observed, not reviewed" in by_name["10.0.0.20"] and "entered by hand" not in by_name["10.0.0.20"]
    # Said by an operator, so not observed, and the one nobody reported is not verified.
    assert "not verified" not in tunnel_row(api, "kali → jump") and "observed" not in tunnel_row(api, "kali → jump")
    assert "not verified" in tunnel_row(api, "jump → vault")
    assert "inferred" in page.sections["routes"] and "inferred" in page.sections["failure"]


@pytest.mark.parametrize("age,expected", [(timedelta(seconds=5), "observed "), (timedelta(hours=30), "observed, out of date")])
def test_a_state_from_a_tool_is_observed_and_grows_old(api, lab, db_session, age, expected):
    at = datetime.now(timezone.utc) - age
    tunnel = db_session.get(Tunnel, uuid.UUID(lab.t2))
    apply_tunnel_state_report(
        db_session, tunnel_id=tunnel.id, reported_state=TunnelState.CONNECTED, source=EventSource.ADAPTER, occurred_at=at, reporter="proxy"
    )
    tunnel.last_verified_at = tunnel.state_updated_at = at
    db_session.flush()
    assert expected in tunnel_row(api, "jump → vault")


def test_routes_match_what_the_routing_engine_answers(api, lab):
    page = report(api).sections["routes"]
    for host, name in ((lab.vault, "vault"), (lab.island, "island")):
        answer = api.get("/routes/trace", source=f"host:{lab.operator}", destination=f"host:{host}", count=3)["interpretations"][0]
        assert f"kali to {name}" in page and answer["summary"] in page
        for step in (answer["routes"] or [{"steps": []}])[0]["steps"]:
            assert step["summary"] in page
            assert all(item["label"] in page for item in step["evidence"])
    assert "No route" in page


def test_failures_match_what_the_api_answers(api, lab):
    page = report(api).sections["failure"]
    assert re.search(r"T\d jump → vault", page) and re.search(r"T\d kali → jump", page)
    assert "Losing one of these cuts kali off" in page


def test_issues_and_conflicts_are_listed_and_the_recorded_value_stands(api, lab, db_session):
    host = api.host("mail", ip_address="10.0.0.30", network_id=lab.lan)
    scan(db_session, api, lab.lan, "10.0.0.30", hostname="other-name")
    assert [o["conflicts"]["hostname"]["reported"] for o in api.get("/observations", entity_id=host)] == ["other-name"]
    page = report(api)
    findings = page.sections["findings"]
    assert "mailhostnamemailother-name" in findings
    assert "other-name" not in page.sections["infrastructure"]
    assert "reported by a source" in findings


def test_the_timeline_tells_changes_of_state_once(api, lab, db_session):
    for minutes in range(3):
        at = datetime.now(timezone.utc) + timedelta(seconds=minutes)
        apply_tunnel_state_report(
            db_session, tunnel_id=uuid.UUID(lab.t1), reported_state=TunnelState.DISCONNECTED, source=EventSource.ADAPTER, occurred_at=at, reporter="proxy"
        )
    told = report(api).sections["timeline"]
    assert told.count("reported disconnected") == 1
    assert "4 hosts recorded by hand that day" in told


def test_limits_say_what_was_not_checked(api, lab):
    said = report(api).sections["limits"]
    assert "sends nothing to test a route" in said
    assert "No network scan was completed" in said
    assert "1 is not known" in said


def test_the_drawing_shows_every_host_and_tunnel(api, lab):
    text = fetch(api, "/report").text
    svg = ElementTree.fromstring(re.search(r'<svg[^>]*class="drawing".*?</svg>', text, re.S).group())
    names = " ".join(svg.itertext())
    assert all(name in names for name in ("kali", "jump", "vault", "island", "10.0.0.20", "Servers", "T1", "T2"))
    states = [e.get("class") for e in svg.iter() if (e.get("class") or "").startswith("tunnel")]
    assert sorted(states) == ["tunnel connected", "tunnel unknown"]


def test_a_large_network_is_counted_and_not_drawn_whole(api, db_session):
    network = api.network("10.0.0.0/22")
    api.host("kali", primary_role="operator", ip_address="10.0.0.1", network_id=network)
    scan(db_session, api, network, *(f"10.0.{n // 200 + 1}.{n % 200 + 1}" for n in range(300)))
    page = report(api)
    assert "289 hosts without a tunnel are only counted" in page.sections["topology"]
    assert "10.0.2.100" in page.sections["infrastructure"]


def test_reading_changes_nothing_and_works_on_an_archived_operation(api, lab, db_session):
    api.set_status("archived")
    before = len(api.events())
    fetch(api, "/export"), fetch(api, "/report"), rows(api, "hosts")
    assert len(api.events()) == before


def test_another_operation_stays_out_of_it(api, lab):
    other = Api(api.client)
    other.host("not-yours")
    assert "not-yours" not in fetch(api, "/export").text + fetch(api, "/report").text


@pytest.mark.parametrize("path", ["/export", "/export/hosts.csv", "/report"])
def test_an_unknown_operation_is_not_found(api, path):
    assert api.client.get(f"{API}/operations/{uuid.uuid4()}{path}").status_code == 404


def test_numbers_of_tunnels_cover_neither_each_other_nor_a_host(api):
    network = api.network("10.0.0.0/24")
    start = api.host("kali", primary_role="operator")
    hosts = [api.host(f"h{n}", ip_address=f"10.0.0.{n + 1}", network_id=network) for n in range(9)]
    for host in (hosts[0], hosts[0], hosts[0], hosts[1], hosts[2]):
        api.tunnel(start, host)
    api.post("/tunnels", operation_id=api.operation, source_host_id=hosts[0], tunnel_type="reverse_tunnel", technology="manual", listener_port=4444)
    svg = ElementTree.fromstring(re.search(r'<svg[^>]*class="drawing".*?</svg>', fetch(api, "/report").text, re.S).group())
    signs = [(float(e.get("cx")), float(e.get("cy"))) for e in svg.iter() if e.tag.endswith("circle")]
    boxes = [tuple(float(e.get(k)) for k in ("x", "y", "width", "height")) for e in svg.iter() if (e.get("class") or "").startswith("host") and e.tag.endswith("rect")]
    assert (len(signs), len(boxes)) == (6, 10)
    for n, (x, y) in enumerate(signs):
        assert all((x - a) ** 2 + (y - b) ** 2 >= 19**2 for a, b in signs[:n])
        assert not any(bx < x < bx + w and by < y < by + h for bx, by, w, h in boxes)
