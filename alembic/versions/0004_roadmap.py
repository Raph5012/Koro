"""Learning map per section: goals, level, lesson ideas and the tree of lessons.

Revision ID: 0004_roadmap
"""
import sqlalchemy as sa
from alembic import op

revision = "0004_roadmap"
down_revision = "0003_sections"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("sections") as b:
        b.add_column(sa.Column("goals", sa.JSON, nullable=False, server_default="[]"))
        b.add_column(sa.Column("level", sa.String(12), nullable=False, server_default=""))
        b.add_column(sa.Column("suggestions", sa.JSON, nullable=False, server_default="[]"))
    op.create_table(
        "roadmap_nodes",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("section_id", sa.Integer, sa.ForeignKey("sections.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("parent_id", sa.Integer, sa.ForeignKey("roadmap_nodes.id", ondelete="CASCADE"), nullable=True, index=True),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("summary", sa.Text, nullable=False),
        sa.Column("position", sa.Integer, nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("topic_id", sa.Integer, sa.ForeignKey("topics.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("roadmap_nodes")
    with op.batch_alter_table("sections") as b:
        b.drop_column("suggestions")
        b.drop_column("level")
        b.drop_column("goals")
