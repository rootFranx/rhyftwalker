"""audit history that outlives its records, and access grants

Existing events are left exactly as they are: the new columns stay empty on
them, because nobody recorded who acted at the time.

Revision ID: 5d1e8f0a3c72
Revises: 2b7c4e9a1f60
Create Date: 2026-12-29
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "5d1e8f0a3c72"
down_revision = "2b7c4e9a1f60"
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)

APPEND_ONLY = """
CREATE OR REPLACE FUNCTION events_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE'
       AND OLD.operation_id::text = current_setting('rhyftwalker.erase_history', true) THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'events are append-only' USING ERRCODE = 'integrity_constraint_violation';
END $$
"""


def upgrade() -> None:
    # The log of a deleted operation is kept, so an event cannot need its operation.
    op.drop_constraint("events_operation_id_fkey", "events", type_="foreignkey")
    op.add_column("events", sa.Column("actor", sa.String(120), nullable=True))
    op.add_column("events", sa.Column("entity_type", sa.String(32), nullable=True))
    op.add_column("events", sa.Column("entity_id", UUID, nullable=True))
    op.create_index("ix_events_entity_id", "events", ["entity_id"])
    op.execute(APPEND_ONLY)
    op.execute(
        "CREATE TRIGGER events_append_only BEFORE UPDATE OR DELETE ON events "
        "FOR EACH ROW EXECUTE FUNCTION events_append_only()"
    )

    op.create_table(
        "access_grants",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("label", sa.String(100), nullable=False),
        sa.Column("secret_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("access_grants")
    op.execute("DROP TRIGGER events_append_only ON events")
    op.execute("DROP FUNCTION events_append_only()")
    # Events of deleted operations have no operation to point at any more.
    op.execute("DELETE FROM events WHERE operation_id NOT IN (SELECT id FROM operations)")
    op.drop_index("ix_events_entity_id", "events")
    for column in ("entity_id", "entity_type", "actor"):
        op.drop_column("events", column)
    op.create_foreign_key(
        "events_operation_id_fkey", "events", "operations", ["operation_id"], ["id"], ondelete="CASCADE"
    )
