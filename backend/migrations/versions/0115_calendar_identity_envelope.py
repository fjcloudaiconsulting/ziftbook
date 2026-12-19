"""A calendar connection's Google account identity in an envelope of its own (ZIF-65, design §14).

The token envelope (0109) holds the refresh token, kept until Google confirms the revocation. The
account's issuer, subject and email go in a second envelope, purpose calendar-identity, so a
disconnect erases them by setting the columns to NULL, with no keys and no re-encryption. Both
envelopes share the row's format version, encryption generation and wrap revision. Release A
carries the erasure (rolling back from B with live links is supported): a disconnected row can never
hold an identity, whatever the code says. Slice 6 writes the envelope.

Revision ID: 0115
Revises: 0114
"""

from alembic import op

revision = "0115"
down_revision = "0114"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
ALTER TABLE google_calendar_connections
  ADD COLUMN identity_key_id text,
  ADD COLUMN identity_wrapped_dek bytea,
  ADD COLUMN identity_wrap_nonce bytea,
  ADD COLUMN identity_payload_nonce bytea,
  ADD COLUMN identity_ciphertext bytea,
  ADD CONSTRAINT ck_calendar_connection_identity CHECK (
    (identity_key_id, identity_wrapped_dek, identity_wrap_nonce, identity_payload_nonce,
     identity_ciphertext) IS NULL
    OR (state NOT IN ('revocation_pending', 'revoked')
        AND (identity_key_id, identity_wrapped_dek, identity_wrap_nonce, identity_payload_nonce,
             identity_ciphertext) IS NOT NULL
        AND length(identity_key_id) BETWEEN 1 AND 128
        AND octet_length(identity_wrapped_dek) = 48 AND octet_length(identity_wrap_nonce) = 12
        AND octet_length(identity_payload_nonce) = 12 AND octet_length(identity_ciphertext) >= 16))
""")


def downgrade() -> None:
    # Refuse to drop a live link's identity, across every tenant (0109's pattern: FORCE RLS).
    op.execute("""
LOCK TABLE google_calendar_connections IN ACCESS EXCLUSIVE MODE;
DO $$
DECLARE v_tenant uuid; v_previous text := current_setting('app.tenant_id', true);
BEGIN
  FOR v_tenant IN SELECT id FROM tenants LOOP
    PERFORM set_config('app.tenant_id', v_tenant::text, true);
    IF EXISTS (SELECT FROM google_calendar_connections WHERE identity_ciphertext IS NOT NULL) THEN
      RAISE EXCEPTION 'calendar identities must be empty before downgrade';
    END IF;
  END LOOP;
  PERFORM set_config('app.tenant_id', coalesce(v_previous, ''), true);
END $$;
ALTER TABLE google_calendar_connections
  DROP CONSTRAINT ck_calendar_connection_identity,
  DROP COLUMN identity_key_id,
  DROP COLUMN identity_wrapped_dek,
  DROP COLUMN identity_wrap_nonce,
  DROP COLUMN identity_payload_nonce,
  DROP COLUMN identity_ciphertext
""")
