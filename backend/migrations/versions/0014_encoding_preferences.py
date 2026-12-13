"""Add persistent encoding input preferences without changing existing jobs."""

import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "system_settings",
        sa.Column("default_rate_control", sa.String(7), nullable=False, server_default="crf"),
    )
    op.add_column(
        "system_settings",
        sa.Column("encoding_bitrate_unit", sa.String(4), nullable=False, server_default="Mbps"),
    )


def downgrade():
    op.drop_column("system_settings", "encoding_bitrate_unit")
    op.drop_column("system_settings", "default_rate_control")
