"""Add default profiles for newly created jobs only."""

import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade():
    for category, name in (
        ("x264_1080p", "x264-live"),
        ("x265_1080p", "x265-live"),
        ("x265_uhd", "x265-uhd"),
    ):
        op.add_column(
            "system_settings",
            sa.Column(f"default_profile_{category}", sa.String(100), nullable=False, server_default=name),
        )


def downgrade():
    for category in ("x265_uhd", "x265_1080p", "x264_1080p"):
        op.drop_column("system_settings", f"default_profile_{category}")
