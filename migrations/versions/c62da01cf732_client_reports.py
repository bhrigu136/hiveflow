"""Private milestone snapshots for verified accounts."""
from alembic import op
import sqlalchemy as sa

revision = "c62da01cf732"
down_revision = "b52da01cf731"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "client_report",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("project_id", sa.Integer, sa.ForeignKey("project.id", ondelete="CASCADE"), nullable=False),
        sa.Column("recipient_id", sa.Integer, sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False),
        sa.Column("brand", sa.String(100), nullable=False),
        sa.Column("accent", sa.String(10), nullable=False),
        sa.Column("milestone", sa.String(120), nullable=False),
        sa.Column("summary", sa.Text, nullable=False),
        sa.Column("total", sa.Integer, nullable=False),
        sa.Column("done", sa.Integer, nullable=False),
        sa.Column("created", sa.DateTime, nullable=False),
        sa.Column("decision", sa.String(24)),
        sa.Column("feedback", sa.Text),
        sa.Column("responded", sa.DateTime),
        sa.Column("revoked", sa.DateTime),
    )
    for key in ("recipient_id", "project_id"):
        op.create_index("ix_client_report_" + key, "client_report", [key])
    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TABLE client_report ENABLE ROW LEVEL SECURITY")


def downgrade():
    op.drop_table("client_report")
