"""Calendar links in the erasure ledger (ZIF-65, design §7): a disconnection outlives a restore.

The restored database is this one, seeded as a backup holds it (a link still live), with the
ledger on moto holding what happened after the restore point, as test_erasure_ledger does."""

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from mypy_boto3_s3 import S3Client
from sqlalchemy import Engine, text

from app import calendar_lifecycle, ledger, storage
from app.auth import SignedIn
from app.db import tenant_context
from app.jobs import Job
from app.main import create_app
from tests.conftest import People, member_id, migrate_tenant_context, signed_in
from tests.test_booking_payments_api import run
from tests.test_calendar_db import IDENTITY, google_block, insert_attempt, insert_connection
from tests.test_calendar_db import calendar_people as calendar_people
from tests.test_erasure_ledger import last_reapply, reapply, stored
from tests.test_erasure_ledger import ledger_bucket as ledger_bucket

LINK = text("""
SELECT state, generation, disconnected_at, revoked_at, next_revoke_at <= now() AS revoke_due,
       next_sync_at <= now() AS sync_due, lease_id, ciphertext IS NOT NULL AS token,
       identity_ciphertext IS NOT NULL AS identity,
       (SELECT count(*) FROM time_off t WHERE t.calendar_connection_id = c.id) AS blocks,
       (SELECT count(*) FROM google_calendar_oauth_attempts a
        WHERE a.member_id = c.member_id) AS attempts
FROM google_calendar_connections c WHERE id = :id
""")


def live_link(people: People, migrate_engine: Engine, state: str = "fresh") -> uuid.UUID:
    """A link as a backup holds it: live, with an identity, busy times, an attempt and a lease;
    and a record newer than any --since these tests give (check_window wants one)."""
    worker = member_id(people.a, people.only_a)
    with tenant_context(people.a) as db:
        connection = insert_connection(db, people.a, worker, people.only_a)
        google_block(db, people.a, worker, connection)
        insert_attempt(db, people.a, worker, people.only_a)
        db.execute(
            text(f"""
            UPDATE google_calendar_connections SET {IDENTITY}, state = :state,
                lease_id = uuidv7(), lease_until = now() + interval '1 minute',
                last_success_at = now(), fetch_started_at = now()
            WHERE id = :id
            """),
            {"id": connection, "state": state},
        )
    with migrate_engine.begin() as conn:
        conn.execute(
            text("""
            INSERT INTO jobs (kind, dedupe_key, payload, due_at, next_attempt_at, completed_at)
            VALUES ('test.calendar_ledger', :key, '{}'::jsonb, now(), now(), now())
            """),
            {"key": str(uuid.uuid4())},
        )
    return connection


def ledgered(
    people: People, connection: uuid.UUID, generation: int, phase: ledger.Phase, ago: timedelta
) -> ledger.CalendarEntry:
    entry = ledger.CalendarEntry(people.a, connection, generation, phase, datetime.now(UTC) - ago)
    storage.ledger_write(entry.key, entry.body())
    return entry


def link(migrate_engine: Engine, people: People, connection: uuid.UUID) -> Any:
    with migrate_tenant_context(migrate_engine, people.a) as conn:
        return conn.execute(LINK, {"id": connection}).one()


def counts(**changed: int) -> dict[str, int]:
    zero = {"entries": 0, "disabled": 0, "purged": 0, "already": 0, "absent": 0}
    zero |= {"unrevocable": 0, "restaled": 0}
    return zero | changed


# §7. FENCE. Wrong impls: a disconnection with no ledger job (a restore brings the link, its busy
# times and its account back, unrecorded), and an entry from the job's payload as it is. The worker
# writes one object of ids, the generation, the phase and the time.
def test_a_disconnection_is_ledgered_by_the_worker(
    calendar_people: People, migrate_engine: Engine, ledger_bucket: S3Client
) -> None:
    people = calendar_people
    connection = live_link(people, migrate_engine)
    worker = member_id(people.a, people.only_a)
    with tenant_context(people.a) as db:
        calendar_lifecycle.disconnect(SignedIn(people.only_a, people.a, "worker", db), worker)
    run("erasure.ledger")
    at = link(migrate_engine, people, connection).disconnected_at
    entry = ledger.CalendarEntry(people.a, connection, 2, "disabled", at.astimezone(UTC))
    assert stored(ledger_bucket) == {entry.key: entry.body()}
    assert json.loads(entry.body()) == {
        "v": 1,
        "kind": "calendar_connection",
        "tenant_id": str(people.a),
        "connection_id": str(connection),
        "generation": 2,
        "phase": "disabled",
        "erased_at": at.astimezone(UTC).isoformat(),
    }
    assert ledger.name_of(entry.key) == entry.key  # ids and a time: logged as it is


# §7. FENCE. Wrong impl: a member removal that tombstones the link unrecorded (a restore would bring
# it back). Removal shares the disconnection's transition, ledger job included.
def test_a_member_removal_is_ledgered(
    calendar_people: People, migrate_engine: Engine, ledger_bucket: S3Client
) -> None:
    people = calendar_people
    connection = live_link(people, migrate_engine)
    owner = signed_in(create_app(), people.a, people.both)
    worker = member_id(people.a, people.only_a)
    response = owner.request("DELETE", f"/api/members/{worker}", json={})
    assert response.status_code == 204
    run("erasure.ledger")
    at = link(migrate_engine, people, connection).disconnected_at
    entry = ledger.CalendarEntry(people.a, connection, 2, "disabled", at.astimezone(UTC))
    assert stored(ledger_bucket) == {entry.key: entry.body()}


# §7. FENCE. Wrong impls: a reapply that reads client entries only (the restored link syncs and
# shows its account again), one that drops the revocation credential on `disabled` (never proof
# that Google revoked it), and one that is not idempotent. The link goes back to pending at the
# ledger's generation, its revocation due, its identity, busy times and attempts gone.
def test_a_restored_link_is_disconnected_again_and_its_revocation_is_due(
    calendar_people: People, migrate_engine: Engine, ledger_bucket: S3Client
) -> None:
    people = calendar_people
    connection = live_link(people, migrate_engine)
    entry = ledgered(people, connection, 2, "disabled", timedelta(minutes=5))
    assert reapply(entry.erased_at - timedelta(hours=1)) == 0
    after = link(migrate_engine, people, connection)
    assert (after.state, after.generation, after.disconnected_at) == (
        "revocation_pending",
        2,
        entry.erased_at,
    )
    assert after.revoke_due and after.token and after.lease_id is None
    assert (after.identity, after.blocks, after.attempts) == (False, 0, 0)
    assert last_reapply(migrate_engine)["calendar"] == counts(entries=1, disabled=1, restaled=1)

    assert reapply(entry.erased_at - timedelta(hours=1)) == 0
    again = link(migrate_engine, people, connection)
    assert (again.state, again.generation, again.disconnected_at) == tuple(after[:3])
    assert last_reapply(migrate_engine)["calendar"] == counts(entries=1, already=1, restaled=1)


# §7. FENCE. Wrong impls: `purged` read as `disabled` (a credential Google already revoked is kept
# and used again), and a purge that needs its `disabled` entry (a job that gave up loses it). The
# highest phase wins; the token goes.
@pytest.mark.parametrize("with_disabled", [True, False])
def test_a_purged_link_loses_its_credential(
    calendar_people: People, migrate_engine: Engine, ledger_bucket: S3Client, with_disabled: bool
) -> None:
    people = calendar_people
    connection = live_link(people, migrate_engine)
    if with_disabled:
        ledgered(people, connection, 2, "disabled", timedelta(minutes=9))
    purged = ledgered(people, connection, 2, "purged", timedelta(minutes=5))
    assert reapply(purged.erased_at - timedelta(hours=1)) == 0
    after = link(migrate_engine, people, connection)
    assert (after.state, after.generation, after.revoked_at) == ("revoked", 2, purged.erased_at)
    assert (after.token, after.identity, after.blocks, after.attempts) == (False, False, 0, 0)
    assert last_reapply(migrate_engine)["calendar"] == counts(
        entries=1 + with_disabled, disabled=int(with_disabled), purged=1
    )


# §7. GUARD. A later generation on the row is a later link (the restore point is after it): an
# older entry leaves it alone. A link the restored database never had is counted absent.
def test_an_older_generation_or_a_missing_link_is_left_alone(
    calendar_people: People, migrate_engine: Engine, ledger_bucket: S3Client
) -> None:
    people = calendar_people
    connection = live_link(people, migrate_engine, state="initializing")
    with migrate_tenant_context(migrate_engine, people.a) as conn:
        conn.execute(
            text("UPDATE google_calendar_connections SET generation = 5 WHERE id = :id"),
            {"id": connection},
        )
    entry = ledgered(people, connection, 2, "purged", timedelta(minutes=5))
    ledgered(people, uuid.uuid4(), 2, "disabled", timedelta(minutes=4))
    assert reapply(entry.erased_at - timedelta(hours=1)) == 0
    after = link(migrate_engine, people, connection)
    assert (after.state, after.generation, after.token, after.identity) == (
        "initializing",
        5,
        True,
        True,
    )
    assert last_reapply(migrate_engine)["calendar"] == counts(
        entries=2, already=1, absent=1, restaled=1
    )


# §7. FENCE. Wrong impl: a restore that keeps a link's restored status and lease. A snapshot as old
# as the backup must not reopen booking, and a lease must not hold back the next sync.
def test_a_restored_fresh_link_is_stale_until_it_syncs(
    calendar_people: People, migrate_engine: Engine, ledger_bucket: S3Client
) -> None:
    people = calendar_people
    connection = live_link(people, migrate_engine)
    assert reapply(datetime.now(UTC) - timedelta(hours=1)) == 0
    after = link(migrate_engine, people, connection)
    assert (after.state, after.lease_id, after.sync_due) == ("stale", None, True)
    assert (after.token, after.identity, after.blocks) == (True, True, 1)
    assert last_reapply(migrate_engine)["calendar"] == counts(restaled=1)


# §7. GUARD. (Disconnections seeded before the window: check_window wants the ledger to list any in
# it.) The reset keeps every other state, a parked link parked, and makes a revocation that
# was backing off due now: the restore may have lost the attempts that pushed it out.
@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        (
            "state = 'revocation_pending', disconnected_at = now() - interval '2 hours',"
            " generation = 2,"
            " next_revoke_at = now() + interval '1 hour'",
            ("revocation_pending", True, None),
        ),
        ("state = 'reconnect_required'", ("reconnect_required", None, None)),
        (
            "scheduling_state = 'parked', park_reason = 'tenant', recheck_at = now()",
            ("stale", None, "parked"),
        ),
    ],
)
def test_the_reset_keeps_other_states_and_makes_revocation_due(
    calendar_people: People,
    migrate_engine: Engine,
    ledger_bucket: S3Client,
    changes: str,
    expected: tuple[Any, ...],
) -> None:
    people = calendar_people
    connection = live_link(people, migrate_engine)
    with migrate_tenant_context(migrate_engine, people.a) as conn:
        identity = "identity_key_id = NULL, identity_wrapped_dek = NULL,"
        identity += " identity_wrap_nonce = NULL, identity_payload_nonce = NULL,"
        identity += " identity_ciphertext = NULL,"
        conn.execute(
            text(f"UPDATE google_calendar_connections SET {identity} {changes} WHERE id = :id"),
            {"id": connection},
        )
    assert reapply(datetime.now(UTC) - timedelta(hours=1)) == 0
    with migrate_tenant_context(migrate_engine, people.a) as conn:
        after = conn.execute(
            text("""
            SELECT state, next_revoke_at <= now() AS revoke_due, lease_id,
                   scheduling_state, park_reason
            FROM google_calendar_connections WHERE id = :id
            """),
            {"id": connection},
        ).one()
    state, revoke_due, parked = expected
    assert (after.state, after.revoke_due, after.lease_id) == (state, revoke_due, None)
    assert after.scheduling_state == (parked or "runnable")


# §7. FENCE. Wrong impls: a restored revoked row left at its older generation (a reconnect would
# then take generations the ledger already names, and a later restore would refuse the run or drop
# a token Google never revoked), and a lost grant reported as done. The row takes the ledger's
# generation; a disabled entry with no purge is unrevocable, logged by connection for §7's
# escalation; with its purge it is done. Its times move with it: backfill ledgers no false purge.
@pytest.mark.parametrize("with_purge", [False, True])
def test_a_restored_revoked_row_takes_the_ledger_s_generation(
    calendar_people: People,
    migrate_engine: Engine,
    ledger_bucket: S3Client,
    caplog: pytest.LogCaptureFixture,
    with_purge: bool,
) -> None:
    people = calendar_people
    connection = live_link(people, migrate_engine)
    with migrate_tenant_context(migrate_engine, people.a) as conn:
        conn.execute(
            text("""
            UPDATE google_calendar_connections
            SET state = 'revoked', disconnected_at = now() - interval '2 hours',
                revoked_at = now() - interval '2 hours', generation = 2,
                lease_id = NULL, lease_until = NULL, key_id = NULL, wrapped_dek = NULL,
                wrap_nonce = NULL, payload_nonce = NULL, ciphertext = NULL,
                identity_key_id = NULL, identity_wrapped_dek = NULL, identity_wrap_nonce = NULL,
                identity_payload_nonce = NULL, identity_ciphertext = NULL
            WHERE id = :id
            """),
            {"id": connection},
        )
    entry = ledgered(people, connection, 4, "disabled", timedelta(minutes=5))
    if with_purge:
        ledgered(people, connection, 4, "purged", timedelta(minutes=4))
    assert reapply(entry.erased_at - timedelta(hours=1)) == 0
    after = link(migrate_engine, people, connection)
    assert (after.state, after.generation) == ("revoked", 4)
    lost = "calendar grant not revocable after a restore"
    assert (lost in caplog.text) is not with_purge
    assert last_reapply(migrate_engine)["calendar"] == (
        counts(entries=2, already=2) if with_purge else counts(entries=1, unrevocable=1)
    )

    # A backfill reaching gen 2's revocation ledgers no purge of gen 4 unless Google confirmed one:
    # a false purged(4) would turn the next restore's unrevocable into already, silently.
    since = datetime.now(UTC) - timedelta(hours=3)
    assert ledger.main(["backfill", "--since", since.isoformat()]) == 0
    with migrate_engine.begin() as conn:
        queued = conn.execute(
            text("""
            SELECT payload ->> 'phase' AS phase, (payload ->> 'generation')::int AS generation
            FROM jobs WHERE kind = 'erasure.ledger' AND completed_at IS NULL
              AND payload ->> 'connection_id' = :id
            """),
            {"id": str(connection)},
        ).all()
    assert sorted(map(tuple, queued)) == (
        [("disabled", 4), ("purged", 4)] if with_purge else [("disabled", 4)]
    )


# §7. FENCE. Wrong impls: contradictory entries applied anyway. One link in two businesses, or
# purged before it was disabled, cannot both be true: refused by name, nothing applied (exit 1).
@pytest.mark.parametrize("contradiction", ["two businesses", "purged first", "purged twice"])
def test_contradictory_calendar_entries_are_refused(
    calendar_people: People,
    migrate_engine: Engine,
    ledger_bucket: S3Client,
    caplog: pytest.LogCaptureFixture,
    contradiction: str,
) -> None:
    people = calendar_people
    connection = live_link(people, migrate_engine)
    first = ledgered(people, connection, 2, "disabled", timedelta(minutes=5))
    if contradiction == "two businesses":
        other = ledger.CalendarEntry(people.b, connection, 3, "disabled", first.erased_at)
        storage.ledger_write(other.key, other.body())
    elif contradiction == "purged first":
        ledgered(people, connection, 2, "purged", timedelta(minutes=9))
    else:
        ledgered(people, connection, 2, "purged", timedelta(minutes=4))
        ledgered(people, connection, 2, "purged", timedelta(minutes=3))
    assert reapply(first.erased_at - timedelta(hours=1)) == 1
    assert "ledger entry refused" in caplog.text
    assert link(migrate_engine, people, connection).state == "fresh"


# §7. FENCE. Wrong impl: client entries taken as evidence for the calendar. The restored database
# records a disconnection in the window that the listing lacks: a wrong bucket or key, refused.
def test_a_listing_without_the_database_s_disconnections_is_refused(
    calendar_people: People, migrate_engine: Engine, ledger_bucket: S3Client
) -> None:
    people = calendar_people
    connection = live_link(people, migrate_engine)
    since = datetime.now(UTC) - timedelta(hours=1)
    worker = member_id(people.a, people.only_a)
    with tenant_context(people.a) as db:  # recorded by the database, absent from this bucket
        calendar_lifecycle.disconnect(SignedIn(people.only_a, people.a, "worker", db), worker)
    assert reapply(since) == 1
    at = link(migrate_engine, people, connection).disconnected_at
    entry = ledger.CalendarEntry(people.a, connection, 2, "disabled", at)
    storage.ledger_write(entry.key, entry.body())
    assert reapply(since) == 0


# §7. FENCE. Wrong impl: a backfill of clients only. A link's steps since --since are queued from
# the row's own disconnected_at and revoked_at, which outlive the credential.
def test_backfill_queues_a_link_s_steps(
    calendar_people: People, migrate_engine: Engine, ledger_bucket: S3Client
) -> None:
    people = calendar_people
    connection = live_link(people, migrate_engine)
    since = datetime.now(UTC) - timedelta(minutes=1)
    with migrate_tenant_context(migrate_engine, people.a) as conn:
        conn.execute(
            text("""
            UPDATE google_calendar_connections
            SET state = 'revoked', disconnected_at = now(), revoked_at = now(),
                next_revoke_at = NULL, generation = 2, lease_id = NULL, lease_until = NULL,
                key_id = NULL, wrapped_dek = NULL, wrap_nonce = NULL, payload_nonce = NULL,
                ciphertext = NULL, identity_key_id = NULL, identity_wrapped_dek = NULL,
                identity_wrap_nonce = NULL, identity_payload_nonce = NULL,
                identity_ciphertext = NULL
            WHERE id = :id
            """),
            {"id": connection},
        )
    assert ledger.main(["backfill", "--since", since.isoformat()]) == 0
    run("erasure.ledger")
    with migrate_tenant_context(migrate_engine, people.a) as conn:
        row = conn.execute(
            text("""
            SELECT disconnected_at, revoked_at FROM google_calendar_connections WHERE id = :id
            """),
            {"id": connection},
        ).one()
    steps = [
        ledger.CalendarEntry(people.a, connection, 2, "disabled", row.disconnected_at),
        ledger.CalendarEntry(people.a, connection, 2, "purged", row.revoked_at),
    ]
    mine = {k for k in stored(ledger_bucket) if str(connection) in k}
    assert mine == {step.key for step in steps}
    assert ledger.main(["backfill", "--since", since.isoformat()]) == 0  # again: nothing new
    run("erasure.ledger")
    assert {k for k in stored(ledger_bucket) if str(connection) in k} == mine


# §7. GUARD. A calendar entry that is not one (a generation that is not a positive integer, an
# unknown phase) writes nothing: the job fails rather than ledgering something else.
@pytest.mark.parametrize(
    "change", [{"generation": "2"}, {"generation": 0}, {"generation": True}, {"phase": "done"}]
)
def test_anything_but_a_calendar_erasure_writes_nothing(
    ledger_bucket: S3Client, change: dict[str, Any]
) -> None:
    payload = ledger.CalendarEntry(
        uuid.uuid4(), uuid.uuid4(), 2, "disabled", datetime.now(UTC)
    ).payload()
    with pytest.raises(ValueError):
        ledger.record(Job(uuid.uuid4(), "erasure.ledger", None, {**payload, **change}))
    assert stored(ledger_bucket) == {}
