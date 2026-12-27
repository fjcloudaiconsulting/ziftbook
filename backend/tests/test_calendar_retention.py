"""The retention sweep's calendar steps (ZIF-317): past Google busy times, expired OAuth attempts.

The xdist database keeps other tests' rows, so every assertion is on rows this test seeded; the
one test of exact counts empties the backlog first."""

import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app import retention
from app.db import tenant_context
from tests.conftest import People, jobs_as_the_worker, member_id
from tests.test_calendar_db import calendar_people as calendar_people
from tests.test_calendar_db import insert_connection
from tests.test_retention import _walk_from_the_start as _walk_from_the_start
from tests.test_retention import businesses_ahead as businesses_ahead
from tests.test_retention_db import definitions, origins_pass, statements

BUSY = "sweep_calendar_busy_times"
ATTEMPTS = "sweep_calendar_attempts"
TABLES = {BUSY: "time_off", ATTEMPTS: "google_calendar_oauth_attempts"}
STATES = ("pending", "exchanging", "finished", "failed")


def seed_busy(
    db: Session, tenant: uuid.UUID, member: uuid.UUID, connection: uuid.UUID, starts: str, ends: str
) -> uuid.UUID:
    """A Google busy time from now() plus `starts` to now() plus `ends`."""
    found: uuid.UUID = db.scalar(
        text("""
        INSERT INTO time_off (tenant_id, member_id, source, external_id, calendar_connection_id,
                              starts_at, ends_at)
        VALUES (:t, :m, 'google', :x, :c,
                now() + CAST(:s AS interval), now() + CAST(:e AS interval))
        RETURNING id
        """),
        {
            "t": tenant,
            "m": member,
            "x": f"{connection}:{uuid.uuid4()}",
            "c": connection,
            "s": starts,
            "e": ends,
        },
    )
    return found


def seed_attempt(
    db: Session,
    tenant: uuid.UUID,
    member: uuid.UUID,
    user: uuid.UUID,
    age: str = "11 minutes",
    state: str = "pending",
    connection: uuid.UUID | None = None,
) -> uuid.UUID:
    """An attempt started `age` ago that expires after the longest time allowed, 10 minutes."""
    found: uuid.UUID = db.scalar(
        text("""
        INSERT INTO google_calendar_oauth_attempts
          (tenant_id, member_id, user_id, connection_id, connection_generation, state_hash,
           session_hash, key_id, wrapped_dek, wrap_nonce, payload_nonce, ciphertext, created_at,
           expires_at, consumed_at, state, locale, return_path, redirect_uri)
        VALUES (:t, :m, :u, :connection, :generation, :h, :h, 'test-key', :d, :n, :n, :c,
                now() - CAST(:age AS interval),
                now() - CAST(:age AS interval) + interval '10 minutes',
                CASE WHEN :state <> 'pending' THEN now() - CAST(:age AS interval) END, :state, 'en',
                '/en/my-hours', 'https://example.test/api/google-calendar/callback')
        RETURNING id
        """),
        {
            "t": tenant,
            "m": member,
            "u": user,
            "connection": connection,
            "generation": 1 if connection else None,
            "h": secrets.token_bytes(32),
            "d": b"d" * 48,
            "n": b"n" * 12,
            "c": b"c" * 16,
            "age": age,
            "state": state,
        },
    )
    return found


def left(superuser: Engine, table: str, ids: list[uuid.UUID]) -> set[uuid.UUID]:
    with superuser.connect() as conn:
        return set(conn.scalars(text(f"SELECT id FROM {table} WHERE id = ANY(:ids)"), {"ids": ids}))


# FENCE. Wrong impl: a cutoff at starts_at, or one that keeps the sweep's MARGIN; no source filter
# (a past manual block, the member's own record, would go); a sweep of one business only.
def test_only_google_busy_times_that_ended_go_in_every_business(
    calendar_people: People, superuser: Engine, worker_engine: Engine
) -> None:
    p = calendar_people
    kept, gone = [], []
    for tenant, user in ((p.a, p.only_a), (p.b, p.only_b)):
        member = member_id(tenant, user)
        with tenant_context(tenant) as db:
            connection = insert_connection(db, tenant, member, user)
            gone.append(seed_busy(db, tenant, member, connection, "-1 hour", "-1 minute"))
            gone.append(seed_busy(db, tenant, member, connection, "-90 days", "-89 days"))
            kept.append(seed_busy(db, tenant, member, connection, "-1 hour", "1 hour"))
            kept.append(seed_busy(db, tenant, member, connection, "1 day", "2 days"))
            kept += db.scalars(
                text("""
                INSERT INTO time_off (tenant_id, member_id, starts_at, ends_at, first_day, last_day)
                VALUES (:t, :m, now() - interval '3 days', now() - interval '2 days', NULL, NULL),
                       (:t, :m, NULL, NULL, CURRENT_DATE - 9, CURRENT_DATE - 8)
                RETURNING id
                """),
                {"t": tenant, "m": member},
            ).all()

    origins_pass(worker_engine, BUSY)

    assert left(superuser, "time_off", kept + gone) == set(kept)


# FENCE. Wrong impl: an attempt kept because of its state (one already used, or failed), or for the
# sweep's MARGIN (it must be gone at the next hourly run); a live one deleted; one business only.
def test_expired_attempts_go_in_every_state_and_every_business(
    calendar_people: People, superuser: Engine, worker_engine: Engine
) -> None:
    p = calendar_people
    kept, gone = [], []
    for tenant, user in ((p.a, p.only_a), (p.b, p.only_b)):
        member = member_id(tenant, user)
        with tenant_context(tenant) as db:
            connection = insert_connection(db, tenant, member, user)
            for state in STATES:
                kept.append(seed_attempt(db, tenant, member, user, "5 minutes", state))
                gone.append(seed_attempt(db, tenant, member, user, "11 minutes", state))
            gone.append(
                seed_attempt(db, tenant, member, user, "11 minutes", "exchanging", connection)
            )

    origins_pass(worker_engine, ATTEMPTS)

    assert left(superuser, "google_calendar_oauth_attempts", kept + gone) == set(kept)


CONNECTIONS = text("""
SELECT id, xmin::text AS written, to_jsonb(c) AS row FROM google_calendar_connections c
WHERE tenant_id = :t ORDER BY id
""")
GONE = "disconnected_at = now() - interval '3 days'"
CONNECTION_STATES = {
    "initializing": "",
    "fresh": "",
    "stale": "",
    "reconnect_required": "",
    "revocation_pending": f", {GONE}, next_revoke_at = now()",
    "revoked": (
        f", {GONE}, revoked_at = now(), key_id = NULL, wrapped_dek = NULL, wrap_nonce = NULL,"
        " payload_nonce = NULL, ciphertext = NULL"
    ),
}


# FENCE. Wrong impl: busy times swept by the link's state (one that has not ended would open its
# slot when a link goes stale, one that ended would stay); a connection changed, or deleted once
# nothing refers to it, and with it the only credential that can revoke access at Google.
@pytest.mark.parametrize("state", CONNECTION_STATES)
def test_a_connection_is_never_touched_and_its_state_decides_nothing(
    calendar_people: People, superuser: Engine, worker_engine: Engine, state: str
) -> None:
    p = calendar_people
    member, other = member_id(p.a, p.only_a), member_id(p.a, p.both)
    with tenant_context(p.a) as db:
        connection = insert_connection(db, p.a, member, p.only_a)
        emptied = insert_connection(db, p.a, other, p.both)  # every row under it goes
        db.execute(
            text(
                f"UPDATE google_calendar_connections SET state = :s{CONNECTION_STATES[state]}"
                " WHERE tenant_id = :t"
            ),
            {"s": state, "t": p.a},
        )
        future = seed_busy(db, p.a, member, connection, "1 hour", "2 hours")
        busy = [
            future,
            seed_busy(db, p.a, member, connection, "-2 hours", "-1 minute"),
            seed_busy(db, p.a, other, emptied, "-2 hours", "-1 minute"),
        ]
        seed_attempt(db, p.a, other, p.both, connection=emptied)
    with superuser.connect() as conn:
        before = conn.execute(CONNECTIONS, {"t": p.a}).all()

    for function in TABLES:
        origins_pass(worker_engine, function)

    assert left(superuser, "time_off", busy) == {future}
    with superuser.connect() as conn:
        assert conn.execute(CONNECTIONS, {"t": p.a}).all() == before
    assert {row.id for row in before} == {connection, emptied}


# FENCE. Wrong impl: the steps left out during a hold, valid or invalid (a disconnect deletes the
# same rows with no hold check, so they are no evidence), or the two counts swapped.
@pytest.mark.parametrize("raw", [None, "tomorrow", "0"], ids=["no hold", "on", "invalid"])
def test_the_sweep_deletes_and_counts_both_during_a_hold_too(
    calendar_people: People, superuser: Engine, raw: str | None
) -> None:
    p = calendar_people
    member = member_id(p.a, p.only_a)
    today = datetime.now(UTC).date()
    value = (today + timedelta(days=1)).isoformat() if raw == "tomorrow" else raw
    hold = retention.parse_hold(value, today)
    with jobs_as_the_worker():
        assert retention.sweep(hold=hold).complete  # what other tests left
    with tenant_context(p.a) as db:
        connection = insert_connection(db, p.a, member, p.only_a)
        busy = [seed_busy(db, p.a, member, connection, "-1 hour", "-1 minute") for _ in range(2)]
        attempts = [seed_attempt(db, p.a, member, p.only_a) for _ in range(3)]

    with jobs_as_the_worker():
        swept = retention.sweep(hold=hold)

    assert swept.held is (raw is not None) and swept.complete
    assert (swept.calendar_busy_times, swept.calendar_attempts) == (2, 3)
    assert left(superuser, "time_off", busy) == set()
    assert left(superuser, "google_calendar_oauth_attempts", attempts) == set()


def seed_expired(people: People, function: str, count: int) -> list[uuid.UUID]:
    """`count` rows past their time in business a, for the function to delete."""
    member = member_id(people.a, people.only_a)
    with tenant_context(people.a) as db:
        if function == ATTEMPTS:
            return [seed_attempt(db, people.a, member, people.only_a) for _ in range(count)]
        connection = insert_connection(db, people.a, member, people.only_a)
        return [
            seed_busy(db, people.a, member, connection, "-1 hour", "-1 minute")
            for _ in range(count)
        ]


def call(worker_engine: Engine, function: str, start: uuid.UUID) -> Any:
    with worker_engine.begin() as conn:
        conn.execute(text("SET LOCAL lock_timeout = '2s'"))  # a wait fails instead of hanging
        return conn.execute(text(f"SELECT * FROM {function}(:t)"), {"t": start}).one()


# FENCE. Wrong impl: no SKIP LOCKED, so the sweep waits on (or deadlocks with) a sync, a disconnect
# or the other worker. The held row is skipped and goes on a later run.
@pytest.mark.parametrize("function", sorted(TABLES))
def test_the_sweep_skips_a_row_another_transaction_holds(
    calendar_people: People, superuser: Engine, worker_engine: Engine, function: str
) -> None:
    table = TABLES[function]
    held, free = seed_expired(calendar_people, function, 2)
    with superuser.connect() as holder, holder.begin():
        holder.execute(text(f"SELECT FROM {table} WHERE id = :i FOR UPDATE"), {"i": held})
        call(worker_engine, function, calendar_people.a)
        assert left(superuser, table, [held, free]) == {held}
    call(worker_engine, function, calendar_people.a)
    assert left(superuser, table, [held, free]) == set()


# FENCE. Wrong impl: no LIMIT (one unbounded DELETE holding its locks), or a cursor that moves past
# a business that still has rows.
@pytest.mark.parametrize("function", sorted(TABLES))
def test_a_call_deletes_at_most_1000_and_the_next_resumes_in_the_same_business(
    calendar_people: People, superuser: Engine, worker_engine: Engine, function: str
) -> None:
    ids = seed_expired(calendar_people, function, 1001)

    first = call(worker_engine, function, calendar_people.a)

    assert (first.cleared, first.next_tenant) == (1000, calendar_people.a)
    assert len(left(superuser, TABLES[function], ids)) == 1
    call(worker_engine, function, first.next_tenant)
    assert left(superuser, TABLES[function], ids) == set()


# FENCE. Wrong impl: a step that starts at the first business on every run: the businesses past
# what one run reaches would keep their rows.
@pytest.mark.parametrize("function", sorted(TABLES))
def test_the_walk_resumes_where_the_last_run_stopped(
    calendar_people: People,
    superuser: Engine,
    businesses_ahead: int,
    monkeypatch: pytest.MonkeyPatch,
    function: str,
) -> None:
    ids = seed_expired(calendar_people, function, 1)
    monkeypatch.setattr(retention, "MAX_BATCHES", 1)
    with jobs_as_the_worker():
        for _ in range(-(-businesses_ahead // 200) + 1):
            retention.sweep()
    assert left(superuser, TABLES[function], ids) == set()


# FENCE. Wrong impl: the caller's business not restored: a later statement in its transaction would
# run as the last business the walk visited.
@pytest.mark.parametrize("function", sorted(TABLES))
def test_the_callers_business_is_restored(
    calendar_people: People, worker_engine: Engine, function: str
) -> None:
    mine = str(uuid.uuid4())
    with worker_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": mine})
        conn.execute(text(f"SELECT * FROM {function}(NULL)")).one()
        assert conn.scalar(text("SELECT current_setting('app.tenant_id', true)")) == mine


# FENCE. Each body's one DELETE, whole. Wrong impl: the due rows picked in a CTE or an outer query
# and locked after it (a busy time a sync moved later in between would be deleted, and its slot
# opened); a filter on calendar_connection_id, which misses a Google row from before 0109; a LIMIT
# that ignores what the call already deleted.
def test_each_delete_checks_its_conditions_in_the_select_that_locks(migrate_engine: Engine) -> None:
    def delete(table: str, conditions: str, column: str) -> str:
        return (
            f"DELETE FROM {table} e WHERE e.tenant_id = v_t AND e.id = ANY(ARRAY("
            f" SELECT x.id FROM {table} x WHERE x.tenant_id = v_t {conditions}"
            f" ORDER BY x.{column} LIMIT 1000 - cleared FOR UPDATE SKIP LOCKED))"
        )

    with migrate_engine.connect() as conn:
        sources = definitions(conn)
    found = {
        name: [s for s in statements(sources[name]) if s.startswith("DELETE")] for name in TABLES
    }
    assert found == {
        BUSY: [delete("time_off", "AND x.source = 'google' AND x.ends_at <= now()", "ends_at")],
        ATTEMPTS: [
            delete("google_calendar_oauth_attempts", "AND x.expires_at <= now()", "expires_at")
        ],
    }
