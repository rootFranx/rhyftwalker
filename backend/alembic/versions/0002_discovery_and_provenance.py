"""discovery, provenance and tool integrations

Additive only: no existing column or row is removed or changed. Records that
already exist were entered by a person, so they become "confirmed", and the
values they hold become the operator's word.

Revision ID: 2b7c4e9a1f60
Revises: 8f3a2c1d9b4e
Create Date: 2026-12-29
"""
import json

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "2b7c4e9a1f60"
down_revision = "8f3a2c1d9b4e"
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)
NOW = sa.func.now()

ENUMS = {
    "review_status": ("discovered", "confirmed", "rejected"),
    "observed_entity": ("host", "network", "interface", "tunnel", "route"),
    "source_kind": ("discovery", "ligolo", "chisel"),
    "discovery_job_kind": ("local", "remote", "import"),
    "discovery_job_status": ("queued", "running", "completed", "failed", "stopped"),
    "integration_kind": ("ligolo", "chisel"),
    "integration_status": ("pending", "online", "failing", "offline", "disabled"),
}

# Fields each existing table lets an operator confirm (see app.ingest.review).
CONFIRMABLE = {
    "hosts": ("hostname", "primary_role"),
    "networks": ("label",),
    "network_interfaces": ("network_id", "interface_name"),
    "tunnels": (
        "source_host_id",
        "target_host_id",
        "tunnel_type",
        "listener_port",
        "listener_protocol",
    ),
}


def _enum(name: str) -> postgresql.ENUM:
    return postgresql.ENUM(*ENUMS[name], name=name, create_type=False)


def _when(name: str, nullable: bool = True) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def _identity() -> list[sa.Column]:
    return [
        sa.Column("id", UUID, primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
    ]


def _ref(name: str, target: str, ondelete: str = "CASCADE") -> sa.Column:
    return sa.Column(
        name, UUID, sa.ForeignKey(target, ondelete=ondelete), nullable=ondelete == "SET NULL"
    )


def _provenance() -> list[sa.Column]:
    return [
        sa.Column("review_status", _enum("review_status"), nullable=False, server_default="confirmed"),
        sa.Column("confirmed_fields", sa.JSON(), nullable=False, server_default="[]"),
        _when("last_observed_at"),
        _when("stale_since"),
    ]


def _evidence_source() -> sa.Column:
    return sa.Column("evidence_source", sa.String(100), nullable=False, server_default="manual")


def upgrade() -> None:
    bind = op.get_bind()
    for name, values in ENUMS.items():
        postgresql.ENUM(*values, name=name).create(bind)

    for table in CONFIRMABLE:
        for column in _provenance():
            op.add_column(table, column)
    for table in ("networks", "network_interfaces"):
        op.add_column(table, _evidence_source())
    op.add_column("hosts", sa.Column("observed_name", sa.String(255), nullable=True))
    op.add_column("network_interfaces", sa.Column("mac_address", sa.String(32), nullable=True))

    for table, fields in CONFIRMABLE.items():
        for row in bind.execute(sa.text(f"SELECT id, {', '.join(fields)} FROM {table}")).mappings():
            present = [name for name in fields if row[name] not in (None, "unknown")]
            bind.execute(
                sa.text(f"UPDATE {table} SET confirmed_fields = CAST(:fields AS json) WHERE id = :id"),
                {"fields": json.dumps(present), "id": row["id"]},
            )

    op.create_table(
        "observations",
        *_identity(),
        _ref("operation_id", "operations.id"),
        sa.Column("entity_type", _enum("observed_entity"), nullable=False),
        sa.Column("entity_id", UUID, nullable=False),
        sa.Column("source_kind", _enum("source_kind"), nullable=False),
        sa.Column("source_ref", sa.String(200), nullable=False),
        sa.Column("source_name", sa.String(200), nullable=False),
        sa.Column("external_key", sa.Text(), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("conflicts", sa.JSON(), nullable=False),
        _when("first_observed_at", nullable=False),
        _when("last_observed_at", nullable=False),
        _when("missing_since"),
        sa.UniqueConstraint(
            "operation_id",
            "source_kind",
            "source_ref",
            "entity_type",
            "external_key",
            name="uq_observations_identity",
        ),
    )
    op.create_index("ix_observations_entity_id", "observations", ["entity_id"])

    op.create_table(
        "routing_entries",
        *_identity(),
        _ref("host_id", "hosts.id"),
        sa.Column("destination", sa.String(64), nullable=False),
        sa.Column("gateway", sa.String(64), nullable=True),
        sa.Column("interface_name", sa.String(100), nullable=True),
        sa.Column("metric", sa.BigInteger(), nullable=True),
        _ref("network_id", "networks.id", "SET NULL"),
        _ref("tunnel_id", "tunnels.id", "SET NULL"),
        _evidence_source(),
        *_provenance(),
    )
    for column in ("host_id", "network_id", "tunnel_id"):
        op.create_index(f"ix_routing_entries_{column}", "routing_entries", [column])

    op.create_table(
        "discovery_scopes",
        *_identity(),
        _ref("operation_id", "operations.id"),
        sa.Column("cidr", sa.String(64), nullable=False),
        sa.Column("exclusions", sa.JSON(), nullable=False),
        _ref("network_id", "networks.id"),
        sa.Column("enabled", sa.Boolean(), nullable=False),
    )
    for column in ("operation_id", "network_id"):
        op.create_index(f"ix_discovery_scopes_{column}", "discovery_scopes", [column])

    op.create_table(
        "discovery_jobs",
        *_identity(),
        _ref("operation_id", "operations.id"),
        sa.Column("kind", _enum("discovery_job_kind"), nullable=False),
        sa.Column("status", _enum("discovery_job_status"), nullable=False),
        _ref("scope_id", "discovery_scopes.id", "SET NULL"),
        sa.Column("settings", sa.JSON(), nullable=False),
        sa.Column("total", sa.Integer(), nullable=False),
        sa.Column("completed", sa.Integer(), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.Column("warnings", sa.JSON(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("stop_requested", sa.Boolean(), nullable=False),
        _when("started_at"),
        _when("finished_at"),
    )
    for column in ("operation_id", "scope_id"):
        op.create_index(f"ix_discovery_jobs_{column}", "discovery_jobs", [column])

    op.create_table(
        "integrations",
        *_identity(),
        _ref("operation_id", "operations.id"),
        sa.Column("kind", _enum("integration_kind"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        _ref("host_id", "hosts.id"),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("interval_seconds", sa.Integer(), nullable=False),
        sa.Column("status", _enum("integration_status"), nullable=False),
        sa.Column("tool_version", sa.String(100), nullable=True),
        sa.Column("consecutive_failures", sa.Integer(), nullable=False),
        _when("last_attempt_at"),
        _when("last_success_at"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("warnings", sa.JSON(), nullable=False),
    )
    for column in ("operation_id", "host_id"):
        op.create_index(f"ix_integrations_{column}", "integrations", [column])


def downgrade() -> None:
    for table in (
        "integrations",
        "discovery_jobs",
        "discovery_scopes",
        "routing_entries",
        "observations",
    ):
        op.drop_table(table)
    op.drop_column("network_interfaces", "mac_address")
    op.drop_column("hosts", "observed_name")
    for table in ("networks", "network_interfaces"):
        op.drop_column(table, "evidence_source")
    for table in CONFIRMABLE:
        for column in ("review_status", "confirmed_fields", "last_observed_at", "stale_since"):
            op.drop_column(table, column)
    for name in ENUMS:
        postgresql.ENUM(name=name).drop(op.get_bind())
