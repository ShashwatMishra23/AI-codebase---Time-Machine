"""Create the repository registry, index checkpoints, and chunks."""

from alembic import op
import sqlalchemy as sa

revision = "0001_repository_index"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Earlier releases created the same tables on first use. Adopt them in place.
    op.create_table(
        "repository",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("url", sa.String(), nullable=False),
        if_not_exists=True,
    )
    op.create_index("ix_repository_url", "repository", ["url"], unique=True, if_not_exists=True)
    op.create_table(
        "repository_index",
        sa.Column("repository_id", sa.String(), sa.ForeignKey("repository.id"), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("head_sha", sa.String(), nullable=True),
        sa.Column("commits_indexed", sa.Integer(), nullable=False),
        sa.Column("chunk_count", sa.Integer(), nullable=False),
        sa.Column("vector_dimension", sa.Integer(), nullable=False),
        sa.Column("error", sa.String(), nullable=True),
        if_not_exists=True,
    )
    op.create_table(
        "indexed_chunk",
        sa.Column("repository_id", sa.String(), sa.ForeignKey("repository_index.repository_id"), primary_key=True),
        sa.Column("commit_hash", sa.String(), primary_key=True),
        sa.Column("position", sa.Integer(), primary_key=True),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("embedding", sa.LargeBinary(), nullable=False),
        if_not_exists=True,
    )


def downgrade() -> None:
    op.drop_table("indexed_chunk")
    op.drop_table("repository_index")
    op.drop_table("repository")
