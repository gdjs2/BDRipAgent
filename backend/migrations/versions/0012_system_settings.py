"""Make artifact ZIP generation an opt-in system setting."""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade():
    table = op.create_table(
        "system_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("generate_artifact_archives", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.CheckConstraint("id = 1", name="system_settings_singleton"),
    )
    op.bulk_insert(table, [{"id": 1, "generate_artifact_archives": False}])


def downgrade():
    op.drop_table("system_settings")
