"""expand_application_status

Revision ID: 0003_expand_application_status
Revises: 0002_add_user_token_version
Create Date: 2026-12-26 15:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0003_expand_application_status"
down_revision: str | None = "0002_add_user_token_version"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_STATUS_VALUES = (
    "applied",
    "interview",
    "technical",
    "offer",
    "rejected",
    "ghosted",
)
NEW_STATUS_VALUES = (
    "applied",
    "interview",
    "technical",
    "offer",
    "accepted",
    "rejected",
    "ghosted",
    "withdrawn",
)


def _check_constraint_sql(column: str, values: tuple[str, ...]) -> str:
    quoted = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({quoted})"


def _update_status_constraints(
    from_values: tuple[str, ...],
    to_values: tuple[str, ...],
) -> None:
    dialect_name = op.get_bind().dialect.name

    if dialect_name == "postgresql":
        op.execute("ALTER TABLE applications DROP CONSTRAINT IF EXISTS application_status")
        op.create_check_constraint(
            "application_status",
            "applications",
            _check_constraint_sql("status", to_values),
        )
        op.execute("ALTER TABLE events DROP CONSTRAINT IF EXISTS event_type")
        op.create_check_constraint(
            "event_type",
            "events",
            _check_constraint_sql("type", to_values),
        )
        return

    with op.batch_alter_table("applications") as batch_op:
        batch_op.alter_column(
            "status",
            existing_type=sa.Enum(*from_values, name="application_status", native_enum=False),
            type_=sa.Enum(
                *to_values,
                name="application_status",
                native_enum=False,
                validate_strings=True,
            ),
            existing_nullable=False,
        )

    with op.batch_alter_table("events") as batch_op:
        batch_op.alter_column(
            "type",
            existing_type=sa.Enum(*from_values, name="event_type", native_enum=False),
            type_=sa.Enum(
                *to_values,
                name="event_type",
                native_enum=False,
                validate_strings=True,
            ),
            existing_nullable=False,
        )


def upgrade() -> None:
    _update_status_constraints(OLD_STATUS_VALUES, NEW_STATUS_VALUES)


def downgrade() -> None:
    _update_status_constraints(NEW_STATUS_VALUES, OLD_STATUS_VALUES)
