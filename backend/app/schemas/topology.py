from typing import Annotated, Optional

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

#: Far beyond any real picture. Keeps nonsense, and numbers JSON cannot hold, out.
Coordinate = Annotated[float, Field(ge=-1_000_000, le=1_000_000, allow_inf_nan=False)]
Point = tuple[Coordinate, Coordinate, Coordinate]
UUID_TEXT = "[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}"
Placed = Annotated[str, StringConstraints(pattern=f"^(host|network):{UUID_TEXT}$")]
Folded = Annotated[str, StringConstraints(pattern=f"^network:{UUID_TEXT}$")]


class Pin(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: Coordinate
    z: Coordinate


class Camera(BaseModel):
    model_config = ConfigDict(extra="forbid")

    position: Point
    target: Point


class LayoutUpdate(BaseModel):
    """Only what is sent is changed."""

    model_config = ConfigDict(extra="forbid")

    pins: Annotated[dict[Placed, Pin], Field(max_length=10_000)] = Field(default_factory=dict)
    folded: Annotated[Optional[list[Folded]], Field(max_length=10_000)] = None
    camera: Optional[Camera] = None


class LayoutRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    pins: dict[str, Pin]
    folded: Optional[list[str]]
    camera: Optional[Camera]
