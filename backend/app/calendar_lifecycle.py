"""Local calendar disconnect and member removal, in the caller's tenant transaction."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import Row, text
from sqlalchemy.orm import Session

from app.auth import SignedIn
from app.errors import ApiError


@dataclass(frozen=True)
class DisconnectResult:
    state: Literal["disconnected", "revocation_pending"]


LOCK_CONNECTION = text("""
SELECT id, state FROM google_calendar_connections
WHERE tenant_id = :tenant AND member_id = :member
FOR UPDATE
""")


def _connection(db: Session, tenant_id: UUID, member_id: UUID) -> Row[Any] | None:
    return db.execute(LOCK_CONNECTION, {"tenant": tenant_id, "member": member_id}).one_or_none()


def require_reconnect_allowed(db: Session, tenant_id: UUID, member_id: UUID) -> None:
    """Check under the membership lock at OAuth start and again at credential commit."""
    connection = _connection(db, tenant_id, member_id)
    if connection is not None and connection.state == "revocation_pending":
        raise ApiError(409, "calendar_revocation_pending")


def disconnect(current: SignedIn, member_id: UUID) -> DisconnectResult:
    """Disconnect one's own link, or another member's link as the current owner."""
    from app import time_off

    time_off.lock_bookings(current)
    members = current.db.execute(
        text("""
        SELECT id, user_id, role FROM memberships
        WHERE tenant_id = :tenant AND role <> 'removed' AND (id = :member OR user_id = :actor)
        ORDER BY id FOR UPDATE
        """),
        {"tenant": current.tenant_id, "member": member_id, "actor": current.user_id},
    ).all()
    actor = next((row for row in members if row.user_id == current.user_id), None)
    if actor is None:
        raise ApiError(401, "unauthenticated")
    member = next((row for row in members if row.id == member_id), None)
    if member is None:
        raise ApiError(404, "not_found")
    if actor.id != member.id and actor.role != "owner":
        raise ApiError(403, "owner_only")
    return _disable(current.db, current.tenant_id, member_id)


def remove_member(db: Session, tenant_id: UUID, member_id: UUID) -> None:
    """Tombstone the link after the caller locks bookings and the membership."""
    _disable(db, tenant_id, member_id)


def _disable(db: Session, tenant_id: UUID, member_id: UUID) -> DisconnectResult:
    from app import ledger  # here, not at the top: app.ledger imports this module

    connection = _connection(db, tenant_id, member_id)
    _forget_attempts(db, tenant_id, member_id)
    if connection is None or connection.state == "revoked":
        return DisconnectResult("disconnected")
    if connection.state == "revocation_pending":
        return DisconnectResult("revocation_pending")
    tombstone = _tombstone(db, tenant_id, member_id, connection.id)
    # In this transaction (an outbox): a restore must not bring the link back (design §7).
    ledger.enqueue_calendar(
        db, tenant_id, connection.id, tombstone.generation, "disabled", tombstone.disconnected_at
    )
    return DisconnectResult("revocation_pending")


def _forget_attempts(db: Session, tenant_id: UUID, member_id: UUID) -> None:
    db.execute(
        text("""
        DELETE FROM google_calendar_oauth_attempts WHERE tenant_id = :tenant AND member_id = :member
        """),
        {"tenant": tenant_id, "member": member_id},
    )


TOMBSTONE = text("""
UPDATE google_calendar_connections
SET state = 'revocation_pending', next_revoke_at = now(),
    disconnected_at = coalesce(CAST(:at AS timestamptz), now()),
    generation = coalesce(CAST(:generation AS bigint), generation + 1),
    identity_key_id = NULL, identity_wrapped_dek = NULL, identity_wrap_nonce = NULL,
    identity_payload_nonce = NULL, identity_ciphertext = NULL,
    lease_sequence = lease_sequence + 1,
    lease_id = NULL, lease_until = NULL, next_sync_at = NULL,
    scheduling_state = 'runnable', park_reason = NULL, recheck_at = NULL,
    coverage_start = NULL, coverage_end = NULL, fetch_started_at = NULL,
    last_attempt_at = NULL, last_success_at = NULL, failure_count = 0,
    failure_episode = NULL, last_notified_episode = NULL, error_category = NULL
WHERE tenant_id = :tenant AND member_id = :member AND id = :connection
RETURNING generation, disconnected_at
""")


def _tombstone(
    db: Session,
    tenant_id: UUID,
    member_id: UUID,
    connection_id: UUID,
    *,
    generation: int | None = None,
    at: datetime | None = None,
) -> Row[Any]:
    """revocation_pending, its busy times gone and the revocation due. The token envelope and its
    immutable encryption generation still bind the revocation credential; the identity envelope
    goes now, without keys (design §14). A new generation fences any sync or refresh in flight."""
    link = {"tenant": tenant_id, "member": member_id, "connection": connection_id}
    row = db.execute(TOMBSTONE, {**link, "generation": generation, "at": at}).one()
    db.execute(
        text("""
        DELETE FROM time_off WHERE tenant_id = :tenant AND member_id = :member
          AND calendar_connection_id = :connection AND source = 'google'
        """),
        link,
    )
    return row


Reapplied = Literal["absent", "already", "disabled", "purged", "unrevocable"]


def reapply_erasure(
    db: Session,
    tenant_id: UUID,
    connection_id: UUID,
    generation: int,
    phase: Literal["disabled", "purged"],
    at: datetime,
) -> Reapplied:
    """After a restore, bring one link to where its erasure ledger entry says it got (design §7),
    under the caller's booking lock, with the API and the worker stopped. disabled: tombstoned at
    that generation, the revocation due again (never proof that Google revoked it); purged: the
    revocation credential is gone too. A newer generation is a later link on the row: untouched.
    A row restored already revoked has no credential at all: it takes the ledger's generation, so
    none is used twice, and a disabled entry for it is unrevocable (the token was never in the
    backup). Every move back to a live state takes a new generation (0116 enforces it)."""
    row = db.execute(
        text("""
        SELECT member_id, state, generation FROM google_calendar_connections
        WHERE tenant_id = :tenant AND id = :connection
        FOR UPDATE
        """),
        {"tenant": tenant_id, "connection": connection_id},
    ).one_or_none()
    if row is None:
        return "absent"
    if row.generation > generation:
        return "already"
    link = {"tenant": tenant_id, "connection": connection_id, "at": at}
    if row.state == "revoked":
        # The step's times go with the generation: backfill reads them (a revoked_at older than
        # disconnected_at is no revocation of this generation, and backfill ledgers none).
        if row.generation < generation:
            db.execute(
                text("""
                UPDATE google_calendar_connections
                SET generation = :generation, disconnected_at = :at,
                    revoked_at = CASE WHEN :purged THEN :at ELSE revoked_at END
                WHERE tenant_id = :tenant AND id = :connection
                """),
                {**link, "generation": generation, "purged": phase == "purged"},
            )
            return "unrevocable" if phase == "disabled" else "already"
        if phase == "purged":  # Google confirmed it after all: its purged entry, after disabled
            db.execute(
                text("""
                UPDATE google_calendar_connections SET revoked_at = :at
                WHERE tenant_id = :tenant AND id = :connection AND revoked_at < disconnected_at
                """),
                link,
            )
        return "already"
    done: Reapplied = "already"
    if row.generation < generation or row.state != "revocation_pending":
        _forget_attempts(db, tenant_id, row.member_id)
        _tombstone(db, tenant_id, row.member_id, connection_id, generation=generation, at=at)
        done = "disabled"
    if phase == "purged":
        db.execute(
            text("""
            UPDATE google_calendar_connections
            SET state = 'revoked', revoked_at = :at, next_revoke_at = NULL,
                key_id = NULL, wrapped_dek = NULL, wrap_nonce = NULL, payload_nonce = NULL,
                ciphertext = NULL, lease_id = NULL, lease_until = NULL,
                lease_sequence = lease_sequence + 1
            WHERE tenant_id = :tenant AND id = :connection
            """),
            link,
        )
        done = "purged"
    return done


RESTALE = text("""
UPDATE google_calendar_connections
SET state = CASE WHEN state = 'fresh' THEN 'stale' ELSE state END,
    next_sync_at = CASE WHEN state IN ('initializing', 'fresh', 'stale') THEN now()
                        ELSE next_sync_at END,
    next_revoke_at = CASE WHEN state = 'revocation_pending' THEN now() ELSE next_revoke_at END,
    lease_id = NULL, lease_until = NULL, lease_sequence = lease_sequence + 1
WHERE tenant_id = :tenant AND state <> 'revoked'
RETURNING id
""")


def restale(db: Session, tenant_id: UUID) -> int:
    """After a restore: no restored snapshot or lease reopens booking (design §7). A fresh link
    goes stale until its next sync; every sync and revocation is due now. Returns the links."""
    # RETURNING, not rowcount: Session.execute gives a Result, which has none (mypy).
    return len(db.execute(RESTALE, {"tenant": tenant_id}).all())
