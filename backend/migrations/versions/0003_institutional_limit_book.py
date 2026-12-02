"""Shared institutional limit orders and fills."""

from alembic import op
import sqlalchemy as sa

revision = "0003_institutional_limit_book"
down_revision = "0002_private_preorders"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "institutional_limit_orders",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("token_digest", sa.String(64), nullable=False, unique=True),
        sa.Column("asset", sa.String(4), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("side", sa.String(4), nullable=False),
        sa.Column("qty", sa.Integer(), nullable=False),
        sa.Column("remaining", sa.Integer(), nullable=False),
        sa.Column("price", sa.BigInteger(), nullable=False),
        sa.Column("created", sa.BigInteger(), nullable=False),
        sa.Column("expiry", sa.BigInteger(), nullable=False),
        sa.Column("cancelled_at", sa.BigInteger()),
    )
    op.create_index(
        "ix_institutional_limit_orders_book",
        "institutional_limit_orders",
        ["asset", "currency", "side", "price", "created"],
    )
    op.create_table(
        "institutional_limit_fills",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("maker_id", sa.Integer(), sa.ForeignKey("institutional_limit_orders.id"), nullable=False),
        sa.Column("taker_id", sa.Integer(), sa.ForeignKey("institutional_limit_orders.id"), nullable=False),
        sa.Column("qty", sa.Integer(), nullable=False),
        sa.Column("price", sa.BigInteger(), nullable=False),
        sa.Column("timestamp", sa.BigInteger(), nullable=False),
    )
    op.create_index("ix_institutional_limit_fills_maker_id", "institutional_limit_fills", ["maker_id"])
    op.create_index("ix_institutional_limit_fills_taker_id", "institutional_limit_fills", ["taker_id"])


def downgrade():
    op.drop_table("institutional_limit_fills")
    op.drop_table("institutional_limit_orders")
