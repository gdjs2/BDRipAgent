"""Add an opt-in, job-local ReRIP flag without renaming existing releases."""

import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("movie_jobs", sa.Column("rerip", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    op.drop_column("movie_jobs", "rerip")
