"""Whether a password guessed at on business sign-in is a platform admin's, for a warning (ZIF-249).

Admin sign-in warns when an email's wrong passwords reach the challenge's threshold; business
sign-in could not, since the app role has no grant on platform_admins (0036). is_admin_account
answers whether the account is an admin's, and only to a caller that already holds its stored
password hash: start_account_session (0057) tells that same caller as much, so the app role learns
nothing new. By user id alone it answers false, whoever the person is.

Read-only. False, never NULL, for a NULL id or hash: sign-in asks for an unknown email too. The
downgrade drops it.

Revision ID: 0117
Revises: 0116
"""

from alembic import op

revision = "0117"
down_revision = "0116"
branch_labels = None
depends_on = None

SEARCH_PATH = "SET search_path = pg_catalog, public, pg_temp"
SIGNATURE = "is_admin_account(uuid,text)"

FUNCTION = f"""
CREATE FUNCTION is_admin_account(p_user uuid, p_password_hash text)
RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER {SEARCH_PATH} AS $$
  SELECT EXISTS (
    SELECT FROM platform_admins a JOIN password_credentials c ON c.user_id = a.user_id
    WHERE a.user_id = p_user AND c.hash = p_password_hash)
$$"""


def upgrade() -> None:
    op.execute(FUNCTION)
    op.execute(f"REVOKE EXECUTE ON FUNCTION {SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {SIGNATURE} TO ziftbook_app")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION {SIGNATURE}")
