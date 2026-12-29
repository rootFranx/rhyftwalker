"""What can be kept out of an export, and how that is done.

A field that was left out is absent, not blank, so nobody takes it for a value
that was never recorded. The same rules run over the event log, because old
values live on in there.
"""
import enum
import re
from typing import Any


class LeaveOut(str, enum.Enum):
    CLIENT = "client"
    NOTES = "notes"
    PEOPLE = "people"
    MAC = "mac"
    EVIDENCE = "evidence"
    EVENTS = "events"


#: What each one is called in the export and the report.
NAMES = {
    LeaveOut.CLIENT: "client and engagement text",
    LeaveOut.NOTES: "operator notes",
    LeaveOut.PEOPLE: "names of operators, tokens and reporters",
    LeaveOut.MAC: "MAC addresses",
    LeaveOut.EVIDENCE: "raw evidence of each source",
    LeaveOut.EVENTS: "event history",
}
_FIELDS = {
    LeaveOut.CLIENT: {"client", "reference", "description", "rules_of_engagement", "notes", "scope_definition"},
    LeaveOut.PEOPLE: {"actor", "author", "reporter", "acknowledged_by"},
    LeaveOut.MAC: {"mac_address", "mac"},
}
#: Where a tool is reached and which file holds its secret. No export has a use for them.
CONNECTION = {"config", "url", "username", "password_file", "log_file"}
_GONE = "[left out]"
#: As 00:50:56:ab:cd:ef or 00-50-56-ab-cd-ef, and as 0050.56ab.cdef, which switches print.
_MAC = re.compile(
    r"(?<![0-9A-Fa-f:-])(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}(?![0-9A-Fa-f:-])"
    r"|(?<![0-9A-Fa-f.])(?:[0-9A-Fa-f]{4}\.){2}[0-9A-Fa-f]{4}(?!\.?[0-9A-Fa-f])"
)
#: What stands beside the name of a field in a disagreement about it. Raw evidence, whatever the field.
_VALUES = {"recorded", "reported", "previous", "value"}


def without_macs(text: str) -> str:
    return _MAC.sub(_GONE, text)


def scrub(value: Any, leave: frozenset[LeaveOut]) -> Any:
    """A copy without the fields that are to be left out, however deep they are."""
    fields = CONNECTION.union(*(_FIELDS.get(item, set()) for item in leave))
    return _scrub(value, fields, leave)


def _scrub(value: Any, fields: set[str], leave: frozenset[LeaveOut]) -> Any:
    if isinstance(value, dict):
        about = value.get("field")
        hidden = fields | _VALUES if about in fields or (about and LeaveOut.EVIDENCE in leave) else fields
        return {key: _scrub(item, fields, leave) for key, item in value.items() if key not in hidden}
    if isinstance(value, list):
        return [_scrub(item, fields, leave) for item in value]
    return without_macs(value) if LeaveOut.MAC in leave and isinstance(value, str) else value
