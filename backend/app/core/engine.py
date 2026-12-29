"""Database engines whose errors can be logged.

An error from PostgreSQL quotes the row it is about, and SQLAlchemy adds the
values it sent. Here that is what an operator recorded about someone's network,
or the hash of a session. Which statement failed, and why, is kept.
"""
from typing import Any

import psycopg
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import ExceptionContext

#: Class 22, "data exception": here even the first line quotes the value.
_DATA_EXCEPTION = "22"


def without_values(error: psycopg.Error) -> str | None:
    """What went wrong, without the row it went wrong with. None if the server did not say."""
    diagnosis = error.diag
    if diagnosis.message_primary is None:
        return None
    state = diagnosis.sqlstate or ""
    said = "a value was not accepted" if state.startswith(_DATA_EXCEPTION) else diagnosis.message_primary
    named = [f"{kind} {name}" for kind, name in (
        ("table", diagnosis.table_name), ("column", diagnosis.column_name), ("constraint", diagnosis.constraint_name),
    ) if name]  # fmt: skip
    return f"{said} [{', '.join([f'SQLSTATE {state}', *named])}]"


def _redact(context: ExceptionContext) -> None:
    original = context.original_exception
    if not isinstance(original, psycopg.Error) or (said := without_values(original)) is None:
        return
    # Both are printed in a traceback.
    original.args = (said,)
    if context.sqlalchemy_exception is not None:
        context.sqlalchemy_exception.args = (f"({type(original).__module__}.{type(original).__name__}) {said}",)


def build_engine(url: str, **options: Any) -> Engine:
    engine = create_engine(url, hide_parameters=True, **options)
    event.listen(engine, "handle_error", _redact)
    return engine
