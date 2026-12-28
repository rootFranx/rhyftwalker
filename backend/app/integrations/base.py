"""What every adapter shares: settings, secrets, HTTP and one kind of error."""
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import httpx

from app.ingest.records import Snapshot, Source

#: File names only. No separators and no leading dot, so no path can escape.
FILE_NAME = r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}$"
REQUEST_TIMEOUT_SECONDS = 5.0


class AdapterError(Exception):
    """The tool could not be read. The message is shown to the operator."""


@dataclass(frozen=True)
class AdapterContext:
    integration_id: uuid.UUID
    source: Source
    #: The recorded host the tool's proxy or server runs on.
    host_id: uuid.UUID
    config: dict[str, Any]
    files: Path
    transport: Optional[httpx.BaseTransport] = None

    def client(self) -> httpx.Client:
        # Redirects are not followed: credentials go to the address configured, only.
        return httpx.Client(
            base_url=self.config["url"].rstrip("/"),
            timeout=REQUEST_TIMEOUT_SECONDS,
            verify=self.config.get("verify_tls", True),
            follow_redirects=False,
            trust_env=False,
            transport=self.transport,
        )

    def file(self, name: str) -> Path:
        if not re.fullmatch(FILE_NAME, name):
            raise AdapterError(f"“{name}” is not a plain file name")
        path = self.files / name
        if not path.is_file():
            raise AdapterError(f"There is no file “{name}” in the integrations folder")
        # A link inside the folder must not lead out of it.
        if not path.resolve().is_relative_to(self.files.resolve()):
            raise AdapterError(f"“{name}” points outside the integrations folder")
        return path


@dataclass
class AdapterResult:
    snapshot: Snapshot
    tool_version: Optional[str] = None
    warnings: list[str] = field(default_factory=list)


def request(client: httpx.Client, method: str, path: str, **options: Any) -> httpx.Response:
    try:
        return client.request(method, path, **options)
    except httpx.TimeoutException as error:
        raise AdapterError(f"{client.base_url} did not answer within {REQUEST_TIMEOUT_SECONDS:g} seconds") from error
    except httpx.HTTPError as error:
        reason = str(error)
        if "CERTIFICATE_VERIFY_FAILED" in reason:
            raise AdapterError(
                f"The certificate of {client.base_url} is not trusted. "
                "For a self-signed one, turn off certificate checking for this integration."
            ) from error
        raise AdapterError(f"Cannot reach {client.base_url}: {reason or type(error).__name__}") from error
