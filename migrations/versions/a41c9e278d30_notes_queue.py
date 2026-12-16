"""Durable meeting notes and action conversion keys."""
from alembic import op
import sqlalchemy as sa

revision = "a41c9e278d30"
down_revision = "f7b8c9d0e1f2"


def upgrade():
    op.create_table("calendar_delivery",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False),
        sa.Column("meeting_id", sa.Integer, nullable=False),
        sa.Column("event_id", sa.String(255), nullable=False),
        sa.Column("join_url", sa.Text),
        sa.Column("cancel", sa.Boolean, nullable=False),
        sa.Column("attempt", sa.Integer, nullable=False),
        sa.Column("available", sa.Float),
        sa.Column("lease", sa.String(32)))
    op.create_index("ix_calendar_delivery_available", "calendar_delivery", ["available"])
    op.create_table("notes_job",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("meeting_id", sa.Integer, sa.ForeignKey("meeting.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version", sa.String(64), nullable=False),
        sa.Column("actor", sa.Integer, nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("attempt", sa.Integer, nullable=False),
        sa.Column("lease", sa.String(32)),
        sa.Column("available", sa.Float, nullable=False),
        sa.Column("created", sa.Float, nullable=False),
        sa.UniqueConstraint("meeting_id", "version", name="uq_notes_version"))
    op.create_index("ix_notes_due", "notes_job", ["status", "available"])
    op.create_table("action_conversion",
        sa.Column("meeting_id", sa.Integer, sa.ForeignKey("meeting.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("item", sa.String(64), primary_key=True),
        sa.Column("task_id", sa.Integer, nullable=False))


    if op.get_bind().dialect.name == "postgresql":
        # The application role owns these tables. No direct client API policies.
        for table in ("calendar_delivery", "notes_job", "action_conversion"):
            op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")


def downgrade():
    raise RuntimeError("Roll back the application only. Retain pending jobs and conversion keys.")
