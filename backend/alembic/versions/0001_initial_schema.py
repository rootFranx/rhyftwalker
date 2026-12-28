"""initial schema

Revision ID: 8f3a2c1d9b4e
Revises:
Create Date: 2026-12-24

Hand-authored to mirror app.models exactly, because this sandbox has no
network access and could not install Alembic/SQLAlchemy to run
`alembic revision --autogenerate` for real (see
docs/development/PHASE_2_LOG.md). Verify this against the actual models
with `alembic check`, or a fresh autogenerate diff, before trusting it
as the schema of record.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "8f3a2c1d9b4e"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "operations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column(
            "status",
            sa.Enum("active", "archived", name="operation_status"),
            nullable=False,
            server_default="active",
        ),
        sa.Column("scope_definition", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "hosts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "operation_id", postgresql.UUID(as_uuid=True),
            sa.ForeignKey("operations.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("hostname", sa.String(255), nullable=True),
        sa.Column(
            "primary_role",
            sa.Enum("operator", "pivot", "target", "unknown", name="host_role"),
            nullable=False, server_default="unknown",
        ),
        sa.Column("evidence_source", sa.String(100), nullable=False, server_default="manual"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_hosts_operation_id", "hosts", ["operation_id"])

    op.create_table(
        "networks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "operation_id", postgresql.UUID(as_uuid=True),
            sa.ForeignKey("operations.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("cidr", sa.String(64), nullable=False),
        sa.Column("label", sa.String(255), nullable=True),
        sa.Column("is_target_scope", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_networks_operation_id", "networks", ["operation_id"])

    op.create_table(
        "network_interfaces",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "host_id", postgresql.UUID(as_uuid=True),
            sa.ForeignKey("hosts.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column(
            "network_id", postgresql.UUID(as_uuid=True),
            sa.ForeignKey("networks.id", ondelete="SET NULL"), nullable=True,
        ),
        sa.Column("ip_address", sa.String(64), nullable=False),
        sa.Column("interface_name", sa.String(100), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_network_interfaces_host_id", "network_interfaces", ["host_id"])
    op.create_index("ix_network_interfaces_network_id", "network_interfaces", ["network_id"])

    op.create_table(
        "tunnels",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "operation_id", postgresql.UUID(as_uuid=True),
            sa.ForeignKey("operations.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column(
            "tunnel_type",
            sa.Enum("socks", "port_forward", "reverse_tunnel", "other", name="tunnel_type"),
            nullable=False,
        ),
        sa.Column(
            "technology",
            sa.Enum("ligolo", "chisel", "manual", "simulated", name="tunnel_technology"),
            nullable=False,
        ),
        sa.Column(
            "source_host_id", postgresql.UUID(as_uuid=True),
            sa.ForeignKey("hosts.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column(
            "target_host_id", postgresql.UUID(as_uuid=True),
            sa.ForeignKey("hosts.id", ondelete="SET NULL"), nullable=True,
        ),
        sa.Column(
            "state",
            sa.Enum("connected", "reachable", "unknown", "disconnected", name="tunnel_state"),
            nullable=False, server_default="unknown",
        ),
        sa.Column("state_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("listener_port", sa.Integer(), nullable=True),
        sa.Column("listener_protocol", sa.String(16), nullable=True),
        sa.Column("evidence_source", sa.String(100), nullable=False, server_default="manual"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_tunnels_operation_id", "tunnels", ["operation_id"])
    op.create_index("ix_tunnels_source_host_id", "tunnels", ["source_host_id"])
    op.create_index("ix_tunnels_target_host_id", "tunnels", ["target_host_id"])

    op.create_table(
        "dependencies",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "dependent_tunnel_id", postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tunnels.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column(
            "depends_on_tunnel_id", postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tunnels.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column(
            "dependency_type",
            sa.Enum("routing", "process", "host_availability", name="dependency_type"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_dependencies_dependent_tunnel_id", "dependencies", ["dependent_tunnel_id"])
    op.create_index("ix_dependencies_depends_on_tunnel_id", "dependencies", ["depends_on_tunnel_id"])

    op.create_table(
        "routes",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "operation_id", postgresql.UUID(as_uuid=True),
            sa.ForeignKey("operations.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column(
            "source_host_id", postgresql.UUID(as_uuid=True),
            sa.ForeignKey("hosts.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column(
            "destination_host_id", postgresql.UUID(as_uuid=True),
            sa.ForeignKey("hosts.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column(
            "verification_status",
            sa.Enum("theoretical", "declared", "verified", name="route_verification_status"),
            nullable=False, server_default="theoretical",
        ),
        sa.Column("cost", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_routes_operation_id", "routes", ["operation_id"])

    op.create_table(
        "route_steps",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "route_id", postgresql.UUID(as_uuid=True),
            sa.ForeignKey("routes.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column(
            "tunnel_id", postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tunnels.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("sequence", sa.Integer(), nullable=False),
    )
    op.create_index("ix_route_steps_route_id", "route_steps", ["route_id"])

    op.create_table(
        "events",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "operation_id", postgresql.UUID(as_uuid=True),
            sa.ForeignKey("operations.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("event_type", sa.String(100), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("source", sa.Enum("adapter", "user", "system", name="event_source"), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ingested_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_events_operation_id", "events", ["operation_id"])
    op.create_index("ix_events_occurred_at", "events", ["occurred_at"])


def downgrade() -> None:
    op.drop_table("events")
    op.drop_table("route_steps")
    op.drop_table("routes")
    op.drop_table("dependencies")
    op.drop_table("tunnels")
    op.drop_table("network_interfaces")
    op.drop_table("networks")
    op.drop_table("hosts")
    op.drop_table("operations")

    # Postgres does not drop enum types automatically when the last
    # table referencing them is dropped.
    for enum_name in (
        "event_source", "route_verification_status", "dependency_type",
        "tunnel_state", "tunnel_technology", "tunnel_type", "host_role",
        "operation_status",
    ):
        op.execute(f"DROP TYPE IF EXISTS {enum_name}")
