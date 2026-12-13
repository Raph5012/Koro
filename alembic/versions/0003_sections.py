"""Sections (subject areas) that group topics.

Revision ID: 0003_sections
"""
import sqlalchemy as sa
from alembic import op

revision = "0003_sections"
down_revision = "0002_quiz"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sections",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("icon", sa.String(30), nullable=False),
        sa.Column("color", sa.String(20), nullable=False),
        sa.Column("position", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    with op.batch_alter_table("topics") as b:
        b.add_column(sa.Column("section_id", sa.Integer, nullable=True))
        b.create_index("ix_topics_section_id", ["section_id"])
        b.create_foreign_key("fk_topics_section", "sections", ["section_id"], ["id"], ondelete="SET NULL")


def downgrade() -> None:
    with op.batch_alter_table("topics") as b:
        b.drop_constraint("fk_topics_section", type_="foreignkey")
        b.drop_index("ix_topics_section_id")
        b.drop_column("section_id")
    op.drop_table("sections")
