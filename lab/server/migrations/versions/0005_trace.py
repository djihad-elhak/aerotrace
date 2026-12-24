"""decisions about suggested trace links"""

import sqlalchemy as sa
from alembic import op

from aerotrace_lab.db import UTCDateTime

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    def ref(name, table):
        return sa.Column(
            name, sa.String(36), sa.ForeignKey(f"{table}.id", ondelete="CASCADE"), nullable=False
        )

    op.create_table(
        "trace_decisions",
        sa.Column("id", sa.String(36), primary_key=True),
        ref("workspace_id", "workspaces"),
        ref("test_document", "documents"),
        sa.Column("test", sa.String(60), nullable=False),
        ref("requirement_document", "documents"),
        sa.Column("requirement", sa.String(60), nullable=False),
        sa.Column("confirmed", sa.Boolean(), nullable=False),
        sa.Column("by", sa.String(100), nullable=False),
        sa.Column("at", UTCDateTime(), nullable=False),
        sa.UniqueConstraint("test_document", "test", "requirement_document", "requirement"),
    )
    for c in ("workspace_id", "test_document", "requirement_document"):
        op.create_index(op.f(f"ix_trace_decisions_{c}"), "trace_decisions", [c])


def downgrade() -> None:
    op.drop_table("trace_decisions")
