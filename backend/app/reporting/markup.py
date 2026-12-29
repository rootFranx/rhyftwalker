"""Writing HTML without a template engine, so that nothing recorded can become markup.

Text is escaped unless it is Html, and only this module makes Html out of parts.
"""
from collections.abc import Iterable
from html import escape
from typing import Any, Optional


class Html(str):
    """Already safe to put in a page."""


def safe(value: Any) -> Html:
    if isinstance(value, Html):
        return value
    return Html("" if value is None else escape(str(value), quote=True))


def join(parts: Iterable[Any], between: Any = "") -> Html:
    return Html(safe(between).join(safe(part) for part in parts))


def tag(name: str, *children: Any, **attributes: Any) -> Html:
    """`class_` and `for_` for the names Python keeps, and `_` for the dash in the rest."""
    given = "".join(
        f' {key.rstrip("_").replace("_", "-")}="{safe(value)}"' for key, value in attributes.items() if value is not None
    )
    return Html(f"<{name}{given}>{join(children)}</{name}>")


def table(headers: list[str], rows: list[list[Any]], class_: Optional[str] = None) -> Html:
    head = tag("thead", tag("tr", *(tag("th", name, scope="col") for name in headers)))
    body = tag("tbody", *(tag("tr", *(tag("td", cell) for cell in row)) for row in rows))
    return tag("div", tag("table", head, body, class_=class_), class_="scroll")


def bullets(items: Iterable[Any], class_: Optional[str] = None) -> Html:
    return tag("ul", *(tag("li", item) for item in items), class_=class_)
