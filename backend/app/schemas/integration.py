import uuid
from datetime import datetime
from typing import Annotated, Any, Optional
from urllib.parse import urlsplit

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.integrations.base import FILE_NAME
from app.models.integration import IntegrationKind, IntegrationStatus


def _plain_url(value: str) -> str:
    parts = urlsplit(value.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("Enter an address such as http://127.0.0.1:8080")
    if parts.username or parts.password:
        raise ValueError("Leave credentials out of the address")
    if parts.path not in ("", "/") or parts.query or parts.fragment:
        raise ValueError("Leave out everything after the port")
    _ = parts.port  # raises ValueError when it is not a port
    return f"{parts.scheme}://{parts.netloc}"


Url = Annotated[str, Field(max_length=255), AfterValidator(_plain_url)]
FileName = Annotated[str, Field(pattern=FILE_NAME)]


class LigoloConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: Url
    username: str = Field(min_length=1, max_length=100)
    password_file: FileName
    verify_tls: bool = True


class ChiselConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: Url
    log_file: FileName
    verify_tls: bool = True


CONFIG_SHAPES: dict[IntegrationKind, type[BaseModel]] = {
    IntegrationKind.LIGOLO: LigoloConfig,
    IntegrationKind.CHISEL: ChiselConfig,
}
Name = Annotated[str, Field(min_length=1, max_length=100)]
Interval = Annotated[int, Field(ge=5, le=3600)]


class IntegrationCreate(BaseModel):
    operation_id: uuid.UUID
    kind: IntegrationKind
    name: Name
    host_id: uuid.UUID
    config: dict[str, Any]
    interval_seconds: Interval = 15


class IntegrationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[Name] = None
    host_id: Optional[uuid.UUID] = None
    config: Optional[dict[str, Any]] = None
    interval_seconds: Optional[Interval] = None
    enabled: Optional[bool] = None


class IntegrationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    operation_id: uuid.UUID
    kind: IntegrationKind
    name: str
    host_id: uuid.UUID
    config: dict[str, Any]
    enabled: bool
    interval_seconds: int
    status: IntegrationStatus
    tool_version: Optional[str]
    consecutive_failures: int
    last_attempt_at: Optional[datetime]
    last_success_at: Optional[datetime]
    last_error: Optional[str]
    warnings: list[str]
    created_at: datetime
