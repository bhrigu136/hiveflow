"""Keep new attachment bytes private without rewriting legacy references."""
import sqlalchemy as sa
from alembic import op

revision = "b52da01cf731"
down_revision = "a41c9e278d30"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("private_attachment",
        sa.Column("token", sa.String(48), primary_key=True),
        sa.Column("attachment_id", sa.Integer, sa.ForeignKey("file_attachment.id", ondelete="CASCADE"),
                  unique=True, nullable=False),
        sa.Column("payload", sa.LargeBinary, nullable=False))
    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TABLE private_attachment ENABLE ROW LEVEL SECURITY")


def downgrade():
    raise RuntimeError("Retain private attachments. A destructive downgrade is unsupported.")
