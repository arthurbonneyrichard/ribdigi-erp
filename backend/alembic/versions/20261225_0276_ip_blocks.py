"""Security Operations Centre: ip_blocks (additive)."""

from alembic import op
import sqlalchemy as sa

revision = "20261225_0276"
down_revision = "20261225_0275"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ip_blocks",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("ip_address", sa.String(64), nullable=False),
        sa.Column("reason", sa.String(300), nullable=False),
        sa.Column("source", sa.String(10), nullable=False, server_default="auto"),
        sa.Column("status", sa.String(10), nullable=False, server_default="active"),
        sa.Column("created_by", sa.String(36)),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("expires_at", sa.DateTime),
        sa.Column("lifted_at", sa.DateTime),
        sa.Column("lifted_by", sa.String(36)),
    )
    for col in ("ip_address", "status", "created_at", "expires_at"):
        op.create_index(f"ix_ip_blocks_{col}", "ip_blocks", [col])


def downgrade() -> None:
    op.drop_table("ip_blocks")
