"""agent reports and assistant limits"""

import sqlalchemy as sa
from alembic import op

from aerotrace_lab.db import UTCDateTime

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_reports",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.String(36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "created_by",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("task", sa.Text(), nullable=False),
        sa.Column("body", sa.JSON(), nullable=False),
        sa.Column("approved_by", sa.String(100), nullable=True),
        sa.Column("approved_at", UTCDateTime(), nullable=True),
    )
    for c in ("workspace_id", "created_by", "created_at"):
        op.create_index(op.f(f"ix_agent_reports_{c}"), "agent_reports", [c])
    op.create_table(
        "assistant_uses",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("key", sa.String(80), nullable=False),
        sa.Column("calls", sa.Integer(), nullable=False),
        sa.Column("at", UTCDateTime(), nullable=False),
    )
    for c in ("key", "at"):
        op.create_index(op.f(f"ix_assistant_uses_{c}"), "assistant_uses", [c])


def downgrade() -> None:
    op.drop_table("assistant_uses")
    op.drop_table("agent_reports")
