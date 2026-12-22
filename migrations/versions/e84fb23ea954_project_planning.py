"""Plan delivery windows, effort and prerequisite tasks."""
from alembic import op
import sqlalchemy as sa

revision = "e84fb23ea954"
down_revision = "d73ea12df843"
branch_labels = depends_on = None


def upgrade():
    op.create_table("plan_window",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("project_id", sa.Integer, sa.ForeignKey("project.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("starts", sa.Date),
        sa.Column("due", sa.Date, nullable=False))
    op.create_table("task_plan",
        sa.Column("task_id", sa.Integer, sa.ForeignKey("task.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("points", sa.Integer, nullable=False),
        sa.Column("sprint_id", sa.Integer, sa.ForeignKey("plan_window.id", ondelete="SET NULL")),
        sa.Column("milestone_id", sa.Integer, sa.ForeignKey("plan_window.id", ondelete="SET NULL")))
    op.create_table("task_dependency",
        sa.Column("task_id", sa.Integer, sa.ForeignKey("task.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("requires_id", sa.Integer, sa.ForeignKey("task.id", ondelete="CASCADE"), primary_key=True, index=True))
    if op.get_bind().dialect.name == "postgresql":
        for table in ("plan_window", "task_plan", "task_dependency"):
            op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")


def downgrade():
    op.drop_table("task_dependency")
    op.drop_table("task_plan")
    op.drop_table("plan_window")
