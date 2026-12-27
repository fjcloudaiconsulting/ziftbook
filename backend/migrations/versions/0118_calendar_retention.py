"""The worker's calendar retention functions (ZIF-317): past Google busy times, expired attempts.

Two SECURITY DEFINER functions owned by ziftbook_migrate, executable by ziftbook_worker only, as
0074's. The caller chooses no period:

- sweep_calendar_busy_times(p_from): deletes time_off rows with source = 'google' once ends_at has
  passed. A row that has not ended stays whatever its connection's state (a stale link keeps
  blocking its last known times), and manual time off is never read.
- sweep_calendar_attempts(p_from): deletes google_calendar_oauth_attempts once expires_at has
  passed, in every state.

Neither reads, changes or deletes a connection: it holds the only credential that can revoke access
at Google. app/retention.py says why neither keeps the sweep's hour of margin.

The walk is 0074's sweep_booking_origins's: business by business under tenant_isolation, so no
policy opens either table across businesses, oldest first, at most 1000 rows and 200 businesses per
call, next_tenant where the next call resumes (NULL once past the last business). The conditions
stand in the locking SELECT itself: a busy time a sync moves later between the statement's snapshot
and its lock is checked again and stays. FOR UPDATE SKIP LOCKED: a row a sync, a disconnect or
another worker holds is skipped, never waited on, and goes on a later run. `cleared` counts the
rows deleted; app.retention._Walk reads it by that name.

No table is locked by this migration: CREATE FUNCTION, REVOKE and GRANT only.

The downgrade drops both functions. Deleted rows do not come back.

Revision ID: 0118
Revises: 0117
"""

from alembic import op

revision = "0118"
down_revision = "0117"
branch_labels = None
depends_on = None

SEARCH_PATH = "SET search_path = pg_catalog, public, pg_temp"


def sweep(name: str, table: str, column: str, only: str = "") -> str:
    return f"""
CREATE FUNCTION {name}(p_from uuid, OUT cleared integer, OUT next_tenant uuid)
LANGUAGE plpgsql SECURITY DEFINER {SEARCH_PATH} AS $$
DECLARE
  v_tenant text := current_setting('app.tenant_id', true);
  v_t uuid;
  v_n integer;
  v_visited integer := 0;
BEGIN
  cleared := 0;
  next_tenant := NULL;
  FOR v_t IN SELECT t.id FROM tenants t WHERE p_from IS NULL OR t.id >= p_from ORDER BY t.id LOOP
    IF v_visited >= 200 THEN
      next_tenant := v_t;
      EXIT;
    END IF;
    v_visited := v_visited + 1;
    -- Under this business's tenant_isolation: no policy reaches another business's rows.
    PERFORM set_config('app.tenant_id', v_t::text, true);
    DELETE FROM {table} e WHERE e.tenant_id = v_t AND e.id = ANY(ARRAY(
      SELECT x.id FROM {table} x
      WHERE x.tenant_id = v_t {only}AND x.{column} <= now()
      ORDER BY x.{column} LIMIT 1000 - cleared
      FOR UPDATE SKIP LOCKED));
    GET DIAGNOSTICS v_n = ROW_COUNT;
    cleared := cleared + v_n;
    IF cleared >= 1000 THEN
      next_tenant := v_t;  -- it may have more: the next call starts here
      EXIT;
    END IF;
  END LOOP;
  PERFORM set_config('app.tenant_id', coalesce(v_tenant, ''), true);
END $$"""


# shortcut: no index on ends_at, so each hourly pass reads every Google busy time of every business
# (through ix_time_off_calendar_connection), the future ones included. Measured with 500 linked
# businesses and 507,500 busy times: 0.5 s a pass, 1.9 s from a cold cache. At about 5,000 linked
# businesses, where a cold pass takes the run's whole budget, add an index on (tenant_id, ends_at)
# WHERE source = 'google' (0.02 s in the same measurement; every sync write then maintains it).
FUNCTIONS = {
    # By source, not by calendar_connection_id: 0109's check that ties them is NOT VALID.
    "sweep_calendar_busy_times(uuid)": sweep(
        "sweep_calendar_busy_times", "time_off", "ends_at", "AND x.source = 'google' "
    ),
    "sweep_calendar_attempts(uuid)": sweep(
        "sweep_calendar_attempts", "google_calendar_oauth_attempts", "expires_at"
    ),
}


def upgrade() -> None:
    for signature, definition in FUNCTIONS.items():
        op.execute(definition)
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO ziftbook_worker")


def downgrade() -> None:
    for signature in FUNCTIONS:
        op.execute(f"DROP FUNCTION {signature}")
