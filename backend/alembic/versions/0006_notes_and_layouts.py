"""notes on records, and how the topology was arranged

Only adds two tables. Nothing that exists is changed.

Revision ID: 7b3f9d20e6a1
Revises: 4e8a1d6c93b7
Create Date: 2026-12-29
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "7b3f9d20e6a1"
down_revision = "4e8a1d6c93b7"
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)
TIME = sa.DateTime(timezone=True)


def _times() -> list[sa.Column]:
    return [sa.Column(name, TIME, server_default=sa.func.now(), nullable=False) for name in ("created_at", "updated_at")]


def upgrade() -> None:
    op.create_table(
        "notes",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("operation_id", UUID, sa.ForeignKey("operations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("entity_type", sa.String(16), nullable=False),
        sa.Column("entity_id", UUID, nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("author", sa.String(120), nullable=True),
        sa.Column("edited_at", TIME, nullable=True),
        *_times(),
    )
    op.create_index("ix_notes_operation_id_entity_id", "notes", ["operation_id", "entity_id"])
    op.create_table(
        "topology_layouts",
        sa.Column("operation_id", UUID, sa.ForeignKey("operations.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("pins", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("folded", sa.JSON(), nullable=True),
        sa.Column("camera", sa.JSON(), nullable=True),
        *_times(),
    )


def downgrade() -> None:
    op.drop_table("topology_layouts")
    op.drop_table("notes")
