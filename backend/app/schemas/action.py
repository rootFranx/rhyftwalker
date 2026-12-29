"""What the interface can offer to do about something, ready to be carried out."""
from typing import Literal, Optional, Union

from pydantic import BaseModel

#: The forms of the interface that record or correct something.
Form = Literal[
    "host", "host-edit", "network-merge", "network-edit", "interface", "interface-edit", "tunnel", "tunnel-edit",
    "tunnel-state", "route", "route-edit", "integration-edit", "engagement",
]  # fmt: skip
#: The pages where something is looked into instead.
Page = Literal["overview", "hosts", "tunnels", "routes", "discovery", "events"]


class Action(BaseModel):
    """Either a form to open or a page to go to."""

    label: str
    form: Optional[Form] = None
    page: Optional[Page] = None
    #: For a form, what is already known, by field; `id` is the record it edits.
    #: For a page, what to show there.
    values: dict[str, Union[str, int]] = {}
