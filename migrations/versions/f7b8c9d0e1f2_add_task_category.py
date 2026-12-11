"""add task category

Revision ID: f7b8c9d0e1f2
Revises: f6a7b8c9d0e1
Create Date: 2026-09-08
"""

from alembic import op
import sqlalchemy as sa


revision = "f7b8c9d0e1f2"
down_revision = "f6a7b8c9d0e1"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("task", sa.Column("category", sa.String(length=50), nullable=True))
    op.create_index("ix_task_category", "task", ["category"], unique=False)


def downgrade():
    op.drop_index("ix_task_category", table_name="task")
    op.drop_column("task", "category")
