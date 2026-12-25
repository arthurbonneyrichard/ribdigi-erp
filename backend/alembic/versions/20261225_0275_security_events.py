"""Security Operations Centre: security_events and security_alerts (additive)."""

from alembic import op
import sqlalchemy as sa

revision = "20261225_0275"
down_revision = "20261207_0273"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "security_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("category", sa.String(60), nullable=False),
        sa.Column("severity", sa.String(10), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("response", sa.String(300)),
        sa.Column("ip_address", sa.String(64)),
        sa.Column("tenant_id", sa.String(36)),
        sa.Column("user_id", sa.String(36)),
        sa.Column("endpoint", sa.String(300)),
        sa.Column("method", sa.String(10)),
        sa.Column("user_agent", sa.String(255)),
        sa.Column("status", sa.String(16), nullable=False, server_default="open"),
        sa.Column("details", sa.JSON, nullable=False),
        sa.Column("prev_hash", sa.String(64)),
        sa.Column("integrity_hash", sa.String(64)),
    )
    for col in ("created_at", "category", "severity", "ip_address", "tenant_id", "user_id", "status", "integrity_hash"):
        op.create_index(f"ix_security_events_{col}", "security_events", [col])
    op.create_table(
        "security_alerts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("event_id", sa.String(36), nullable=False),
        sa.Column("dedupe_key", sa.String(200), nullable=False),
        sa.Column("severity", sa.String(10), nullable=False),
        sa.Column("subject", sa.String(200), nullable=False),
        sa.Column("body", sa.Text, nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("next_attempt_at", sa.DateTime, nullable=False),
        sa.Column("last_error", sa.String(300)),
        sa.Column("suppressed_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("sent_channels", sa.JSON, nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("sent_at", sa.DateTime),
    )
    for col in ("event_id", "dedupe_key", "severity", "status", "next_attempt_at", "created_at"):
        op.create_index(f"ix_security_alerts_{col}", "security_alerts", [col])


def downgrade() -> None:
    op.drop_table("security_alerts")
    op.drop_table("security_events")
