"""Security Operations Centre: security_settings (additive)."""

from alembic import op
import sqlalchemy as sa

revision = "20261225_0277"
down_revision = "20261225_0276"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "security_settings",
        sa.Column("key", sa.String(40), primary_key=True),
        sa.Column("value", sa.JSON, nullable=False),
        sa.Column("updated_by", sa.String(36)),
        sa.Column("updated_at", sa.DateTime),
    )


def downgrade() -> None:
    op.drop_table("security_settings")
