"""Explicit grants for restricted project boards."""
from alembic import op
import sqlalchemy as sa

revision = "d73ea12df843"
down_revision = "c62da01cf732"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("project", sa.Column("restricted", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_table(
        "project_grant",
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("project.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("membership_id", sa.Integer(), sa.ForeignKey("org_member.id", ondelete="CASCADE"), primary_key=True),
    )

    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TABLE project_grant ENABLE ROW LEVEL SECURITY")


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT count(*) FROM project WHERE restricted")):
        raise RuntimeError("Restricted projects must not become public on downgrade.")
    op.drop_table("project_grant")
    op.drop_column("project", "restricted")
