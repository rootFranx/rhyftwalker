"""where a tunnel listens, and where a forwarded port leads

Both were already kept as details of what Ligolo-ng and Chisel reported, so
existing tunnels are filled in from there. A tunnel no tool reported stays empty:
nobody said.

Revision ID: 9c4b7e21d5f8
Revises: 5d1e8f0a3c72
Create Date: 2026-12-29
"""
import sqlalchemy as sa
from alembic import op

revision = "9c4b7e21d5f8"
down_revision = "5d1e8f0a3c72"
branch_labels = None
depends_on = None

# updated_at is left alone: filling these in is not an edit.
FILL = r"""
UPDATE tunnels t SET
    listener_address = nullif(left(trim(both '[]' from
        regexp_replace(o.data->'details'->>'listens_on', ':[^:]*$', '')), 255), ''),
    forwards_to = CASE WHEN t.tunnel_type <> 'socks'
        THEN nullif(left(o.data->'details'->>'forwards_to', 255), '') END
FROM (
    SELECT DISTINCT ON (entity_id) entity_id, data FROM observations
    WHERE entity_type = 'tunnel' AND data->'details'->>'listens_on' IS NOT NULL
    ORDER BY entity_id, last_observed_at DESC
) o
WHERE o.entity_id = t.id
"""


def upgrade() -> None:
    op.add_column("tunnels", sa.Column("listener_address", sa.String(255), nullable=True))
    op.add_column("tunnels", sa.Column("forwards_to", sa.String(255), nullable=True))
    op.execute(FILL)


def downgrade() -> None:
    op.drop_column("tunnels", "forwards_to")
    op.drop_column("tunnels", "listener_address")
