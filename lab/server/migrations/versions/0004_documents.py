"""private documents"""

import sqlalchemy as sa
from alembic import op

from aerotrace_lab.db import UTCDateTime

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "documents",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("workspace_id", sa.String(36),
                  sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_by", sa.String(36),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("pages", sa.Integer(), nullable=False),
        sa.Column("empty_pages", sa.JSON(), nullable=False),
        sa.Column("everyone", sa.Boolean(), nullable=False),
    )  # fmt: skip
    for c in ("workspace_id", "created_by"):
        op.create_index(op.f(f"ix_documents_{c}"), "documents", [c])
    op.create_table(
        "document_readers",
        sa.Column("document_id", sa.String(36),
                  sa.ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("user_id", sa.String(36),
                  sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    )  # fmt: skip
    op.create_index(op.f("ix_document_readers_user_id"), "document_readers", ["user_id"])
    op.create_table(
        "document_passages",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("document_id", sa.String(36),
                  sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("page", sa.Integer(), nullable=False),
        sa.Column("heading", sa.String(100), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("vector", sa.LargeBinary(), nullable=False),
        sa.UniqueConstraint("document_id", "position"),
    )  # fmt: skip
    op.create_index(op.f("ix_document_passages_document_id"), "document_passages", ["document_id"])


def downgrade() -> None:
    op.drop_table("document_passages")
    op.drop_table("document_readers")
    op.drop_table("documents")
