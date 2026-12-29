"""Who gets in, and what a hostile web page can make the operator's browser do."""
import re
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.routing import APIRoute
from sqlalchemy import delete, select, update

from app import cli
from app.api.v1 import access as access_api
from app.core.access import SESSION_IDLE, SESSION_LIFETIME, issue
from app.core.config import Settings
from app.main import create_app
from app.models import AccessGrant, GrantKind
from tests.api import API, Api

INTERFACE = "http://127.0.0.1:4173"
OPEN = {("GET", "/api/v1/health"), ("GET", "/api/v1/health/ready"), ("POST", "/api/v1/session")}


def link(session, lifetime: timedelta = timedelta(minutes=5)) -> str:
    code, _ = issue(session, GrantKind.LINK, "link", lifetime)
    session.commit()
    return code


def sign_in(client, code: str):
    return client.post(f"{API}/session", json={"code": code})


def endpoints() -> list[tuple[str, str]]:
    """From the schema, so an endpoint added later is covered without a change here."""
    paths = create_app().openapi()["paths"]
    return sorted((method.upper(), path) for path, methods in paths.items() for method in methods)


# -- nothing without signing in ----------------------------------------------


def test_the_list_of_endpoints_is_complete() -> None:
    found = endpoints()
    assert len(found) > 45 and OPEN <= set(found)
    app = create_app()
    assert [r.path for r in app.routes if isinstance(r, APIRoute) and not r.include_in_schema] == []


@pytest.mark.parametrize("method, path", [e for e in endpoints() if e not in OPEN])
@pytest.mark.parametrize("header", [None, "Bearer wrong", "Basic d2hvOm1l", "Bearer "])
def test_every_other_endpoint_refuses_strangers(anonymous_client, method, path, header) -> None:
    path = re.sub(r"\{record_type\}", "host", path)
    path = re.sub(r"\{\w+\}", "00000000-0000-0000-0000-000000000000", path)
    headers = {"Authorization": header} if header else {}
    response = anonymous_client.request(method, path, headers=headers)
    assert response.status_code == 401, response.text
    assert response.headers["www-authenticate"] == "Bearer"


def test_a_stranger_learns_and_changes_nothing(anonymous_client, db_client, db_session) -> None:
    del db_client.headers["Authorization"]
    assert anonymous_client.post(f"{API}/operations", json={"name": "x"}).status_code == 401
    assert anonymous_client.get("/docs").status_code == 404
    assert anonymous_client.get("/openapi.json").status_code == 404
    assert set(anonymous_client.get(f"{API}/health").json()) == {"status", "service"}


# -- sessions ----------------------------------------------------------------


def test_a_link_works_once(anonymous_client, db_session) -> None:
    code = link(db_session)
    first = sign_in(anonymous_client, code)
    assert first.status_code == 201
    assert "set-cookie" not in first.headers
    assert sign_in(anonymous_client, code).status_code == 401
    headers = {"Authorization": f"Bearer {first.json()['token']}"}
    assert anonymous_client.get(f"{API}/operations", headers=headers).status_code == 200


def test_an_expired_link_and_a_session_token_are_not_links(anonymous_client, db_session) -> None:
    assert sign_in(anonymous_client, link(db_session, -timedelta(seconds=1))).status_code == 401
    token, _ = issue(db_session, GrantKind.TOKEN, "script", timedelta(days=1))
    assert sign_in(anonymous_client, token).status_code == 401
    assert sign_in(anonymous_client, "").status_code == 422


def test_a_link_is_not_a_session(anonymous_client, db_session) -> None:
    headers = {"Authorization": f"Bearer {link(db_session)}"}
    assert anonymous_client.get(f"{API}/operations", headers=headers).status_code == 401


@pytest.mark.parametrize(
    "age, unused, status",
    [
        (timedelta(days=6), SESSION_IDLE - timedelta(minutes=1), 200),
        (timedelta(days=6), SESSION_IDLE + timedelta(minutes=1), 401),
        (SESSION_LIFETIME + timedelta(seconds=1), timedelta(0), 401),
    ],
)
def test_a_session_ends_when_unused_and_at_a_fixed_age(anonymous_client, db_session, age, unused, status) -> None:
    token = sign_in(anonymous_client, link(db_session)).json()["token"]
    now = datetime.now(timezone.utc)
    db_session.execute(
        update(AccessGrant)
        .where(AccessGrant.kind == "session")
        .values(created_at=now - age, expires_at=now - age + SESSION_LIFETIME, last_used_at=now - unused)
    )
    db_session.commit()
    db_session.expire_all()
    response = anonymous_client.get(f"{API}/session", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == status


def test_a_session_never_used_after_signing_in_also_ends(anonymous_client, db_session) -> None:
    token = sign_in(anonymous_client, link(db_session)).json()["token"]
    db_session.execute(update(AccessGrant).values(created_at=datetime.now(timezone.utc) - SESSION_IDLE * 2))
    db_session.commit()
    db_session.expire_all()
    assert anonymous_client.get(f"{API}/session", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def age(session, **moved: timedelta) -> None:
    """Moves a time of the only session into the past."""
    grant = session.scalars(select(AccessGrant).where(AccessGrant.kind == "session")).one()
    for name, by in moved.items():
        setattr(grant, name, (getattr(grant, name) or grant.created_at) - by)
    session.commit()


def test_refreshing_does_not_keep_a_session_alive(anonymous_client, db_session) -> None:
    """An open page asks for news every few seconds, with or without anyone there."""
    token = sign_in(anonymous_client, link(db_session)).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    for _ in range(2):
        age(db_session, created_at=SESSION_IDLE / 2 - timedelta(minutes=1))
        for path in ("/operations", "/session"):
            assert anonymous_client.get(f"{API}{path}", headers=headers).status_code == 200
    age(db_session, created_at=timedelta(minutes=3))
    assert anonymous_client.get(f"{API}/operations", headers=headers).status_code == 401
    # Too late to say someone is there.
    assert anonymous_client.post(f"{API}/session/activity", headers=headers).status_code == 401


def test_using_the_browser_keeps_a_session_alive_but_not_past_its_age(anonymous_client, db_session) -> None:
    created = sign_in(anonymous_client, link(db_session)).json()
    headers = {"Authorization": f"Bearer {created['token']}"}
    nearly = SESSION_IDLE - timedelta(minutes=1)
    for _ in range(3):
        assert anonymous_client.post(f"{API}/session/activity", headers=headers).status_code == 204
        age(db_session, last_used_at=nearly)
        assert anonymous_client.get(f"{API}/operations", headers=headers).status_code == 200
    assert anonymous_client.get(f"{API}/session", headers=headers).json()["expires_at"] == created["expires_at"]
    assert anonymous_client.post(f"{API}/session/activity", headers=headers).status_code == 204
    age(db_session, expires_at=SESSION_LIFETIME)
    assert anonymous_client.post(f"{API}/session/activity", headers=headers).status_code == 401
    assert anonymous_client.get(f"{API}/operations", headers=headers).status_code == 401


def test_a_token_is_not_ended_by_disuse(anonymous_client, db_session) -> None:
    token, grant = issue(db_session, GrantKind.TOKEN, "script", timedelta(days=30))
    grant.created_at -= timedelta(days=20)
    db_session.commit()
    headers = {"Authorization": f"Bearer {token}"}
    assert anonymous_client.get(f"{API}/operations", headers=headers).status_code == 200
    db_session.expire_all()
    assert grant.last_used_at is not None


def test_browsers_are_never_sent_to_a_name_that_can_lead_elsewhere() -> None:
    settings = Settings(_env_file=None)
    assert settings.public_url == INTERFACE and settings.cors_origins == [INTERFACE]


@pytest.mark.parametrize("name", ["", "   ", "x" * 101, "two\nlines"])
def test_a_token_name_that_does_not_fit_is_refused_clearly(name, capsys) -> None:
    with pytest.raises(SystemExit) as stopped:
        cli.main(["token", name])
    assert stopped.value.code == 2
    assert "use 1 to 100 printable characters" in capsys.readouterr().err


def test_signing_out_ends_the_session(db_client) -> None:
    assert db_client.get(f"{API}/session").json()["kind"] == "session"
    assert db_client.delete(f"{API}/session").status_code == 204
    assert db_client.get(f"{API}/session").status_code == 401


def test_only_hashes_are_stored(anonymous_client, db_session) -> None:
    code = link(db_session)
    token = sign_in(anonymous_client, code).json()["token"]
    for grant in db_session.scalars(select(AccessGrant)):
        stored = " ".join(str(getattr(grant, c.key)) for c in AccessGrant.__mapper__.column_attrs)
        assert code not in stored and token not in stored


def test_the_log_says_who_acted(db_client, db_session) -> None:
    api = Api(db_client)
    api.host("by hand")
    token, _ = issue(db_session, GrantKind.TOKEN, "import script", timedelta(days=1))
    db_session.commit()
    db_client.headers["Authorization"] = f"Bearer {token}"
    api.host("by script")
    assert [e["actor"] for e in api.events("host_added")] == ["operator", "token: import script"]


# -- what a browser can be made to send ---------------------------------------


@pytest.mark.parametrize(
    "host",
    [
        "attacker.example", "attacker.example:18080", "localhost.attacker.example", "127.0.0.1.nip.io",
        "localhost@attacker.example", "localhost:80@attacker.example", "attacker.example#localhost", "169.254.1.1",
        "0.0.0.0", "", "localhost:notaport", "localhost/", "[::ffff:127.0.0.1]",
    ],
)  # fmt: skip
def test_other_host_names_are_refused_even_with_a_session(db_client, host) -> None:
    """DNS rebinding: the page's own name, pointed at this machine."""
    for path in ("/health", "/operations", "/session"):
        assert db_client.get(f"{API}{path}", headers={"Host": host}).status_code == 421


@pytest.mark.parametrize("host", ["localhost", "LOCALHOST:18080", "127.0.0.1:18080"])
def test_its_own_names_are_accepted(db_client, host) -> None:
    assert db_client.get(f"{API}/operations", headers={"Host": host}).status_code == 200


def test_two_host_headers_are_refused(db_client) -> None:
    headers = [("Host", "localhost"), ("Host", "attacker.example")]
    assert db_client.get(f"{API}/health", headers=headers).status_code == 421


@pytest.mark.parametrize(
    "origin",
    [
        "https://attacker.example", "null", "http://localhost", "http://localhost:8080", "https://127.0.0.1:4173",
        "http://localhost:4173", "http://[::1]:4173", "http://127.0.0.1:8080",
        "http://localhost:4173.attacker.example", "http://attacker.example:4173", "http://localhost:5173", "",
    ],
)  # fmt: skip
def test_other_origins_are_refused_even_with_a_session(db_client, origin) -> None:
    """Includes other ports on localhost, where a forwarded target may be answering."""
    for method, path in (("GET", "/operations"), ("POST", "/operations"), ("OPTIONS", "/operations"), ("POST", "/session")):
        response = db_client.request(method, f"{API}{path}", headers={"Origin": origin})
        assert response.status_code == 403, (method, path)
        assert "access-control-allow-origin" not in response.headers
    assert db_client.get(f"{API}/operations").json() == []


@pytest.mark.parametrize("site", ["cross-site", "same-site", "something-new"])
def test_a_request_another_page_makes_without_an_origin_is_refused(db_client, site) -> None:
    """Images, scripts, links and navigations carry no Origin."""
    assert db_client.get(f"{API}/operations", headers={"Sec-Fetch-Site": site}).status_code == 403


@pytest.mark.parametrize("kind", [None, "text/plain", "text/plain; application/json", "application/x-www-form-urlencoded", "multipart/form-data"])
def test_bodies_a_browser_sends_without_asking_are_refused(db_client, kind) -> None:
    """These need no preflight, so CORS alone does not stop them."""
    headers = {"Content-Type": kind} if kind else {}
    response = db_client.post(f"{API}/operations", content=b'{"name": "forged"}', headers=headers)
    assert response.status_code == 415
    assert db_client.get(f"{API}/operations").json() == []


def test_a_forged_request_has_nothing_to_ride_on(db_client) -> None:
    """The browser holds no cookie, so a request it is tricked into sending is a stranger's."""
    db_client.post(f"{API}/operations", json={"name": "real"})
    assert not db_client.cookies
    del db_client.headers["Authorization"]
    forged = {"Origin": INTERFACE}
    assert db_client.post(f"{API}/operations", json={"name": "forged"}, headers=forged).status_code == 401


def test_the_interface_is_let_in(db_client) -> None:
    preflight = db_client.options(
        f"{API}/operations",
        headers={
            "Origin": INTERFACE,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
            "Sec-Fetch-Site": "same-site",
        },
    )
    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-origin"] == INTERFACE
    assert "access-control-allow-credentials" not in preflight.headers
    refused = db_client.options(
        f"{API}/operations", headers={"Origin": INTERFACE, "Access-Control-Request-Method": "PUT"}
    )
    assert refused.status_code == 400
    sent = db_client.post(f"{API}/operations", json={"name": "ok"}, headers={"Origin": INTERFACE, "Sec-Fetch-Site": "same-site"})
    assert sent.status_code == 201


def test_oversized_and_unmeasured_bodies_are_refused(db_client) -> None:
    json_type = {"Content-Type": "application/json"}
    big = {**json_type, "Content-Length": str(11 * 1024 * 1024)}
    assert db_client.post(f"{API}/operations", content=b"{}", headers=big).status_code == 413
    assert db_client.post(f"{API}/operations", content=iter([b"{}"]), headers=json_type).status_code == 411


@pytest.mark.parametrize("path, headers", [("/health", {}), ("/operations", {}), ("/health", {"Host": "x"})])
def test_every_answer_carries_the_protective_headers(anonymous_client, path, headers) -> None:
    answer = anonymous_client.get(f"{API}{path}", headers=headers).headers
    assert answer["x-frame-options"] == "DENY" and answer["x-content-type-options"] == "nosniff"
    assert answer["cache-control"] == "no-store" and answer["cross-origin-resource-policy"] == "same-origin"
    assert answer["content-security-policy"] == "default-src 'none'; frame-ancestors 'none'"
    assert "server" not in answer


def test_signing_out_while_activity_is_reported_is_not_an_error(anonymous_client, db_session, monkeypatch) -> None:
    """The browser sends both at once: the click on Sign out is activity too."""
    token = sign_in(anonymous_client, link(db_session)).json()["token"]
    note = access_api.note_activity

    def after_the_sign_out(session, grant) -> None:
        session.execute(delete(AccessGrant))
        note(session, grant)

    monkeypatch.setattr(access_api, "note_activity", after_the_sign_out)
    headers = {"Authorization": f"Bearer {token}"}
    assert anonymous_client.post(f"{API}/session/activity", headers=headers).status_code == 204
    assert anonymous_client.post(f"{API}/session/activity", headers=headers).status_code == 401
