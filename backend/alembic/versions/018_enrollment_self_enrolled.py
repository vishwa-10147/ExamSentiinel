"""Mark self-enrollments so they no longer restrict an exam.

An exam with staff-made enrollments is restricted to those candidates. Before this column a
candidate enrolling themselves in an open exam also made it "restricted", so it vanished for
everyone else, and candidates could enroll themselves in restricted exams. Existing rows keep
False (treated as staff-made), which is the conservative choice.

Revision ID: 018_enrollment_self_enrolled
Revises: 017_exam_session_unique
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "018_enrollment_self_enrolled"
down_revision: Union[str, None] = "017_exam_session_unique"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "exam_enrollments",
        sa.Column("self_enrolled", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("exam_enrollments", "self_enrolled")
