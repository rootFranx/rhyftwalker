"""Shorthand for driving the API in tests."""
from typing import Any

API = "/api/v1"


class Api:
    def __init__(self, client: Any) -> None:
        self.client = client
        self.operation = self.post("/operations", name="Op")["id"]

    def post(self, path: str, status: int | None = None, **body: Any) -> Any:
        response = self.client.post(f"{API}{path}", json=body)
        if status is None:
            assert response.is_success, response.text
        else:
            assert response.status_code == status, response.text
        return response.json()

    def patch(self, path: str, status: int = 200, **body: Any) -> Any:
        response = self.client.patch(f"{API}{path}", json=body)
        assert response.status_code == status, response.text
        return response.json()

    def get(self, path: str, **params: Any) -> Any:
        response = self.client.get(f"{API}{path}", params={"operation_id": self.operation, **params})
        assert response.status_code == 200, response.text
        return response.json()

    def one(self, path: str, id_: str) -> dict[str, Any]:
        return next(item for item in self.get(path, include_rejected=True) if item["id"] == id_)

    def host(self, hostname: str | None = "h", **extra: Any) -> str:
        return self.post("/hosts", operation_id=self.operation, hostname=hostname, **extra)["id"]

    def network(self, cidr: str, **extra: Any) -> str:
        return self.post("/networks", operation_id=self.operation, cidr=cidr, **extra)["id"]

    def tunnel(self, source: str, target: str | None, **extra: Any) -> str:
        body = {"tunnel_type": "socks", "technology": "manual", **extra}
        return self.post(
            "/tunnels", operation_id=self.operation, source_host_id=source, target_host_id=target, **body
        )["id"]

    def review(self, action: str, type_: str, id_: str, status: int = 200) -> Any:
        items = [{"type": type_, "id": id_}]
        return self.post("/review", status, operation_id=self.operation, action=action, items=items)

    def set_status(self, status: str) -> None:
        response = self.client.patch(f"{API}/operations/{self.operation}", json={"status": status})
        assert response.is_success, response.text

    def events(self, *types: str) -> list[dict[str, Any]]:
        """Oldest first."""
        found = reversed(self.get("/events", limit=500))
        return [e for e in found if not types or e["event_type"] in types]
