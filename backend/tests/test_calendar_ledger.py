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
from tests.conftest import People, member_id, migrate_tenant_context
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
    zero = {"entries": 0, "disabled": 0, "purged": 0, "already": 0, "absent": 0, "restaled": 0}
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


# §7. FENCE. Wrong impls: contradictory entries applied anyway. One link in two businesses, or
# purged before it was disabled, cannot both be true: refused by name, nothing applied (exit 1).
@pytest.mark.parametrize("contradiction", ["two businesses", "purged first"])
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
    else:
        ledgered(people, connection, 2, "purged", timedelta(minutes=9))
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
    phases = sorted(
        json.loads(body)["phase"]
        for body in stored(ledger_bucket).values()
        if json.loads(body).get("connection_id") == str(connection)
    )
    assert phases == ["disabled", "purged"]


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
