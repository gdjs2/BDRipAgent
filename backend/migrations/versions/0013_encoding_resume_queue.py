"""Persist FIFO admission requests for paused encoders."""

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("tasks", sa.Column("resume_requested_at", sa.DateTime(timezone=True), nullable=True))


def downgrade():
    op.drop_column("tasks", "resume_requested_at")
