"""engagement details, important hosts, protocols on routes, and alerts

Only adds. Existing operations start without engagement details, and existing
hosts and routes with the values that mean what they meant before.

Revision ID: 4e8a1d6c93b7
Revises: 9c4b7e21d5f8
Create Date: 2026-12-29
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "4e8a1d6c93b7"
down_revision = "9c4b7e21d5f8"
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)
TIME = sa.DateTime(timezone=True)

ENGAGEMENT = (
    ("client", sa.String(255)),
    ("reference", sa.String(255)),
    ("description", sa.Text()),
    ("starts_on", sa.Date()),
    ("ends_on", sa.Date()),
    ("rules_of_engagement", sa.Text()),
    ("notes", sa.Text()),
)


def upgrade() -> None:
    for name, type_ in ENGAGEMENT:
        op.add_column("operations", sa.Column(name, type_, nullable=True))
    for name in ("included_ranges", "excluded_ranges"):
        op.add_column("operations", sa.Column(name, sa.JSON(), nullable=False, server_default="[]"))
    op.add_column("hosts", sa.Column("is_important", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("routing_entries", sa.Column("protocol", sa.String(8), nullable=True))
    # Paging and searching the log go by operation, newest first.
    op.create_index("ix_events_operation_id_id", "events", ["operation_id", "id"])

    op.create_table(
        "alerts",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("operation_id", UUID, sa.ForeignKey("operations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("subject_type", sa.String(32), nullable=False),
        sa.Column("subject_id", UUID, nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("detail", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("occurrences", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("first_raised_at", TIME, nullable=True),
        sa.Column("raised_at", TIME, nullable=True),
        sa.Column("ended_at", TIME, nullable=True),
        sa.Column("acknowledged_at", TIME, nullable=True),
        sa.Column("acknowledged_by", sa.String(120), nullable=True),
        sa.Column("created_at", TIME, server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", TIME, server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("operation_id", "kind", "subject_type", "subject_id", name="uq_alerts_subject"),
    )


def downgrade() -> None:
    op.drop_table("alerts")
    op.drop_index("ix_events_operation_id_id", "events")
    op.drop_column("routing_entries", "protocol")
    op.drop_column("hosts", "is_important")
    for name in ("excluded_ranges", "included_ranges", *(name for name, _ in reversed(ENGAGEMENT))):
        op.drop_column("operations", name)
