"""A calendar link's generation only goes forward; it goes live again only at a new one (ZIF-65).

The erasure ledger names a link's steps by (connection, generation, phase), and reapply decides from
the generation whether a restored row is the link an entry speaks of (design §7). A generation used
twice would make two links one: a later restore would refuse the run, or drop a token Google never
revoked. So no UPDATE may lower it, and leaving revocation_pending or revoked (a reconnect, slice 6)
must raise it. Invoker trigger, as 0109's binding: the tenant policy still applies.

Revision ID: 0116
Revises: 0115
"""

from alembic import op

revision = "0116"
down_revision = "0115"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
CREATE FUNCTION calendar_generation_forward() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
  IF NEW.generation < OLD.generation THEN
    RAISE EXCEPTION 'calendar generation never goes back' USING ERRCODE = '23514';
  END IF;
  IF OLD.state IN ('revocation_pending', 'revoked')
     AND NEW.state NOT IN ('revocation_pending', 'revoked')
     AND NEW.generation <= OLD.generation THEN
    RAISE EXCEPTION 'a calendar link goes live again only at a new generation'
      USING ERRCODE = '23514';
  END IF;
  RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION calendar_generation_forward() FROM PUBLIC;
CREATE TRIGGER calendar_connection_generation BEFORE UPDATE ON google_calendar_connections
  FOR EACH ROW EXECUTE FUNCTION calendar_generation_forward()
""")


def downgrade() -> None:
    op.execute("""
DROP TRIGGER calendar_connection_generation ON google_calendar_connections;
DROP FUNCTION calendar_generation_forward()
""")
