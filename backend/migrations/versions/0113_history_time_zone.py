"""Append each business's time zone to a person's booking history (ZIF-146).

The running release reads the existing columns by name. PostgreSQL requires
DROP and CREATE to change the return type, so recreate the stored definition
with the two edits in the same transaction and check its security settings.

Revision ID: 0113
Revises: 0109
"""

from alembic import op

revision = "0113"
down_revision = "0109"
branch_labels = None
depends_on = None

SIGNATURE = "public.own_bookings(bytea,timestamptz,bytea,integer)"
FUNCTION_STATE = f"""
SELECT pg_get_functiondef(oid), prosecdef, proowner, proacl::text, proconfig
FROM pg_proc WHERE oid = '{SIGNATURE}'::regprocedure
"""

EDITS = (
    (
        "worker_display_name text, sort_key bytea)",
        "worker_display_name text, sort_key bytea, business_timezone text)",
    ),
    (
        "             sha256(convert_to(b.id::text, 'UTF8'))\n",
        "             sha256(convert_to(b.id::text, 'UTF8')),\n"
        "             (SELECT z.value #>> '{}' FROM settings z\n"
        "              WHERE z.tenant_id = n.id AND z.key = 'timezone')\n",
    ),
)


def _replace(edits: tuple[tuple[str, str], ...]) -> None:
    bind = op.get_bind()
    definition, *posture = bind.exec_driver_sql(FUNCTION_STATE).one()
    for old, new in edits:
        if definition.count(old) != 1:
            raise RuntimeError(f"own_bookings: expected exactly one migration anchor: {old!r}")
        definition = definition.replace(old, new)

    bind.exec_driver_sql(f"DROP FUNCTION {SIGNATURE}")
    bind.exec_driver_sql(definition)
    bind.exec_driver_sql(f"REVOKE EXECUTE ON FUNCTION {SIGNATURE} FROM PUBLIC")
    bind.exec_driver_sql(f"GRANT EXECUTE ON FUNCTION {SIGNATURE} TO ziftbook_app")
    if list(bind.exec_driver_sql(FUNCTION_STATE).one()[1:]) != posture:
        raise RuntimeError("own_bookings: recreating the function changed its security settings")


def upgrade() -> None:
    _replace(EDITS)


def downgrade() -> None:
    _replace(tuple((new, old) for old, new in reversed(EDITS)))
