import uuid
from datetime import datetime
from typing import Annotated, Any, Literal, Optional

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.discovery.normalise import LocalReport
from app.discovery.probe import DEFAULT_PORTS
from app.models.discovery import JobKind, JobStatus

Port = Annotated[int, Field(ge=1, le=65535)]


class ScopeCreate(BaseModel):
    operation_id: uuid.UUID
    cidr: str = Field(max_length=64)
    exclusions: list[str] = Field(default_factory=list, max_length=256)
    #: Leave out to record a new network for this range.
    network_id: Optional[uuid.UUID] = None
    label: Optional[str] = Field(default=None, max_length=255)
    #: The operator's statement that probing this range is authorised.
    authorised: Literal[True]


class ScopeUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: Optional[bool] = None
    exclusions: Optional[list[str]] = Field(default=None, max_length=256)


class ScopeRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    operation_id: uuid.UUID
    cidr: str
    exclusions: list[str]
    network_id: uuid.UUID
    enabled: bool
    created_at: datetime


class ProbeOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ports: Annotated[
        list[Port], Field(min_length=1, max_length=32), AfterValidator(lambda v: sorted(set(v)))
    ] = list(DEFAULT_PORTS)
    timeout_seconds: float = Field(default=1.0, ge=0.1, le=10)
    concurrency: int = Field(default=32, ge=1, le=128)
    connections_per_second: int = Field(default=100, ge=1, le=500)
    resolve_names: bool = False


class LocalJobCreate(BaseModel):
    kind: Literal["local"]
    operation_id: uuid.UUID
    #: The recorded host this machine is, if there is one already.
    host_id: Optional[uuid.UUID] = None


class RemoteJobCreate(BaseModel):
    kind: Literal["remote"]
    operation_id: uuid.UUID
    scope_id: uuid.UUID
    options: ProbeOptions = Field(default_factory=ProbeOptions)


JobCreate = Annotated[LocalJobCreate | RemoteJobCreate, Field(discriminator="kind")]


class ImportCreate(BaseModel):
    operation_id: uuid.UUID
    host_id: Optional[uuid.UUID] = None
    report: LocalReport


class JobRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    operation_id: uuid.UUID
    kind: JobKind
    status: JobStatus
    scope_id: Optional[uuid.UUID]
    settings: dict[str, Any]
    total: int
    completed: int
    result: dict[str, Any]
    warnings: list[str]
    error: Optional[str]
    stop_requested: bool
    created_at: datetime
    started_at: Optional[datetime]
    finished_at: Optional[datetime]
