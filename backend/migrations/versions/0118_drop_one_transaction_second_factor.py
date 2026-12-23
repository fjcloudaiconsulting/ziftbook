"""The database itself enforces counting an admin's code before checking it (ZIF-274).

The contract step of 0083 (ZIF-261), which charges an attempt in a transaction of its own and checks
it in another. pass_second_factor and confirm_totp_enrolment, which count inside the transaction
that checks, stayed callable for the release then still running. Now the app role loses EXECUTE on
both and they are dropped, so no caller can check a code it has not counted.

Deploy window: ship only once every running API is at least 0.33.0, the first release with 0083's
charge and check. Those releases call neither function, so the one still running during this deploy
is unaffected. A call already running finishes the body it loaded. No table is locked.

Rolling the app back to a release older than 0.33.0 needs this migration's downgrade first. Without
it that release's TOTP sign-in and enrolment confirm fail (no such function): closed, never open.

The downgrade restores 0069's pass_second_factor and 0083's confirm_totp_enrolment (not 0069's: it
must void the charges in flight), with their grants.

Revision ID: 0118
Revises: 0117
"""

from alembic import op

revision = "0118"
down_revision = "0117"
branch_labels = None
depends_on = None

SEARCH_PATH = "SET search_path = pg_catalog, public, pg_temp"
# The current 30-second TOTP step, by the database's clock.
NOW_STEP = "floor(extract(epoch FROM now()) / 30)::bigint"
# One failure leaks away per this many seconds (0069).
LEAK_SECONDS = 8 * 3600
LEAK = f"make_interval(secs => {LEAK_SECONDS})"

# What they were (0069's pass, 0083's confirm), verbatim, for the downgrade.
DROPPED = {
    "pass_second_factor(bytea,bytea,bigint)": f"""
CREATE FUNCTION pass_second_factor(p_id_hash bytea, p_proof bytea, p_step bigint)
RETURNS TABLE (outcome text, failures integer)
LANGUAGE plpgsql SECURITY DEFINER {SEARCH_PATH} AS $$
-- 'passed' | 'failed' | 'locked' | 'none'. The app passes p_step NULL when no step matched the
-- code; that counts as a failure. A step is accepted once, and only within now +-1 step.
-- A pass never lowers the count: one failure leaks away per 8 hours, and 10 lock (0069).
DECLARE
  v_user uuid := live_admin_user(p_id_hash);
  v_now bigint := {NOW_STEP};
  f second_factors;
  v_anchor timestamptz;
  v_leaked bigint;
  v_level integer;
BEGIN
  SELECT * INTO f FROM second_factors x
  WHERE x.user_id = v_user AND x.confirmed_at IS NOT NULL
  FOR UPDATE;  -- concurrent codes serialise, and every failure counts
  IF NOT FOUND THEN RETURN QUERY SELECT 'none', 0; RETURN; END IF;
  -- Before any leak: a lock never leaks away. A recovery code or app.admin enrol lifts it.
  IF f.failed_attempts >= 10 THEN RETURN QUERY SELECT 'locked', f.failed_attempts; RETURN; END IF;
  IF f.proof_hash = sha256(p_proof) AND p_step > f.last_step
     AND p_step BETWEEN v_now - 1 AND v_now + 1 THEN
    -- The count and its anchor stay: only time lowers it.
    UPDATE second_factors x SET last_step = p_step, failures_since_pass = 0
    WHERE x.user_id = v_user;
    UPDATE admin_sessions s SET second_factor_at = now() WHERE s.id_hash = p_id_hash;
    RETURN QUERY SELECT 'passed', f.failures_since_pass;  -- the failures since the last pass
    RETURN;
  END IF;
  -- Whole intervals since the anchor, never below 0: now() is this transaction's start, which can
  -- be before the anchor another transaction just wrote. No anchor: none has leaked.
  v_anchor := coalesce(f.failures_leaked_at, now());
  v_leaked := greatest(floor(extract(epoch FROM now() - v_anchor) / {LEAK_SECONDS}), 0);
  v_level := f.failed_attempts - least(v_leaked, f.failed_attempts);
  -- Emptied: the leak starts again now. Otherwise the anchor moves by whole intervals only.
  v_anchor := CASE WHEN v_level = 0 THEN now() ELSE v_anchor + v_leaked * {LEAK} END;
  UPDATE second_factors x SET failed_attempts = v_level + 1, failures_leaked_at = v_anchor,
                              failures_since_pass = f.failures_since_pass + 1
  WHERE x.user_id = v_user;
  RETURN QUERY SELECT 'failed', v_level + 1;  -- 10: this failure locked it
END $$""",
    "confirm_totp_enrolment(bytea,bytea,bigint,bytea[])": f"""
CREATE FUNCTION confirm_totp_enrolment(
  p_id_hash bytea, p_proof bytea, p_step bigint, p_code_proofs bytea[])
RETURNS TABLE (outcome text, failures integer)
LANGUAGE plpgsql SECURITY DEFINER {SEARCH_PATH} AS $$
-- 'enrolled' | 'failed' | 'locked' | 'none'. Confirms the begun enrolment with a code, stores the
-- ten recovery codes, uses up the ticket and passes this session's second factor.
DECLARE
  v_user uuid := live_admin_user(p_id_hash);
  v_now bigint := {NOW_STEP};
  f second_factors;
BEGIN
  IF cardinality(p_code_proofs) IS DISTINCT FROM 10 THEN
    RAISE EXCEPTION 'ten recovery codes';
  END IF;
  SELECT * INTO f FROM second_factors x
  WHERE x.user_id = v_user AND x.confirmed_at IS NULL AND x.secret_ct IS NOT NULL
    AND x.ticket_expires_at > now()
  FOR UPDATE;
  IF NOT FOUND THEN RETURN QUERY SELECT 'none', 0; RETURN; END IF;
  IF f.failed_attempts >= 10 THEN RETURN QUERY SELECT 'locked', f.failed_attempts; RETURN; END IF;
  IF f.proof_hash = sha256(p_proof) AND p_step BETWEEN v_now - 1 AND v_now + 1 THEN
    -- A new secret starts with no failures, whichever CLI version issued the ticket (0069), and no
    -- attempt in flight (0083).
    UPDATE second_factors x SET confirmed_at = now(), last_step = p_step, failed_attempts = 0,
      failures_leaked_at = NULL, failures_since_pass = 0, charges = '{{}}',
      ticket_hash = NULL, ticket_expires_at = NULL,
      recovery_code_hashes = ARRAY(SELECT sha256(c) FROM unnest(p_code_proofs) AS c)
    WHERE x.user_id = v_user;
    -- Whoever else held this admin's password and a half session is out.
    DELETE FROM admin_sessions s WHERE s.user_id = v_user AND s.id_hash <> p_id_hash;
    UPDATE admin_sessions s SET second_factor_at = now() WHERE s.id_hash = p_id_hash;
    RETURN QUERY SELECT 'enrolled', 0;
    RETURN;
  END IF;
  -- A password holder must not be able to guess-confirm the operator's half-finished enrolment.
  UPDATE second_factors x SET failed_attempts = x.failed_attempts + 1 WHERE x.user_id = v_user;
  RETURN QUERY SELECT 'failed', f.failed_attempts + 1;
END $$""",
}


def upgrade() -> None:
    for signature in DROPPED:
        op.execute(f"REVOKE EXECUTE ON FUNCTION {signature} FROM ziftbook_app")
        op.execute(f"DROP FUNCTION {signature}")


def downgrade() -> None:
    for signature, definition in DROPPED.items():
        op.execute(definition)
        op.execute(f"REVOKE EXECUTE ON FUNCTION {signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO ziftbook_app")
