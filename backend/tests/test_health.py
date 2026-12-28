"""The one real behaviour Phase 1 can honestly claim: the application
boots, reads configuration, and the health endpoint responds. Everything
else in this phase is scaffold, not functionality."""


def test_health_endpoint_returns_ok(client) -> None:
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "rhyftwalker-backend"}
