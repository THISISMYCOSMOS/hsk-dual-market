"""Durable, encrypted institutional pre-orders."""

from alembic import op
import sqlalchemy as sa

revision = "0002_private_preorders"
down_revision = "0001_engine"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "private_preorders",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("created", sa.Integer(), nullable=False),
        sa.Column("next_check", sa.Integer(), nullable=False),
        sa.Column("expiry", sa.Integer(), nullable=False),
        sa.Column("request", sa.Text()),
        sa.Column("view", sa.Text(), nullable=False),
    )
    op.create_index("ix_private_preorders_status", "private_preorders", ["status"])


def downgrade():
    op.drop_table("private_preorders")
