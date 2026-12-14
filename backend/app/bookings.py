"""POST /api/public/businesses/{tenant_id}/services/{service_id}/bookings (ZIF-51): a client picks
a service and a free slot and books it as a guest.

The database - not this route - is what keeps two clients from holding the same worker at the same
time: migration 0026's ex_bookings_worker_overlap. Every writer of `bookings` must take
`pg_advisory_xact_lock(51, hashtext(tenant))` as its transaction's first statement, or an EXCLUDE
constraint's lack of a speculative-insertion path lets two concurrent identical inserts deadlock
each other (about 9% of losers, measured). See CONTRIBUTING.md "Bookings" and migration 0026's
comment on the constraint.
"""

import hashlib
import json
import logging
import secrets
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal, NamedTuple, Self
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Query, Request, Response
from opentelemetry.trace import SpanKind
from psycopg.errors import ExclusionViolation, ForeignKeyViolation
from pydantic import BaseModel, Field, StringConstraints, model_validator
from sqlalchemy import Row, text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app import (
    auth,
    availability,
    business_settings,
    clients,
    entitlements,
    jobs,
    limits,
    logs,
    mail,
    members,
    passwords,
    schedule,
    tracing,
    turnstile,
)
from app import time_off as time_off_module
from app.business_settings import Locale
from app.clients import ClientName, Phone, PolicyVersion, Purpose
from app.currencies import Currency
from app.db import SessionLocal, count_after_commit, join_tenant, tenant_context
from app.errors import CLIENT_ERASED, CLIENT_NAME, ApiError, Error
from app.services import STRICT, DescriptionText, Price, multiline

logger = logging.getLogger(__name__)

IP_LIMIT, BUSINESS_IP_LIMIT, EMAIL_LIMIT, LIMIT_WINDOW = 30, 10, 5, timedelta(hours=1)
# Against mail bombing and address farming: one address, every business together. The key name
# `booking_verify` is kept from ZIF-117 so live counters carry over.
ADDRESS_LIMIT = 10
# ZB-05: bookings placed at one business in LIMIT_WINDOW by bookers whose address no session
# proves, whatever their address or IP. Over it, guest bookings there pause for the rest of the
# window and the owners are told once (flood()).
UNPROVEN_PER_BUSINESS_HOUR = 20
# ZIF-51's own key in app/schedule.py's ticket-number advisory lock convention (OPENING_LOCK = 105):
# disjoint first arguments, so the two locks can never collide.
LOCK_KEY = 51
OVERLAP = "ex_bookings_worker_overlap"  # migration 0026; answered with 409 slot_taken
MAX_AGENDA_WINDOW = timedelta(days=8)  # a 7-day local week across a clock change is 7d +- 1h


class BookingIn(BaseModel):
    # Field by field: nothing a client sends can name a business, a currency, a price, a status,
    # a source or a platform account. There is no user_id field here and never will be. (The
    # currency the page SHOWED rides the query, create()'s shown_currency: compared, never stored.)
    model_config = STRICT  # app.services.STRICT: strict=True, extra="forbid"
    # time_off.Instant, NEVER a bare AwareDatetime. Two independent reasons, each fatal:
    #   * {"starts_at": "0001-01-01T00:00:00+00:00"} makes astimezone() raise OverflowError, which
    #     nothing catches, on the first PUBLIC WRITE path in the product - an unauthenticated 500
    #     with a stack trace. Instant's utc() checks 2000 <= year <= 2999 FIRST.
    #   * Under STRICT (strict=True) FastAPI validates in PYTHON mode, which refuses strings, so a
    #     bare AwareDatetime 422s EVERY booking. Instant carries Field(strict=False) and fixes both.
    starts_at: time_off_module.Instant  # the UTC instant the public GET offered, exactly
    # Also strict=False. BookingIn is the repo's first strict model with a UUID field.
    member_id: Annotated[UUID, Field(strict=False)] | None = None  # None: "anyone"
    name: ClientName  # app.clients.ClientName
    email: passwords.Email  # required: ZIF-53 has to reach this person
    phone: Phone  # required (ZIF-152); book_online stores it as E.164
    locale: Locale | None = None
    policy_version: PolicyVersion  # the CONSENT wording version; validated by texts_for()
    consents: dict[Purpose, bool] = Field(default_factory=dict)
    turnstile_token: Annotated[str, StringConstraints(max_length=2048)] | None = None
    # A body bound only: the real check is message_text(), so the 422 names the field.
    message: Annotated[str, StringConstraints(max_length=4000)] | None = None
    # ZIF-158. Required while the service has a payment step (payments.rule_for), refused while it
    # has none, and one of the kinds its rule offers (KINDS, ZIF-62).
    payment: Literal["check", "pay"] | None = None


class PaymentStart(BaseModel):
    """What the browser needs to finish a payment step. The client_secret is Stripe's, handed on
    and never stored, logged or put in a job; this and the resume answer are the only places it
    appears (tests/test_openapi.py)."""

    client_secret: str
    type: Literal["payment", "setup"]
    expires_at: datetime  # the checkout hold ends then


class PaymentStep(NamedTuple):
    """A booking's payment step (ZIF-62, app.payments.rule_for): the account it is paid on, the
    service's rule, snapshotted on the booking, and what a `pay` charges."""

    account: str
    rule: str  # a KINDS key: choice, deposit or prepaid
    due_minor: int
    source: str  # ZIF-80: the booking's source, which picks the plan's platform fee


# The kinds of payment each rule lets the client pick: a card check only while paying in full is the
# alternative, since a check holds the full price.
KINDS: dict[str, tuple[str, ...]] = {
    "choice": ("check", "pay"),
    "deposit": ("pay",),
    "prepaid": ("pay",),
}


class BookingCore(BaseModel):
    id: UUID
    # "pending", "confirmed" or, while the card is being checked, "awaiting_payment"; the payment
    # sync also answers "expired" for a checkout hold that ran out before the sweep got to it
    status: str
    starts_at: datetime
    ends_at: datetime
    duration_minutes: int
    service_name: dict[str, str]  # all three locales, as snapshotted
    price: Price  # app.services.Price
    worker_id: UUID  # memberships.id, as the public GET already publishes
    worker_display_name: str | None
    cancellation_policy_text: str | None


class BookingOut(BookingCore):
    payment: PaymentStart | None = None
    # Whether this request's own live session proved the email, so the booking was recorded as
    # placed by that account (ZIF-146): the booking page then offers no "save your details". It
    # answers only the browser that sent the request, about its own session.
    placed_by_account: bool = False


@dataclass(frozen=True)
class Account:
    """A live session on this request and its holder's VERIFIED account email (an emailed sign-up or
    invite link proved it; only the first-run admin's and the admin CLI's are typed by an
    operator). kind and id_hash let the booking transaction re-confirm the session (held())."""

    user_id: UUID
    email: str
    kind: Literal["account", "business"]
    id_hash: bytes


def accounts(request: Request) -> list[Account]:
    """Every live session on this request, the account session first (ZIF-146): a booking is proven
    by whichever one's verified email equals the typed one, never by cookie order. Its own
    transaction, like app.auth.signed_in: the path's business is not the session's business, and
    users' policy shows a user only through a membership in the CURRENT tenant, so a business
    session's email is read under its own tenant and never under the path's; an account session's
    comes from resolve_account_session, which reads users as its owner (a person with no business
    has no tenant at all, ZIF-146).

    CALL IT AT STEP 0, BEFORE tenant_context IS OPENED, and let this transaction CLOSE first.
    app/auth.py:187-201 closes its own transaction before opening the endpoint's for the same
    reason. Calling it inside the booking transaction holds a SECOND pooled connection for the whole
    life of a transaction that is holding services FOR SHARE; at pool_size 5 with max_overflow 10
    against a 40-thread pool, about 15 concurrent bookings deadlock on CONNECTION CHECKOUT, each
    holding its connection until the pool timeout fails it as 503 busy (app/main.py, ZB-16).
    """
    found: list[Account] = []
    account_token = request.cookies.get(auth.ACCOUNT_COOKIE)
    business_token = request.cookies.get(auth.COOKIE)
    if not account_token and not business_token:
        return found
    with SessionLocal.begin() as session:
        if account_token:
            id_hash = auth.hash_token(account_token)
            row = session.execute(
                text("SELECT user_id, email FROM resolve_account_session(:h)"), {"h": id_hash}
            ).first()
            if row is not None:
                found.append(Account(row.user_id, row.email, "account", id_hash))
        if business_token:
            id_hash = auth.hash_token(business_token)
            row = session.execute(
                auth.RESOLVE,
                {"id_hash": id_hash, "idle": auth.IDLE, "touch_every": auth.TOUCH_EVERY},
            ).first()
            if row is not None:
                join_tenant(session, row.tenant_id)
                email = session.scalar(
                    text("SELECT email FROM users WHERE id = :id"), {"id": row.user_id}
                )
                if email is not None:
                    found.append(Account(row.user_id, email, "business", id_hash))
    return found


# The proving session, re-confirmed inside the booking transaction and held FOR KEY SHARE to its
# end (ZIF-146): a sign-out, password reset or erasure (ZIF-58) that deletes it either waits for
# this booking to commit, and then clears what it linked, or has already committed, and this
# booking is refused. FOR KEY SHARE, not FOR SHARE: both make a DELETE wait, but FOR SHARE would
# also make the person's other requests wait on this booking, as resolving a session updates its
# last_seen_at. Lock order: the session, then clients (find_or_create).
HOLD_ACCOUNT = text("SELECT hold_account_session(:h)")
HOLD_BUSINESS = text("""
SELECT user_id FROM sessions
WHERE id_hash = :h AND expires_at > now() AND last_seen_at > now() - :idle
FOR KEY SHARE
""")


def held(db: Session, proof: Account) -> bool:
    """Whether proof's session is still live and still its holder's, now held FOR KEY SHARE."""
    if proof.kind == "account":
        holder = db.scalar(HOLD_ACCOUNT, {"h": proof.id_hash})
    else:
        holder = db.scalar(HOLD_BUSINESS, {"h": proof.id_hash, "idle": auth.IDLE})
    return bool(holder == proof.user_id)


class Rule(NamedTuple):
    """One PATCH target: where it may come from, whether the appointment must already have
    started, and the audit action it records. The booking_events value is the target status
    itself, so there is no fourth field (0026:211-217 puts no CHECK on booking_events.event, and
    ck_bookings_status already holds the value set)."""

    sources: tuple[str, ...]
    past_only: bool  # starts_at <= now(): a merchant knows a no-show at the start time
    action: auth.Action


# The booking_events value set and its audit action, held here because migration 0026 deliberately
# put no CHECK on booking_events.event (0026:211-217). ZIF-53/ZIF-55/ZIF-7 add their own rows.
#
# "The merchant can always cancel" = from every status that still holds the slot, which is why
# `completed` is a source for cancelled_by_merchant and for no_show: `completed` does NOT leave
# OCCUPYING (app/availability.py:163), DELETE is revoked from the app role (0026:203), and without
# those sources a merchant who mis-clicks "completed" one second into a twelve-hour booking pins
# the slot inside OCCUPYING forever and destroys the no-show outcome. Every correction LEAVES the
# exclusion predicate or stays inside it, and neither conflicts.
#
# `completed -> confirmed` is the RESTORE, and it is the only exit from a mis-clicked `completed`
# that costs neither money nor truth: the other two write a false record (`no_show`) or a 100%
# refund by AC (`cancelled_by_merchant`). "Correctable" means restorable, not merely exitable.
# It carries past_only = False because past_only is a property of the TARGET and `confirmed` is
# also how a future pending is accepted; the restore is past-only anyway, through its source -
# `completed` is only reachable under `completed`'s own past_only.
#
# There is deliberately no way OUT of `no_show`. no_show FREES the slot, so `no_show -> completed`
# or `-> confirmed` is a 23P01 waiting for the merchant who corrects a mistake five minutes after
# making it, once a walk-in legitimately holds the freed slot. Whoever adds an undo must catch
# ExclusionViolation with constraint_name == OVERLAP and answer 409 slot_taken, exactly as create()
# already does. `awaiting_payment` is absent from every source list on purpose: nothing writes it
# until ZIF-7 brings the payment path that makes it reachable.
TRANSITIONS: dict[str, Rule] = {
    "confirmed": Rule(("pending", "completed"), False, "booking_confirmed"),
    "declined": Rule(("pending",), False, "booking_declined"),
    "cancelled_by_merchant": Rule(
        ("pending", "confirmed", "completed"), False, "booking_cancelled_by_merchant"
    ),
    "completed": Rule(("confirmed",), True, "booking_completed"),
    "no_show": Rule(("confirmed", "completed"), True, "booking_no_show_recorded"),
}
Target = Literal["confirmed", "declined", "cancelled_by_merchant", "completed", "no_show"]

# The endings that send a paid booking's money back (everything else keeps it: O7). The one
# definition: payments settles by it, and transition() gates by it (3d, ZB-02), so a target that
# starts refunding is the owner's on a paid booking the day it does.
REFUNDING = ("declined", "expired", "cancelled_by_merchant", "cancelled_by_client")

# Leaving `completed` is the owner's alone, whatever the target. `completed` is the one status a
# non-owner worker can reach on their OWN booking (may_manage lets the assigned worker transition
# it), and every exit from it is destructive or irreversible: `no_show` is terminal and frees the
# slot, `cancelled_by_merchant` is a 100% refund by AC, and `confirmed` un-does a settled record.
# Without this a worker could walk a past booking of theirs to `cancelled_by_merchant` and leave
# the owner with no route back at all. Doing the job stays open to them: `confirmed -> completed`
# and `confirmed -> no_show` are unaffected. A mis-click is corrected by an owner.
OWNER_ONLY_SOURCES = ("completed",)


class StatusChange(BaseModel):
    model_config = STRICT  # app.services.STRICT: strict=True, extra="forbid"
    status: Target
    message: DescriptionText | None = Field(
        default=None,
        description="Only with status `declined`: sent to the client in the decline email.",
    )

    starts_at: time_off_module.Instant | None = Field(
        default=None,
        description="Only with status `confirmed`: the start the merchant was shown. Accepting a "
        "pending request that has moved since is 409 `changed`.",
    )

    @model_validator(mode="after")
    def only_a_decline_has_a_message(self) -> Self:
        if self.message is not None and self.status != "declined":
            raise ValueError("a message goes with a decline only")
        return self

    @model_validator(mode="after")
    def only_an_accept_has_a_start(self) -> Self:
        if self.starts_at is not None and self.status != "confirmed":
            raise ValueError("a start goes with an accept only")
        return self


class BookingStatusOut(BaseModel):
    id: UUID
    status: Target


class BookingRow(BaseModel):
    """What the pending queue and the agenda both say about a booking. No client email or phone:
    a list never carries them (the detail does)."""

    id: UUID
    starts_at: datetime
    ends_at: datetime
    service_id: UUID
    service_name: dict[str, str]  # all three locales, as snapshotted
    price: Price  # app.services.Price
    worker_id: UUID
    worker_display_name: str | None
    client_id: UUID
    client_name: str = Field(description=CLIENT_NAME)
    client_erased: bool = Field(description=CLIENT_ERASED)
    created_at: datetime  # "booked online 2 hours ago"


class PaymentFees(BaseModel):
    """ZIF-80: every fee on the charge. Stripe's is null until its balance transaction reports it,
    and so is what the business receives (the amount less both fees, before any refund)."""

    stripe_fee_minor: int | None
    application_fee_minor: int
    net_minor: int | None


class PaymentFact(BaseModel):
    kind: Literal["check", "pay"]
    status: Literal["open", "checked", "paid", "canceled"]
    amount_minor: int
    currency: str
    refunded_minor: int
    refund_failed: bool  # Stripe could not send the refund: the business resolves it in Stripe
    fees: PaymentFees | None  # owners only (ZIF-80): null for a worker


class PendingOut(BookingRow):
    expires_at: datetime  # NOT NULL for every pending: ck_bookings_expires_at
    # ZB-02: the live payment, as the detail shows it. A paid one is refunded in full by a decline,
    # which is then the owner's; a checked card is not a payment.
    payment: PaymentFact | None


class BookingFacts(BookingRow):
    expires_at: datetime | None  # set while a hold is live; null once settled
    status: str
    source: str  # booking_page, merchant (a walk-in) or marketplace


class AgendaOut(BookingFacts):
    # ZIF-174: the gap the service keeps after this booking, as availability computes it today (the
    # service's own buffer, else the business's percentage of the booking's length), so the
    # calendar draws it as part of the booking, not as free time. 0 for a booking availability does
    # not count (a no-show). Not snapshotted: a buffer is a scheduling rule, not evidence.
    buffer_minutes: int


class EventOut(BaseModel):
    event: str
    at: datetime
    actor: Literal["client", "team", "system"]
    actor_name: str | None  # null: a removed member with no display name, or a pre-0033 team event
    details: dict[str, Any] | None


class BookingDetailOut(BookingFacts):
    client_email: str | None
    client_phone: str | None
    client_message: str | None
    client_note: str | None
    decline_message: str | None
    cancellation_policy_text: str | None
    reschedule_count: int
    max_reschedules: int
    # A lapsed hold nobody has swept yet still reads status `pending`; this says it is over, so the
    # panel never offers Accept on it (PATCH would 409).
    expired: bool
    payment: PaymentFact | None  # the live payment, else the newest
    # ZIF-62. The booking's payment rule and what it asked online, as fixed when it was placed; both
    # null for a booking placed with no payment step. A deposit's rest, price minus payment_due, is
    # paid at the appointment.
    payment_rule: Literal["choice", "deposit", "prepaid"] | None
    payment_due: Price | None
    history: list[EventOut]


LOCK = text("SELECT pg_advisory_xact_lock(:key, hashtext(current_setting('app.tenant_id')))")

SERVICE = text("""
SELECT now() AS now, name, price_amount_minor, price_currency, duration_minutes, buffer_minutes,
       payment_rule, deposit_pct
FROM services
WHERE id = :service_id AND archived_at IS NULL
FOR SHARE
""")

# Leftover booking_holds rows: dead once their 24h link would have expired.
SWEEP_HOLDS = text("DELETE FROM booking_holds WHERE created_at <= now() - interval '24 hours'")

# ZIF-122. Shared by create() and the worker's sweep(): the event rides the same statement, so no
# path can expire a booking without recording it. now() is the transaction's clock, as :now was.
EXPIRE = text("""
WITH gone AS (
  UPDATE bookings SET status = 'expired'
  WHERE status = ANY(CAST(:expiring AS text[])) AND expires_at <= now()
  RETURNING tenant_id, id)
INSERT INTO booking_events (tenant_id, booking_id, event)
SELECT tenant_id, id, 'expired' FROM gone
RETURNING 1
""")

# ZIF-158. One booking's checkout hold given back at once: a failed Stripe call, a client who
# changes the time. Qualified, so a check that landed in between (status no longer
# awaiting_payment) is left alone: the caller reads "no row" as "settled".
EXPIRE_ONE = text("""
WITH gone AS (
  UPDATE bookings SET status = 'expired'
  WHERE id = :id AND status = 'awaiting_payment'
  RETURNING tenant_id, id)
INSERT INTO booking_events (tenant_id, booking_id, event)
SELECT tenant_id, id, 'expired' FROM gone
RETURNING 1
""")

# ZIF-158. A card check lands: the booking becomes what the business's settings make a new request.
# `expires_at > now()` is the checkout hold's own deadline; a check that lands after it books
# nothing (the caller releases it). auto_confirm_at_booking is the snapshot taken at placement
# (O5); the pending TTL is read now, since the pending is born here. status and expires_at are
# UPDATE-granted since 0027.
PAID = text("""
UPDATE bookings
SET status = CASE WHEN auto_confirm_at_booking THEN 'confirmed' ELSE 'pending' END,
    expires_at = CASE WHEN auto_confirm_at_booking THEN NULL
                      ELSE now() + make_interval(hours => :pending_ttl_hours) END
WHERE id = :id AND status = 'awaiting_payment' AND expires_at > now()
RETURNING id, status, starts_at, worker_id, now() AS now
""")

# What max_pending_per_email caps: live pendings, plus (ZIF-115, owner ruling 2026-10-08) upcoming
# bookings the booking page auto-confirmed. Those are born with no TTL, so without the second arm
# auto_confirm left one address uncapped. A booking the merchant accepted or made does not count,
# so auto_confirm off behaves as before; the refusal stays the generic 429.
# One row per counted booking, with the address of the request that placed it: its `created`
# event's ip, from auth.origin like the one book_online compares it with (ZB-19).
PENDING_COUNT = text("""
SELECT host(e.ip) FROM bookings b
LEFT JOIN booking_events e
  ON e.tenant_id = b.tenant_id AND e.booking_id = b.id AND e.event = 'created'
WHERE b.client_id = :client_id
  AND ((b.status = ANY(CAST(:expiring AS text[])) AND b.expires_at > :now)
       OR (b.status = 'confirmed' AND b.auto_confirm_at_booking AND b.source = 'booking_page'
           AND b.starts_at > :now))
""")
# ZB-19. max_pending_per_email counts per address and requester IP (the booking IP key's bucket),
# so one requester's pendings never lock an address out of a business for everyone else; all IPs
# together hold at most this many times the setting.
PENDING_ACROSS_IPS = 3

INSERT_BOOKING = text("""
INSERT INTO bookings (
  tenant_id, client_id, worker_id, service_id, starts_at, ends_at, status, expires_at, source,
  service_name, price_amount_minor, price_currency, duration_minutes, cancellation_policy_text,
  auto_confirm_at_booking, worker_display_name, free_cancellation_hours, reschedule_cutoff_hours,
  original_starts_at, earliest_starts_at, max_reschedules,
  client_name, client_phone, client_message, checkout_hash, booked_as,
  payment_rule, payment_due_minor)
VALUES (
  current_setting('app.tenant_id')::uuid, :client_id, :worker_id, :service_id,
  :starts_at, :starts_at + make_interval(mins => :duration_minutes), :status, :expires_at,
  :source, CAST(:service_name AS jsonb), :price_amount_minor, :price_currency, :duration_minutes,
  :cancellation_policy_text, :auto_confirm_at_booking, :worker_display_name,
  :free_cancellation_hours, :reschedule_cutoff_hours,
  -- ZIF-54 (D8). Both snapshotted = the insert's own starts_at, never re-read afterwards.
  :starts_at, :starts_at, :max_reschedules,
  :client_name, :client_phone, :client_message, :checkout_hash,
  -- ZIF-146: the account whose live session proved this booking; never from a body, NULL for a
  -- guest or a merchant. Personal data: no merchant query selects it.
  :booked_as,
  -- ZIF-62: the payment step's rule and amount, NULL for a booking with none.
  :payment_rule, :payment_due_minor)
RETURNING id, status, starts_at, ends_at
""")

INSERT_EVENT = text("""
INSERT INTO booking_events (tenant_id, booking_id, event, ip, user_agent, policy_version,
                            consent_purposes, actor_user_id, details)
VALUES (current_setting('app.tenant_id')::uuid, :booking_id, :event, CAST(:ip AS inet),
        :user_agent, :policy_version, CAST(:consent_purposes AS jsonb), :actor_user_id,
        CAST(:details AS jsonb))
""")

# The columns QUEUE and RANGE share, so the two lists can never drift apart. An erased client's
# name is '' and the erasure blanks its bookings' snapshot (ZIF-58), so client_name is '' exactly
# when client_erased is true, with no CASE.
LIST_COLUMNS = """
b.id, b.starts_at, b.ends_at, b.service_id, b.service_name,
jsonb_build_object('amount_minor', b.price_amount_minor, 'currency', b.price_currency) AS price,
b.worker_id, b.worker_display_name, b.client_id, coalesce(b.client_name, c.name) AS client_name,
c.erased_at IS NOT NULL AS client_erased, b.created_at
"""

# A booking's payment `p` as PaymentFact reads it, for the detail and the queue alike.
PAYMENT_COLUMNS = """
p.kind AS payment_kind, p.status AS payment_status, p.amount_minor AS payment_amount_minor,
p.currency AS payment_currency, p.refunded_minor AS payment_refunded_minor,
p.refund_failed_at IS NOT NULL AS payment_refund_failed,
p.stripe_fee_minor AS payment_stripe_fee_minor,
p.application_fee_minor AS payment_application_fee_minor
"""

# ponytail: limit=50 (100 max) with no cursor, so a business holding more live pendings than that
# sees only the soonest ones and the tail stays invisible until the TTL thins it. Bounded by
# pending_ttl_hours x arrival rate, capped per address by max_pending_per_email. The upgrade is a
# (starts_at, id) cursor exactly like app/clients.py:63 - no schema change, no new index.
#
# No starts_at filter, deliberately (rejected review finding): a pending whose appointment time has
# already passed stays in the queue and, soonest-first, sorts to the top. The merchant must still be
# able to settle it rather than have it vanish until the TTL, and recording a booking whose time has
# passed is a case migration 0026 explicitly supports (its walk-in comment, 0026:159-171). Top of
# the list is the right urgency order for it.
#
# ZB-02: each request carries its live payment, so the panel knows a paid one before offering a
# decline. A plain join, not DETAIL's lateral: uq_booking_payments_live (0044) allows one payment
# per booking that is not canceled, so it adds no row, and a pending request's money is that one.
QUEUE = text(f"""
SELECT {LIST_COLUMNS}, b.expires_at, {PAYMENT_COLUMNS}
FROM bookings b
JOIN clients c ON c.tenant_id = b.tenant_id AND c.id = b.client_id
LEFT JOIN booking_payments p
  ON p.tenant_id = b.tenant_id AND p.booking_id = b.id AND p.status <> 'canceled'
WHERE b.status = 'pending' AND b.expires_at > now()
  AND (:everyone OR b.worker_id = (SELECT id FROM memberships WHERE user_id = :me))
ORDER BY b.starts_at, b.id
LIMIT :limit
""")

# ZIF-57. The agenda: bookings overlapping [from, to), half-open on both sides.
#  * `starts_at > :from - 12 hours` is the look-back ck_bookings_at_most_12_hours (0026:91) gives:
#    with `ends_at > :from` strict and the CHECK `<=`, a booking that overlaps :from started no
#    earlier than 12 hours before it. Zero margin, on purpose: it is exactly the CHECK.
#  * The statuses are the occupying four plus no_show (an outcome the day still shows); declined,
#    expired and both cancellations are history, not agenda.
#  * A lapsed hold nobody has swept yet is hidden, as QUEUE and availability.BOOKED hide it.
#  * The visibility clause is QUEUE's verbatim, so the two lists and PATCH agree on who sees what.
# ponytail: no limit or cursor. The 8-day span cap is the bound (one worker's day holds a few dozen
# bookings at most); the upgrade is a (starts_at, id) cursor like app/clients.py:63.
RANGE = text(f"""
SELECT {LIST_COLUMNS}, b.expires_at, b.status, b.source, s.buffer_minutes AS service_buffer
FROM bookings b
JOIN clients c ON c.tenant_id = b.tenant_id AND c.id = b.client_id
JOIN services s ON s.tenant_id = b.tenant_id AND s.id = b.service_id
WHERE b.starts_at < :to AND b.ends_at > :from
  AND b.starts_at > CAST(:from AS timestamptz) - interval '12 hours'
  AND b.status = ANY(CAST(:statuses AS text[]))
  AND NOT (b.status = ANY(CAST(:expiring AS text[])) AND b.expires_at <= now())
  AND (:everyone OR b.worker_id = (SELECT id FROM memberships WHERE user_id = :me))
ORDER BY b.starts_at, b.id
""")

# One booking for its panel, any status. The worker's user_id rides along for may_manage. Never
# selects clients.internal_note (the merchant's private note about a person) and never the event
# personal data below.
DETAIL = text(f"""
SELECT {LIST_COLUMNS}, b.expires_at, b.status, b.source, wm.user_id AS worker_user_id,
       c.email AS client_email, coalesce(b.client_phone, c.phone) AS client_phone,
       b.client_message, c.client_note, b.decline_message,
       b.cancellation_policy_text, b.reschedule_count, b.max_reschedules,
       coalesce(b.status = ANY(CAST(:expiring AS text[])) AND b.expires_at <= now(), false)
         AS expired,
       {PAYMENT_COLUMNS}, b.payment_rule,
       CASE WHEN b.payment_due_minor IS NOT NULL THEN
         jsonb_build_object('amount_minor', b.payment_due_minor, 'currency', b.price_currency)
       END AS payment_due
FROM bookings b
JOIN clients c ON c.tenant_id = b.tenant_id AND c.id = b.client_id
JOIN memberships wm ON wm.tenant_id = b.tenant_id AND wm.id = b.worker_id
LEFT JOIN LATERAL (
  SELECT kind, status, amount_minor, currency, refunded_minor, refund_failed_at,
         stripe_fee_minor, application_fee_minor
  FROM booking_payments
  WHERE tenant_id = b.tenant_id AND booking_id = b.id
  ORDER BY (status <> 'canceled') DESC, created_at DESC LIMIT 1) p ON true
WHERE b.id = :id
""")

# Named columns, never SELECT *: ip, user_agent, policy_version and consent_purposes are the
# employee's and the guest's personal data (0026:219-223) and stay out of this response. The actor
# is joined to memberships by user_id (the row stays when they are removed, ZIF-112) and to users
# only through that membership. Their name is the membership's display_name; the account's name is
# a fallback only for a live member, because a business no longer reads a removed member's account
# (ZB-32, 0055). So a removed member with no display name is unnamed (null).
HISTORY = text("""
SELECT e.event, e.created_at AS at, e.actor_user_id, e.details,
       coalesce(m.display_name, u.name) AS actor_name
FROM booking_events e
LEFT JOIN memberships m ON m.tenant_id = e.tenant_id AND m.user_id = e.actor_user_id
LEFT JOIN users u ON u.id = m.user_id
WHERE e.booking_id = :id
ORDER BY e.id
""")

# The booking and who holds it. No FOR UPDATE (D5): the advisory lock and TRANSITION's own
# qualifier are what make the transition exactly-once, and locking a membership row here would
# take locks in an order CONTRIBUTING.md constrains around keep_an_owner.
BOOKING = text("""
SELECT m.user_id AS worker_user_id, b.status, b.starts_at, b.ends_at, b.worker_id, b.service_id,
       b.worker_display_name, now() AS now
FROM bookings b
JOIN memberships m ON m.tenant_id = b.tenant_id AND m.id = b.worker_id
WHERE b.id = :id
""")

# ZB-02: whether the booking holds a payment that was taken, which a decline or a cancellation
# would refund.
PAID_PAYMENT = text(
    "SELECT EXISTS (SELECT 1 FROM booking_payments WHERE booking_id = :id AND status = 'paid')"
)

# ZIF-53. Every owner plus the assigned worker, while still a member (a removed worker's past
# booking mails only the owners): the people who see the request, the same set members.may_manage
# and the pending queue use. Whether the worker may also answer it is workers_answer_requests
# (ZIF-143).
MERCHANTS = text(
    "SELECT DISTINCT user_id FROM memberships "
    "WHERE role <> 'removed' AND (role = 'owner' OR id = :worker_id)"
)


# ZB-03: client-facing booking emails a business may queue per hour, counted apart for what its own
# members trigger (merchant=True) and what clients trigger on the public routes. Staff emails are
# not counted.
CLIENT_MAIL_PER_TENANT_HOUR = 300
CLIENT_MAIL_PUBLIC_PER_TENANT_HOUR = 300


# Whether the booking's client is erased (ZIF-58).
ERASED_CLIENT = text("""
SELECT c.erased_at IS NOT NULL FROM bookings b
JOIN clients c ON c.tenant_id = b.tenant_id AND c.id = b.client_id
WHERE b.id = :id
""")


def email(
    db: Session,
    tenant_id: UUID,
    booking_id: UUID,
    template: str,
    user_id: UUID | None = None,
    *,
    key_suffix: str = "",
    extra: dict[str, str] | None = None,
    merchant: bool,
) -> bool:
    """Enqueue one booking email, in the caller's transaction. False when over the quota.

    With user_id, the email is to that merchant (ruling R1) rather than the client, and the
    dedupe key and payload carry the user_id too.

    key_suffix (ZIF-54): goes on the dedupe key, before the user_id suffix if any -- a reschedule's
    `:r{count}` so a later reschedule's confirmation email is a fresh job, not a dedupe no-op
    against an earlier one's. extra: values merged into the payload (starts_at,
    previous_starts_at); mail.send_booking's starts_at gate reads starts_at back out of it.

    merchant (ZB-03, required): True when a signed-in member's action triggered the client email,
    False for the public routes, the client's own links and payment outcomes. Each counts against
    its own per-business hourly quota and is not enqueued over it. Staff emails (user_id) are not
    counted. Counted in the caller's transaction (every caller holds the tenant's booking lock, so
    no one else waits on these keys): no second connection, and a rolled-back booking uncounts.
    """
    # ZIF-58: a mail to an erased client goes through its contact hold, bounded by the hold's
    # lifetime and by real events (an erasure, a refund's outcome); a quota that dropped it would
    # leave the person no channel, and nothing would enqueue it again.
    if user_id is None and not (
        template in mail.HOLD_TEMPLATES and db.scalar(ERASED_CLIENT, {"id": booking_id})
    ):
        source = "merchant" if merchant else "public"
        key = f"mail_tenant:{tenant_id}" if merchant else f"mail_tenant_public:{tenant_id}"
        limit = CLIENT_MAIL_PER_TENANT_HOUR if merchant else CLIENT_MAIL_PUBLIC_PER_TENANT_HOUR
        if limits.hit({key: limit}, timedelta(hours=1), db=db):
            logger.warning("client mail over quota", extra={"template": template, "source": source})
            return False
    key = f"email.booking:{tenant_id}:{booking_id}:{template}{key_suffix}"
    payload: dict[str, str] = {"booking_id": str(booking_id), "template": template}
    if extra:
        payload.update(extra)
    if user_id is not None:
        key += f":{user_id}"
        payload["user_id"] = str(user_id)
    jobs.enqueue(db, "email.booking", key, payload, tenant_id=tenant_id)
    return True


def email_merchants(
    db: Session,
    tenant_id: UUID,
    booking_id: UUID,
    worker_id: UUID,
    template: str,
    *,
    key_suffix: str = "",
    extra: dict[str, str] | None = None,
) -> None:
    """Enqueue one merchant booking email per active owner plus the assigned worker (ruling R1)."""
    for (user_id,) in db.execute(MERCHANTS, {"worker_id": worker_id}).all():
        email(
            db,
            tenant_id,
            booking_id,
            template,
            user_id=user_id,
            key_suffix=key_suffix,
            extra=extra,
            merchant=False,
        )


def remind(
    db: Session, tenant_id: UUID, booking_id: UUID, starts_at: datetime, now: datetime
) -> None:
    """Enqueue the 24h-ahead reminder, unless the start is already less than 24h away (R3) or the
    plan has no email_reminders (ZIF-78)."""
    due_at = starts_at - timedelta(hours=24)
    if due_at <= now or not entitlements.entitlements(db).flag("email_reminders"):
        return
    jobs.enqueue(
        db,
        "email.booking",
        f"email.booking:{tenant_id}:{booking_id}:booking_reminder:{starts_at.isoformat()}",
        {
            "booking_id": str(booking_id),
            "template": "booking_reminder",
            "starts_at": starts_at.isoformat(),
        },
        tenant_id=tenant_id,
        due_at=due_at,
    )


# One statement, both guards in SQL. `expires_at > now()` is the TRANSACTION's clock - the same
# now() availability.BOOKED uses (app/availability.py:175) - so the queue and this can never
# disagree. expires_at is NOT in the SET list: ck_bookings_expires_at is one-way (0026:95-100).
#
# now() is transaction_timestamp(), frozen when the transaction opens, so a request that waits on
# the tenant advisory lock compares against a clock behind wall clock: a pending that expires WHILE
# the request waits is still accepted (measured: a transaction blocked 2.7 s saw now() 2.717 s
# behind clock_timestamp()). Kept on purpose (rejected review finding): statement_timestamp() here
# would let the queue (QUEUE, availability.BOOKED and EXPIRE all use now()) and this transition
# disagree about the same booking - the exact failure the design set out to prevent - and the error
# direction is the safe one: now() <= wall clock, so a live pending is never wrongly refused.
# tests/test_bookings_approval_api.py's F3 fences exactly this convention.
# The liveness clause is `ck_bookings_expires_at`'s own shape (0026:95-100) read as a liveness
# test, not a workaround for it. For a `pending` row the CHECK makes expires_at NOT NULL, so
# ZIF-52's guard is preserved exactly; for a `confirmed` or `completed` row the clause is satisfied
# by the STATUS, whatever expires_at holds. Writing it as a bare `expires_at > now()` would be
# correct for ZIF-52 (which was gated on status = 'pending') and a bug HERE: an auto_confirm
# booking has expires_at IS NULL, `NULL > now()` is NULL, and every merchant cancellation of one
# would answer 409.
#
# REJECTED (reviewer, ZIF-55 R4): `awaiting_payment` in that array is unreachable - nothing writes
# the status until ZIF-7 - and no test covers it. It stays, deliberately: the array is a copy of
# ck_bookings_expires_at's own list (0026:95-100), and the day ZIF-7 makes the status reachable an
# array that had been trimmed to the reachable half would silently drop the liveness guard on the
# payment hold. Commentary for ZIF-7, kept in lockstep with the CHECK it mirrors.
# decline_message is set here, in the same statement: the text lands only if the qualified UPDATE
# succeeds. Safe to SET unconditionally (NULL for every other target) only because `declined` is in
# no Rule's sources, so no transition leaves a declined row and clears its message.
TRANSITION = text("""
UPDATE bookings SET status = :status, decline_message = :message
WHERE id = :id
  AND status = ANY(CAST(:allowed_from AS text[]))
  AND (status <> ALL (ARRAY['awaiting_payment', 'pending']) OR expires_at > now())
  AND (NOT :past_only OR starts_at <= now())
  AND (CAST(:seen AS timestamptz) IS NULL OR starts_at = :seen)
RETURNING id, status
""")

# ZIF-54. The two client-side writers, kept beside TRANSITION so every bookings writer lives in
# this one file. Both are D2's liveness predicate as their own qualifier -- app/booking_links.py's
# resolve() already checked it, but the UPDATE re-checks it under the row's own lock, exactly as
# TRANSITION re-checks its own source list rather than trusting the earlier SELECT.
#
# CLIENT_CANCEL never touches TRANSITIONS/Target (D10): 'cancelled_by_client' is not, and must
# never become, a merchant PATCH target (test 20).
CLIENT_CANCEL = text("""
UPDATE bookings SET status = 'cancelled_by_client'
WHERE id = :id AND starts_at > now()
  AND (status = 'confirmed' OR (status = 'pending' AND expires_at > now()))
RETURNING id, status
""")

# ZIF-58: no statement moves an erased client's booking. An erasure keeps a confirmed booking that
# has already started; moved to a later time it would be a live appointment of a client who can
# no longer be told, and that no erasure could end again. A qualifier, not a pre-check, in each of
# the three moving statements (RESCHEDULE, PENDING_MOVE, MOVE): zero rows, answered as 409.
CLIENT_NOT_ERASED = """
NOT EXISTS (SELECT 1 FROM clients c
            WHERE c.tenant_id = bookings.tenant_id AND c.id = bookings.client_id
              AND c.erased_at IS NOT NULL)"""

# ZIF-58. An erasure ends the client's live bookings before the erase core runs, which refuses a
# client that still has one. Live is the core's own test, at :at: confirmed and still to come, or
# pending or in checkout with its hold running. A checkout expires (as EXPIRE_ONE gives it back);
# the rest are cancelled by the merchant, a full refund. Each gets its event, with the erasure's
# reason and the acting member, if any (and :at, so settle knows when the erasure was). At the
# erasure's own time unless :at says otherwise: a
# re-applied erasure passes the first one's, so what it ended ends again, even a booking that has
# started since. The business is named, besides row-level security, as the erase core names it.
END_FOR_ERASURE = text("""
WITH ended AS (
  UPDATE bookings
  SET status = CASE WHEN status = 'awaiting_payment' THEN 'expired'
                    ELSE 'cancelled_by_merchant' END
  WHERE tenant_id = :tenant_id AND client_id = :client_id
    AND ((status = 'confirmed' AND starts_at > coalesce(CAST(:at AS timestamptz), now()))
         OR (status IN ('pending', 'awaiting_payment')
             AND expires_at > coalesce(CAST(:at AS timestamptz), now())))
  RETURNING tenant_id, id, status)
INSERT INTO booking_events (tenant_id, booking_id, event, actor_user_id, details)
SELECT tenant_id, id, status, :actor_user_id,
       jsonb_strip_nulls(jsonb_build_object('reason', CAST(:reason AS text),
                                            'erased_at', CAST(:at AS timestamptz)))
FROM ended
RETURNING booking_id
""")


def end_for_erasure(
    db: Session,
    tenant_id: UUID,
    client_id: UUID,
    *,
    reason: Literal["client_erased", "account_erased", "erasure_reapplied"],
    at: datetime | None = None,
    actor_user_id: UUID | None = None,
) -> list[UUID]:
    """End the client's live bookings for its erasure, in the erasure's transaction, which holds
    LOCK. Returns the ended bookings' ids; settling their money is the caller's
    (payments.settle_ended)."""
    return list(
        db.scalars(
            END_FOR_ERASURE,
            {
                "tenant_id": tenant_id,
                "client_id": client_id,
                "reason": reason,
                "at": at,
                "actor_user_id": actor_user_id,
            },
        )
    )


# earliest_starts_at = LEAST(earliest_starts_at, :new): it only ever goes down (D7/D8), and the
# CHECK pair (ck_bookings_earliest_starts_at, ck_bookings_earliest_starts_at_current) is the
# database's own backstop on that guarantee. `status = 'confirmed'` (never 'pending': D7, a
# pending booking is never rescheduled) and `reschedule_count = :seen` (the client's echo,
# re-checked under the row's own write -- test 15's fence) are both qualifiers, not pre-checks:
# a stale echo or a status this statement doesn't match updates zero rows, answered as 409.
RESCHEDULE = text(f"""
UPDATE bookings SET starts_at = :new, ends_at = :new + (ends_at - starts_at),
                    earliest_starts_at = LEAST(earliest_starts_at, :new),
                    reschedule_count = reschedule_count + 1
WHERE id = :id AND status = 'confirmed' AND reschedule_count = :seen AND {CLIENT_NOT_ERASED}
RETURNING id, starts_at, ends_at, reschedule_count
""")

# ZIF-157: a client moves a request nobody has answered. Nothing is refundable on a pending, so the
# new time is the anchor (original and earliest too; 0042's trigger allows it only while pending).
# expires_at and reschedule_count stay: a move never extends the request's life or counts against
# the confirmed allowance (ck_bookings_reschedule_count). The cap: PENDING_MOVES events.
PENDING_MOVES = 3
# ZIF-158: how long a checkout holds the slot while the client's card is checked.
AWAITING_PAYMENT_TTL = timedelta(minutes=30)
PENDING_MOVE = text(f"""
UPDATE bookings SET starts_at = :new, ends_at = :new + (ends_at - starts_at),
                    original_starts_at = :new, earliest_starts_at = :new
WHERE id = :id AND status = 'pending' AND expires_at > now() AND starts_at > now()
  AND {CLIENT_NOT_ERASED}
RETURNING id, starts_at, ends_at, reschedule_count
""")


# ZB-15: the browser that places a checkout gets a random secret in a cookie named for the booking
# (a second checkout in the same browser keeps the first's), and the booking keeps its hash. The
# payment routes need it, not just the id (app.payments._checkout).
CHECKOUT_MAX_AGE = 3600


def checkout_cookie(booking_id: UUID) -> str:
    return f"__Host-checkout-{booking_id}"


def checkout_digest(secret: str) -> bytes:
    return hashlib.sha256(secret.encode()).digest()


def by_load(
    eligible: list[UUID],
    booked_rows: list[tuple[UUID, datetime, datetime, int | None]],
    day: date,
    zone: str,
) -> list[UUID]:
    """Least loaded that day, then worker_id ascending - the tiebreak is deterministic, so
    concurrent requests for the same slot pile onto the same worker by construction."""
    load = Counter(
        m
        for m, starts_at, _ends_at, _o in booked_rows
        if starts_at.astimezone(ZoneInfo(zone)).date() == day
    )
    return sorted(eligible, key=lambda m: (load[m], m))


def place(
    db: Session,
    *,
    settings: business_settings.BusinessSettings,
    service: Row[Any],
    service_id: UUID,
    client_id: UUID,
    queue: list[UUID],
    names: dict[UUID, str | None],
    starts_at: datetime,
    status: str,
    expires_at: datetime | None,
    source: str,
    event: dict[str, Any],
    client_name: str | None = None,
    client_phone: str | None = None,
    client_message: str | None = None,
    checkout_hash: bytes | None = None,
    booked_as: UUID | None = None,
    step: PaymentStep | None = None,
    metric: dict[str, str] | None = None,
) -> tuple[Row[Any], UUID]:
    """The one insert path for a new booking (ZIF-57): the public create() and the merchant's both
    land here, so the snapshot columns and the `created` event can never drift between them.

    `queue` is the candidate order; the first worker that takes the slot wins. `event` carries the
    `created` row's ip, user_agent, policy_version, consent_purposes (ALREADY serialised, or None:
    json.dumps(None) is the jsonb literal 'null', which ck_booking_events_consent_purposes
    refuses), actor_user_id and details. Returns the row and the worker it landed on; 409
    slot_taken when every candidate is gone. The caller holds the tenant lock.
    """
    # The candidate loop: not "one retry" (§1.1). Under the tenant lock a loser acquires the lock
    # only after the winner commits, re-derives, and 409s before it gets here; the loop survives as
    # the backstop for a writer that forgot the lock (23P01) or a membership row hard-deleted
    # meanwhile (23503, B5; members.remove only ends the row now, so only a delete that bypasses
    # it, such as the migrate role, can raise it).
    booking: Row[Any] | None = None
    candidate: UUID | None = None
    while queue:
        candidate = queue.pop(0)  # popped whether it loses to a row, a 23P01 or a 23503
        try:
            with db.begin_nested():
                booking = db.execute(
                    INSERT_BOOKING,
                    {
                        "client_id": client_id,
                        "worker_id": candidate,
                        "service_id": service_id,
                        "starts_at": starts_at,
                        "duration_minutes": service.duration_minutes,
                        "status": status,
                        "expires_at": expires_at,
                        "source": source,
                        "service_name": json.dumps(service.name),
                        "price_amount_minor": service.price_amount_minor,
                        "price_currency": service.price_currency,
                        "cancellation_policy_text": settings.cancellation_policy_text or None,
                        # ZIF-55: the thresholds in force NOW, snapshotted beside the
                        # text. Never re-read at cancellation time.
                        #
                        # REJECTED (reviewer, ZIF-55 R2): a settings PUT committing
                        # between business_settings.read() above and this INSERT
                        # snapshots the PRE-change value, and no tenant advisory lock
                        # closes that window. It is not a race to fix. The pre-change
                        # value is precisely the policy the client was shown on the
                        # booking page they are submitting; snapshotting the value that
                        # replaced it a moment ago would sell them terms they never saw.
                        "free_cancellation_hours": settings.free_cancellation_hours,
                        "reschedule_cutoff_hours": settings.reschedule_cutoff_hours,
                        "max_reschedules": settings.max_reschedules,
                        "auto_confirm_at_booking": settings.auto_confirm,
                        "worker_display_name": names[candidate],
                        "client_name": client_name,
                        "client_phone": client_phone,
                        "client_message": client_message,
                        "checkout_hash": checkout_hash,
                        "booked_as": booked_as,
                        "payment_rule": step.rule if step is not None else None,
                        "payment_due_minor": step.due_minor if step is not None else None,
                    },
                ).one()
                # Inside the winning savepoint, immediately after the booking insert.
                db.execute(
                    INSERT_EVENT,
                    {
                        "booking_id": booking.id,
                        "event": "created",
                        **event,
                    },
                )
        except IntegrityError as error:
            if (
                isinstance(error.orig, ExclusionViolation)
                and error.orig.diag.constraint_name == OVERLAP
            ):
                continue  # a writer that bypassed the lock took this worker
            # B5: the member's row was hard-deleted while this request was under way (a fixture,
            # the migrate role). members.remove takes lock 51 first now (ZIF-112), so a booking
            # never races it; this branch stays for a delete that bypasses it. The candidate went
            # away - the same situation as losing the slot - not a 500.
            if (
                isinstance(error.orig, ForeignKeyViolation)
                and error.orig.diag.constraint_name == members.BOOKINGS_WORKER
            ):
                continue
            raise  # any other integrity error stays a 500
        break
    else:
        raise ApiError(409, "slot_taken")
    # mypy narrowing only: the `else` above raises, so these are bound. Stripped under
    # `python -O`, which is why nothing below may depend on this running.
    assert booking is not None and candidate is not None
    # Waits for the caller's root commit; `source` is always a caller's literal, so it stays closed.
    count_after_commit(db, tracing.BOOKINGS_CREATED, {"booking.source": source, **(metric or {})})
    return booking, candidate


# ZIF-57. The merchant's move: worker and snapshot name travel with the time, and reschedule_count
# is NOT touched (it is the client's allowance, cancellation.py's max_reschedules; the business
# moving a booking must not spend it). earliest_starts_at takes LEAST because
# ck_bookings_earliest_starts_at_current forces it when moving earlier; moving later leaves the
# refund anchor where it was. `status = 'confirmed'` is a qualifier, as RESCHEDULE's: D7.
MOVE = text(f"""
UPDATE bookings SET starts_at = :new, ends_at = :new + (ends_at - starts_at),
                    worker_id = :worker, worker_display_name = :name,
                    earliest_starts_at = LEAST(earliest_starts_at, :new)
WHERE id = :id AND status = 'confirmed' AND {CLIENT_NOT_ERASED}
RETURNING id, starts_at, ends_at, worker_id
""")

WORKER_USER = text("SELECT user_id FROM memberships WHERE id = :id")


def message_text(value: str | None) -> str | None:
    """The booker's optional message: trimmed, blank is none, else 1000 printable characters (a
    newline is fine) or 422 message_invalid. In code, not on the model: the 422 names the field."""
    text_ = (value or "").strip()
    if not text_:
        return None
    try:
        if len(text_) > 1000:
            raise ValueError("too long")
        return multiline(text_)
    except ValueError:
        raise ApiError(422, "message_invalid") from None


def announce(
    db: Session,
    tenant_id: UUID,
    booking_id: UUID,
    worker_id: UUID,
    status: str,
    starts_at: datetime,
    now: datetime,
) -> None:
    """Tell the client and the team about a booking that now stands (ZIF-53): placed, or, with a
    payment step, once the card is checked. Same session as the status write, outside any
    savepoint: a rollback of the savepoint (a lost race) drops nothing here."""
    if status == "confirmed":
        # starts_at (ZIF-54 D10): a reschedule before this runs makes it skip itself.
        if email(
            db,
            tenant_id,
            booking_id,
            "booking_confirmed",
            extra={"starts_at": starts_at.isoformat()},
            merchant=False,
        ):  # over the quota, the reminder is not queued either
            remind(db, tenant_id, booking_id, starts_at, now)
        email_merchants(db, tenant_id, booking_id, worker_id, "booking_new")
    else:
        email(db, tenant_id, booking_id, "booking_received", merchant=False)
        email_merchants(db, tenant_id, booking_id, worker_id, "booking_request")


def book_online(
    db: Session,
    *,
    tenant_id: UUID,
    service_id: UUID,
    member_id: UUID | None,
    starts_at: datetime,
    name: str,
    address: str,
    phone: str,
    locale: str | None,
    proof: Account | None,
    policy_version: str,
    consents: dict[Purpose, bool],
    origin_ip: str | None,
    user_agent: str | None,
    message: str | None,
    payment: Literal["check", "pay"] | None,
    checkout_hash: bytes,
    shown_currency: str | None = None,
) -> tuple[BookingOut, PaymentStep | None, datetime | None]:
    """A client's own booking from the booking page (create()). The caller holds the tenant lock
    (its transaction's first statement) and catches OperationalError as 503 busy.

    address: the client's email, already normalised (never `email`: that names this module's
    enqueue helper). proof: the live session whose verified email equals address, or None (a
    guest); see app.clients.find_or_create for what proven means. It is re-confirmed here, held FOR
    SHARE, before anything is written (held()): a session ended since step 0 is 401
    unauthenticated, so nothing is written under an identity that is gone.

    Returns the booking, and while the service has a payment step, the step (the Stripe account, the
    rule and the amount, snapshotted on the booking) and the hold's deadline: the booking is then
    `awaiting_payment`, keeps
    checkout_hash (ZB-15), and nobody is told yet (payments.reconcile announces it once the card
    is checked).

    shown_currency: the currency the booking page showed the price in, or None from a page that
    sends none (the previous release's). A currency change relabels the service row (0066's
    cascade), so it is compared with that row as read FOR SHARE below.
    """
    # 2. FOR SHARE is mandatory: archiving takes FOR NO KEY UPDATE and the booking's foreign
    #    key check only KEY SHARE, so without this a booking can land on a service archived
    #    concurrently. Postgres now() rides on this row and is the transaction's clock.
    row = db.execute(SERVICE, {"service_id": service_id}).first()
    if row is None:
        raise ApiError(404, "not_found")
    settings = business_settings.read(db)  # 3
    # ZIF-145. After Turnstile and the limits, so unpublished answers like unknown (F10);
    # before any write. A booking that read published=true before a concurrent unpublish
    # commits still lands: it was placed first, and the owner sees it.
    if not settings.published or business_settings.suspended(db):
        raise ApiError(404, "not_found")
    # ZIF-102. The owner changed the currency after the page showed the price: the client has not
    # seen this price, so nothing is booked and the page reloads its prices. Under the service's
    # FOR SHARE: a change committed before it is read here. A change that starts after it either
    # waits for this transaction and then finds this booking (locked_bookings), or, when it took
    # tenants before this booking's foreign key check does, deadlocks with it; Postgres then aborts
    # one of the two (this booking answers 503 busy, the change 503 busy). Neither books a price the
    # client did not see.
    if shown_currency is not None and shown_currency != row.price_currency:
        raise ApiError(409, "currency_changed")
    opening = schedule.envelope(db)  # 4: once, never per worker or per day
    hours, names = availability.candidates(db, service_id, member_id)
    candidates = sorted(hours)  # 5
    # 6. Validate the WHOLE posted map here, before any write, so a bad policy version is a
    #    422 with nothing written - regardless of whether anything was withdrawn.
    # ZB-27: the legacy version still reads back from stored rows, but a NEW booking takes only
    # the wording the booking page offers.
    clients.require_offered(policy_version, consents)
    phone = clients.e164(db, phone)  # ZIF-152: also a 422 before any write, after the 404s
    message = message_text(message)  # ZIF-157: likewise
    # ZIF-158. Before any write. The step is the business's and the service's (rule_for() fails
    # open), never the client's to skip or to ask for, and the kind is one the rule offers (ZIF-62).
    from app import payments  # here: payments imports this module

    source = "booking_page"
    step = payments.rule_for(
        payments.available(db, settings),
        payments.effective_rule(db, row.payment_rule),  # ZIF-78: what the booking snapshots
        row.deposit_pct,
        row.price_amount_minor,
        row.price_currency,
        source,
    )
    if step is not None and payment is None:
        raise ApiError(422, "payment_required")
    if payment is not None and (step is None or payment not in KINDS[step.rule]):
        raise ApiError(422, "payment_not_offered")
    proven = proof is not None
    if proof is not None and not held(db, proof):
        raise ApiError(401, "unauthenticated")
    # Consent WITHDRAWALS only; grants ride the booking_events row instead (ruling 18, §10). A guest
    # cannot withdraw anything: an unproven address says nothing about its owner, and the event
    # keeps only what was ticked.
    withdrawals: dict[Purpose, bool] = (
        {p: g for p, g in consents.items() if not g} if proven else {}
    )
    if not proven:
        consents = {p: g for p, g in consents.items() if g}
    # 7. Once, before the savepoint: the row lock this takes is what the pending cap needs,
    #    and ROLLBACK TO SAVEPOINT would release a lock taken inside one.
    found = clients.find_or_create(
        db,
        name=name,
        email=address,
        phone=phone,
        locale=locale,
        user_id=proof.user_id if proof is not None else None,
        proven=proven,
    )
    if withdrawals:  # 8: record_consents calls texts_for again - its own trust boundary
        clients.record_consents(
            db,
            client_id=found.id,
            policy_version=policy_version,
            purposes=withdrawals,
            source="booking_page",
            ip=origin_ip,
            user_agent=user_agent,
        )
    # 9. Exact under the lock, rather than best-effort: EXPIRE's now() is step 2's clock.
    db.execute(EXPIRE, {"expiring": list(availability.EXPIRING)})
    zone = settings.timezone
    day = starts_at.astimezone(ZoneInfo(zone)).date()
    first, last, earliest = availability.window(
        row.now, zone, day, day, settings.min_notice_minutes, settings.booking_horizon_days
    )
    if first > last:  # in the past, or beyond the horizon
        raise ApiError(409, "slot_unavailable")
    buffer = availability.buffer_for(row.duration_minutes, row.buffer_minutes, settings.buffer_pct)
    # 10-12. ONE implementation of "is this slot bookable" (availability.offered), never a
    #     bespoke validator: the constraint alone does not catch a buffer tail, opening
    #     hours, the worker's own hours, time off, the slot grid, min_notice, the horizon,
    #     an unassigned worker or an archived service. offered() itself no-ops (no query)
    #     when candidates is empty.
    result = availability.offered(
        db,
        members=candidates,
        hours=hours,
        opening=opening,
        settings=settings,
        first=first,
        last=last,
        earliest=earliest,
        duration=row.duration_minutes,
        buffer=buffer,
    )
    booked_rows = result.booked
    offered = result.slots
    eligible = [c for c in candidates if starts_at in offered[c]]  # keys every member
    if not eligible:
        raise ApiError(409, "slot_unavailable")
    # 13. AFTER re-derivation, never before (B6): counting before it makes 429-vs-409 an
    #     oracle for "this address books here" against a deliberately unbookable slot. Per
    #     address and IP bucket, both sides bucketed by limits.ip_key from what auth.origin
    #     gives (the event's ip is that value), under a ceiling across IPs (ZB-19).
    placed_from = db.scalars(
        PENDING_COUNT,
        {"client_id": found.id, "expiring": list(availability.EXPIRING), "now": row.now},
    ).all()
    bucket = limits.ip_key("booking", origin_ip)
    mine = sum(limits.ip_key("booking", ip) == bucket for ip in placed_from)
    if (
        mine >= settings.max_pending_per_email
        or len(placed_from) >= PENDING_ACROSS_IPS * settings.max_pending_per_email
    ):
        raise ApiError(429, "rate_limited")
    # 14. The candidate loop: not "one retry" (§1.1). Least loaded that day, then worker_id
    #     ascending - the tiebreak is deterministic, so concurrent requests for the same
    #     slot pile onto the same worker by construction. Under the tenant lock a loser
    #     acquires the lock only after the winner commits, re-derives, and 409s above; the
    #     loop survives as the backstop for a writer that forgot the lock (23P01) or a
    #     member removed concurrently (23503, B5).
    status = "confirmed" if settings.auto_confirm else "pending"
    expires_at = (
        None if status == "confirmed" else row.now + timedelta(hours=settings.pending_ttl_hours)
    )
    if step is not None:
        status, expires_at = "awaiting_payment", row.now + AWAITING_PAYMENT_TTL
    queue = by_load(eligible, booked_rows, day, zone)
    booking, candidate = place(
        db,
        settings=settings,
        service=row,
        service_id=service_id,
        client_id=found.id,
        queue=queue,
        names=names,
        starts_at=starts_at,
        status=status,
        expires_at=expires_at,
        source=source,
        client_name=name,
        client_phone=phone,
        client_message=message,
        checkout_hash=checkout_hash if step is not None else None,
        booked_as=proof.user_id if proof is not None else None,
        step=step,
        metric={"booking.proven": "true" if proven else "false"},
        event={
            "ip": origin_ip,
            "user_agent": user_agent,
            "policy_version": policy_version,
            "consent_purposes": json.dumps(consents),
            "actor_user_id": None,  # the client: nobody is signed in to act
            "details": None,
        },
    )
    if step is not None:
        assert expires_at is not None
        # The deadline job: whatever the client does or does not, an open intent is cancelled then.
        jobs.enqueue(
            db,
            "payment.settle",
            f"payment.settle:{tenant_id}:{booking.id}:awaiting_payment",
            {"booking_id": str(booking.id)},
            tenant_id=tenant_id,
            due_at=expires_at,
        )
    else:
        announce(db, tenant_id, booking.id, candidate, status, booking.starts_at, row.now)
    out = BookingOut(
        id=booking.id,
        status=booking.status,
        starts_at=booking.starts_at,
        ends_at=booking.ends_at,
        duration_minutes=row.duration_minutes,
        service_name=row.name,
        price=Price(amount_minor=row.price_amount_minor, currency=row.price_currency),
        worker_id=candidate,
        worker_display_name=names[candidate],
        cancellation_policy_text=settings.cancellation_policy_text or None,
        placed_by_account=proof is not None,  # re-confirmed above: held(), or refused 401
    )
    return out, step, expires_at


def give_back(placements: list[str]) -> None:
    """Refund the placements create() reserved for a booking it did not place. A refund that fails
    leaves them counted, the safe direction, so it is logged and never replaces the answer.

    Its own connection, like every limits call: never call it inside the booking transaction (the
    second pooled connection under the tenant lock that account() explains), only once it closed.
    """
    try:
        limits.refund(placements, LIMIT_WINDOW)
    except Exception:
        logger.warning("booking placement refund failed", exc_info=True)


OWNERS = text("SELECT user_id FROM memberships WHERE role = 'owner'")


def flood(tenant_id: UUID) -> None:
    """Tell every owner that guest bookings at their business are paused (ZB-05), once per
    LIMIT_WINDOW: only the refusal whose charge on the business's alert key counts 1, exact under
    the row lock, so concurrent refusals cannot both send. The unproven count cannot decide it:
    every refusal gives its reservation back, so that count reads the cap plus one again and again.

    Its own connections, like give_back: never inside the booking transaction. A failure is logged
    and never replaces the 429.
    """
    try:
        if limits.charge(f"booking_flood:{tenant_id}", LIMIT_WINDOW) != 1:
            return
        logger.warning("booking flood", extra={"tenant_id": str(tenant_id)})
        # At least LIMIT_WINDOW between two alerts, so never two in one clock hour.
        hour = datetime.now(UTC).strftime("%Y-%m-%dT%H")
        with tenant_context(tenant_id) as db:
            for (user_id,) in db.execute(OWNERS).all():
                jobs.enqueue(
                    db,
                    "email.booking_flood",
                    f"email.booking_flood:{tenant_id}:{hour}:{user_id}",
                    {"user_id": str(user_id)},
                    tenant_id=tenant_id,
                )
    except Exception:
        logger.warning("booking flood alert failed", exc_info=True)


router = APIRouter(prefix="/api/public", tags=["bookings"])


@router.post(
    "/businesses/{tenant_id}/services/{service_id}/bookings",
    name="create",
    status_code=201,
    responses={s: {"model": Error} for s in (403, 404, 409, 415, 422, 429, 503)},
)
def create(  # sync def: turnstile.verify's urlopen blocks, and runs in FastAPI's threadpool
    tenant_id: UUID,
    service_id: UUID,
    new: BookingIn,
    request: Request,
    response: Response,
    # ZIF-102. The currency the page showed the price in (409 currency_changed if it no longer is).
    # In the query, not the strict body: an API still on the previous release ignores an unknown
    # query parameter but refuses an unknown body key, so a page from this release books through
    # either during a rolling deploy. Optional: a page from the previous release sends none.
    shown_currency: Annotated[Currency | None, Query()] = None,
) -> BookingOut:
    """Book a free slot straight away, as a guest or signed in. The address is `proven` only for
    its own signed-in account; a guest's booking never changes an existing client (ZIF-157)."""
    # Step 0: its own transaction, opened and closed here. Proven by whichever live session's
    # verified email is the typed one.
    proof = next((a for a in accounts(request) if a.email == new.email), None)
    proven = proof is not None
    ip = request.client.host if request.client else None
    # 1. Per IP first, before any outbound call: Turnstile ahead of a limit would give an anonymous
    #    caller a free outbound HTTPS POST per request. Overall, and per business.
    if limits.hit(
        {
            limits.ip_key("booking", ip): IP_LIMIT,
            limits.ip_key(f"booking:{tenant_id}", ip): BUSINESS_IP_LIMIT,
        },
        LIMIT_WINDOW,
    ):
        raise ApiError(429, "rate_limited")
    # 2. Turnstile, between the two limits.
    if not turnstile.verify(new.turnstile_token, ip, action="booking"):
        raise ApiError(403, "turnstile_failed")
    # 3. Per address LAST, and in hit() calls of their own: app/limits.py increments every key
    #    unconditionally and only then evaluates which one tripped, so a combined call before
    #    Turnstile would let a Turnstile-less script lock an address out cheaply. Every address key
    #    folds aliases (limits.address_for_limits); storage keeps the address as entered (ZB-19).
    #    Attempts per business, address and IP: refusals from one requester never lock the address
    #    out for another.
    folded = limits.address_for_limits(new.email)
    attempt = limits.email_key("booking", f"{tenant_id}:{folded}|{limits.ip_key('booking', ip)}")
    if limits.hit({attempt: EMAIL_LIMIT}, LIMIT_WINDOW):
        raise ApiError(429, "rate_limited")
    # 4. Placements per address, at every business (ADDRESS_LIMIT) and at this one (EMAIL_LIMIT):
    #    reserved here, before placing, in one hit() whose count is exact under the row lock, so
    #    two bookings racing for an address's last placement cannot both have it. Given back
    #    below if nothing is placed, so only placed bookings spend them.
    placements = {
        limits.email_key("booking_verify", folded): ADDRESS_LIMIT,
        limits.email_key("booking_placed", f"{tenant_id}:{folded}"): EMAIL_LIMIT,
    }
    if limits.hit(placements, LIMIT_WINDOW):
        give_back(list(placements))
        raise ApiError(429, "rate_limited")
    reserved = list(placements)
    placed = False
    try:
        # 5. Unproven bookings at this business, every address and IP together (ZB-05): reserved
        #    after the placements, so an attempt they refuse never holds one, and given back with
        #    them below, so only placed bookings spend it. Over it, the owners are told (flood()).
        if not proven:
            unproven = f"booking_unproven:{tenant_id}"
            hits = limits.charge(unproven, LIMIT_WINDOW)
            reserved.append(unproven)
            if hits > UNPROVEN_PER_BUSINESS_HOUR:
                flood(tenant_id)
                raise ApiError(429, "rate_limited")
        request.state.tenant_id = tenant_id
        response.headers["Cache-Control"] = "no-store"
        origin_ip, user_agent = auth.origin(request)
        # ZB-15: kept (as its hash) only if the booking waits for a payment step.
        secret = secrets.token_urlsafe(32)
        # Placement and Stripe never share a transaction (ZIF-158): tx1 places the booking,
        # awaiting payment if the business asks for a card check, and commits; the intent is made
        # at Stripe with no lock and no transaction open; tx2 (payments.start) records it. Stripe's
        # seconds would otherwise be held against the whole business's bookings.
        with tenant_context(tenant_id) as db:
            # 1. The first statement of the transaction, always, nothing above it.
            db.execute(LOCK, {"key": LOCK_KEY})
            out, step, expires_at = book_online(
                db,
                tenant_id=tenant_id,
                service_id=service_id,
                member_id=new.member_id,
                starts_at=new.starts_at,
                name=new.name,
                address=new.email,
                phone=new.phone,
                locale=new.locale,
                proof=proof,
                policy_version=new.policy_version,
                consents=new.consents,
                origin_ip=origin_ip,
                user_agent=user_agent,
                message=new.message,
                payment=new.payment,
                checkout_hash=checkout_digest(secret),
                shown_currency=shown_currency,
            )
        placed = True  # committed: the reservation stands
    except OperationalError:
        # DeadlockDetected (40P01) and serialization failures arrive here, NOT as IntegrityError,
        # and abort the whole transaction - ROLLBACK TO SAVEPOINT cannot recover one, so this cannot
        # be handled inside the loop. Under the step-1 lock this should be unreachable; it exists
        # because "should be" is not a control. 503, not 409 (which would assert "taken" when we do
        # not know) and not 500. app/passwords.py:84 established the code. No retry behind it: a
        # retry would need the Turnstile token again, which is single-use (C9).
        raise ApiError(503, "busy") from None
    finally:
        # A refusal, busy, or any error before the commit: once, whichever, and after the booking
        # transaction has closed (the with block above has exited by the time this runs).
        if not placed:
            give_back(reserved)
    if step is not None:
        assert expires_at is not None
        from app import payments  # here: payments imports this module

        assert new.payment is not None  # book_online refuses a payment step without it
        out.payment = payments.start(tenant_id, step, out, expires_at, new.payment)
        response.set_cookie(
            checkout_cookie(out.id),
            secret,
            max_age=CHECKOUT_MAX_AGE,
            path="/",
            secure=True,
            httponly=True,
            samesite="strict",
        )
    return out


merchant_router = APIRouter(prefix="/api", tags=["booking-approvals"])


def payment_fact(row: Row[Any], owner: bool) -> PaymentFact | None:
    """The PAYMENT_COLUMNS of a row, or None when the booking has no payment. Its fees are an
    owner's only (ZIF-80): what the business makes on a booking is not every worker's to read."""
    if row.payment_kind is None:
        return None
    return PaymentFact(
        kind=row.payment_kind,
        status=row.payment_status,
        amount_minor=row.payment_amount_minor,
        currency=row.payment_currency,
        refunded_minor=row.payment_refunded_minor,
        refund_failed=row.payment_refund_failed,
        fees=PaymentFees(
            stripe_fee_minor=row.payment_stripe_fee_minor,
            application_fee_minor=row.payment_application_fee_minor,
            net_minor=None
            if row.payment_stripe_fee_minor is None
            else row.payment_amount_minor
            - row.payment_stripe_fee_minor
            - row.payment_application_fee_minor,
        )
        if owner
        else None,
    )


@merchant_router.get(
    "/bookings/pending", name="list", responses={s: {"model": Error} for s in (401, 422)}
)
def pending(
    current: auth.CurrentSession,
    response: Response,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[PendingOut]:
    """The business's live pending bookings, soonest first. An owner sees the whole queue; a
    worker sees only bookings assigned to them - members.is_owner, the same owner half that
    members.may_manage applies to the transition, so a worker never lists a booking they can't
    read. Whether they may answer it is the business's workers_answer_requests (ZIF-143)."""
    rows = current.db.execute(
        QUEUE,
        {"everyone": members.is_owner(current), "me": current.user_id, "limit": limit},
    ).all()
    response.headers["Cache-Control"] = "no-store"
    return [
        PendingOut.model_validate(
            {**row._mapping, "payment": payment_fact(row, members.is_owner(current))}
        )
        for row in rows
    ]


@merchant_router.get("/bookings", name="range", responses={s: {"model": Error} for s in (401, 422)})
def agenda(
    current: auth.CurrentSession,
    response: Response,
    from_: Annotated[time_off_module.Instant, Query(alias="from")],
    to: time_off_module.Instant,
) -> list[AgendaOut]:
    """The bookings whose interval overlaps [from, to), for a day or a week of the calendar.
    An owner sees everyone's, a worker their own (the same rule as the pending queue). The window
    may not exceed 8 days: a local week is 7 days plus or minus an hour across a clock change."""
    if to <= from_ or to - from_ > MAX_AGENDA_WINDOW:
        raise ApiError(422, "invalid_window")
    rows = current.db.execute(
        RANGE,
        {
            "from": from_,
            "to": to,
            # A 30-minute checkout hold is not an agenda entry (ZIF-158).
            "statuses": [s for s in availability.OCCUPYING if s != "awaiting_payment"]
            + ["no_show"],
            "expiring": list(availability.EXPIRING),
            "everyone": members.is_owner(current),
            "me": current.user_id,
        },
    ).all()
    response.headers["Cache-Control"] = "no-store"
    if not rows:
        return []
    pct = business_settings.read(current.db).buffer_pct
    return [
        AgendaOut.model_validate(
            {
                **row._mapping,
                # Only a booking availability counts keeps a gap: a no-show frees its time.
                "buffer_minutes": availability.booking_buffer(
                    row.starts_at, row.ends_at, row.service_buffer, pct
                )
                if row.status in availability.OCCUPYING
                else 0,
            }
        )
        for row in rows
    ]


# Events nobody acts on: the clock and Stripe (ZIF-158) write them.
SYSTEM_EVENTS = {"expired", "payment_checked", "paid", "refunded", "refund_failed"}


def actor_of(
    event: str, actor_user_id: UUID | None, source: str
) -> Literal["client", "team", "system"]:
    """Who an event was by. A recorded actor is the team. Without one (every row before 0033, and
    the client's own actions) it is read from the event: a merchant transition is the team's
    whichever way it was written, `created` is the team's only for a walk-in the merchant recorded
    (a booking_page or marketplace booking is the client's), `expired` and the payment events
    (checked, paid, refunded) are the system's, and the rest (cancelled_by_client, rescheduled,
    consent_confirmed) are the client's."""
    if actor_user_id is not None or event in TRANSITIONS:
        return "team"
    if event == "created":
        return "team" if source == "merchant" else "client"
    return "system" if event in SYSTEM_EVENTS else "client"


@merchant_router.get(
    "/bookings/{booking_id}",
    name="read",
    responses={s: {"model": Error} for s in (401, 403, 404, 422)},
)
def detail(booking_id: UUID, current: auth.CurrentSession, response: Response) -> BookingDetailOut:
    """One booking with its client's contact details and its history, any status. An owner, or the
    membership in bookings.worker_id, may read it: the rule and the code of PATCH. Another
    business's booking is 404."""
    row = current.db.execute(
        DETAIL, {"id": booking_id, "expiring": list(availability.EXPIRING)}
    ).first()
    if row is None:
        raise ApiError(404, "not_found")
    if not members.may_manage(current, row.worker_user_id):
        raise ApiError(403, "owner_only")
    history = [
        EventOut(
            event=e.event,
            at=e.at,
            actor=actor_of(e.event, e.actor_user_id, row.source),
            actor_name=e.actor_name,
            details=e.details,
        )
        for e in current.db.execute(HISTORY, {"id": booking_id})
    ]
    response.headers["Cache-Control"] = "no-store"
    return BookingDetailOut.model_validate(
        {
            **row._mapping,
            "payment": payment_fact(row, members.is_owner(current)),
            "history": history,
        },
        from_attributes=True,
    )


@merchant_router.patch(
    "/bookings/{booking_id}",
    name="update",
    responses={s: {"model": Error} for s in (401, 403, 404, 409, 415, 422)},
)
def transition(
    booking_id: UUID,
    change: StatusChange,
    current: auth.CurrentSession,
    request: Request,
    response: Response,
) -> BookingStatusOut:
    """A merchant settles a booking: accept, decline, cancel, or record how it went.

    An owner, or the membership in bookings.worker_id, may transition; anyone else on this business
    gets 403, and another business's booking is 404. Undoing a booking already marked `completed`
    is the owner's alone, and so is any transition out of `pending` unless the business setting
    `workers_answer_requests` is on (403 `owner_only`). A transition the booking's current status
    does not allow, or an outcome recorded before the appointment starts, is 409
    `invalid_transition`. A decline or cancel that would refund a paid payment is the owner's, and
    so is cancelling a booking that has started (403 `owner_only`): a worker may cancel only a
    future booking with no paid payment, and decline only a request with no paid payment.
    """
    # Internals, deliberately not in the public schema: the UPDATE's own qualifier is the only
    # authority on whether a transition is legal - the SELECT above it exists for the 404/403 pair
    # and nothing else - which is what makes it exactly-once under the advisory lock. Zero rows
    # updated is the 409, for either refusal.
    #
    # REJECTED (reviewer, ZIF-55 R1, and the same finding and the same answer as ZIF-52): the
    # 403/404/409 responses carry no Cache-Control. Statement 7 sets the header after every raise
    # on purpose - it matches the set_display_name precedent, and an error body is an error code
    # and nothing else, so there is nothing in it worth a caching directive.
    current.db.execute(LOCK, {"key": LOCK_KEY})  # 1: nothing above this
    row = current.db.execute(BOOKING, {"id": booking_id}).first()  # 2
    if row is None:
        raise ApiError(404, "not_found")
    if not members.may_manage(current, row.worker_user_id):  # 3
        raise ApiError(403, "owner_only")
    if row.status in OWNER_ONLY_SOURCES and not members.is_owner(current):  # 3b
        raise ApiError(403, "owner_only")
    # 3c, ZIF-143 (replaces ZIF-53 ruling R1): answering a request is the owner's unless the
    # business lets workers. Keyed on the source like 3b, so a worker's cancel of a pending is
    # refused too: the panel offers nothing on a pending to a worker who can't answer.
    if (
        row.status == "pending"
        and not members.is_owner(current)
        and not business_settings.effective(
            current.db, business_settings.read(current.db)
        ).workers_answer_requests
    ):
        raise ApiError(403, "owner_only")
    # 3d, ZB-02 (D5): any transition that would refund a paid payment is the owner's, because the
    # refund comes from the business's own account: a decline or a cancel, whichever target in
    # REFUNDING (the endings payments refunds by). Cancelling a booking that has started is the
    # owner's too. A worker still cancels a future, unpaid booking, and one who may answer requests
    # still declines an unpaid request, started or not.
    if (
        change.status in REFUNDING
        and not members.is_owner(current)
        and (
            current.db.scalar(PAID_PAYMENT, {"id": booking_id})
            or (change.status == "cancelled_by_merchant" and row.starts_at <= row.now)
        )
    ):
        raise ApiError(403, "owner_only")
    rule = TRANSITIONS[change.status]
    changed = current.db.execute(
        TRANSITION,
        {
            "id": booking_id,
            "status": change.status,
            "message": change.message,
            "allowed_from": list(rule.sources),
            "past_only": rule.past_only,
            "seen": change.starts_at,
        },
    ).first()  # 4
    if changed is None:
        if row.status == "pending" and change.starts_at not in (None, row.starts_at):
            raise ApiError(409, "changed")
        raise ApiError(409, "invalid_transition")
    origin_ip, user_agent = auth.origin(request)
    current.db.execute(  # 5
        INSERT_EVENT,
        {
            "booking_id": booking_id,
            "event": change.status,
            "ip": origin_ip,
            "user_agent": user_agent,
            "policy_version": None,
            "consent_purposes": None,
            "actor_user_id": current.user_id,
            "details": None,
        },
    )
    # ZIF-53, before auth.record on purpose: a statement that fails after this must roll the job
    # back with the change (test 20). `row.status`, read at step 2 under the advisory lock, is the
    # PRE-transition source.
    if change.status == "confirmed" and row.status == "pending":
        if email(
            current.db,
            current.tenant_id,
            booking_id,
            "booking_confirmed",
            extra={"starts_at": row.starts_at.isoformat()},
            merchant=True,
        ):  # over the quota, the reminder is not queued either
            remind(current.db, current.tenant_id, booking_id, row.starts_at, row.now)
    elif change.status == "declined":
        email(current.db, current.tenant_id, booking_id, "booking_declined", merchant=True)
    elif change.status == "cancelled_by_merchant" and row.status in ("pending", "confirmed"):
        email(current.db, current.tenant_id, booking_id, "booking_cancelled", merchant=True)
    auth.record(  # 6
        current.db,
        request,
        rule.action,
        actor_user_id=current.user_id,
        target=f"booking:{booking_id}",
    )
    response.headers["Cache-Control"] = "no-store"  # 7
    return BookingStatusOut(id=changed.id, status=changed.status)


class MerchantBookingIn(BaseModel):
    """A member books on the calendar: a walk-in, a phone call, a regular. The client is named by
    id or created on the spot, never both and never neither."""

    model_config = STRICT
    client_id: Annotated[UUID, Field(strict=False)] | None = None
    new_client: clients.ClientIn | None = None
    service_id: Annotated[UUID, Field(strict=False)]
    member_id: Annotated[UUID, Field(strict=False)] | None = None  # None: "anyone"
    starts_at: time_off_module.Instant
    # A start the grid does not offer (a walk-in now, a favour after hours). Needs a person.
    override: bool = False

    @model_validator(mode="after")
    def one_way_to_name_a_client(self) -> Self:
        if (self.client_id is None) == (self.new_client is None):
            raise ValueError("exactly one of client_id and new_client")
        return self


class RescheduleIn(BaseModel):
    model_config = STRICT
    starts_at: time_off_module.Instant
    member_id: Annotated[UUID, Field(strict=False)] | None = None  # None: keep the worker
    override: bool = False


class RescheduledOut(BaseModel):
    id: UUID
    starts_at: datetime
    ends_at: datetime
    worker_id: UUID


def may_book_for(current: auth.SignedIn, member_id: UUID | None) -> bool:
    """members.may_manage for a member id: an owner books for anyone (an unknown id then answers
    409 slot_unavailable, no probing), a worker for themselves only, and nobody as "anyone" - that
    could land on a colleague."""
    if members.is_owner(current):
        return True
    if member_id is None:
        return False
    return bool(current.db.scalar(WORKER_USER, {"id": member_id}) == current.user_id)


def eligible_for(
    db: Session,
    *,
    settings: business_settings.BusinessSettings,
    now: datetime,
    hours: dict[UUID, list[schedule.Row]],
    starts_at: datetime,
    duration: int,
    buffer_minutes: int | None,
    exclude: UUID | None = None,
) -> tuple[list[UUID], list[tuple[UUID, datetime, datetime, int | None]]]:
    """Who, of these members, can take this exact start: availability.offered, as create() asks it
    (never a second validator). The booked rows ride along for by_load."""
    zone = settings.timezone
    day = starts_at.astimezone(ZoneInfo(zone)).date()
    first, last, earliest = availability.window(
        now, zone, day, day, settings.min_notice_minutes, settings.booking_horizon_days
    )
    if first > last:  # in the past, or beyond the horizon
        return [], []
    members_ = sorted(hours)
    result = availability.offered(
        db,
        members=members_,
        hours=hours,
        opening=schedule.envelope(db),
        settings=settings,
        first=first,
        last=last,
        earliest=earliest,
        duration=duration,
        buffer=availability.buffer_for(duration, buffer_minutes, settings.buffer_pct),
        exclude=exclude,
    )
    return [m for m in members_ if starts_at in result.slots[m]], result.booked


def tell_team(
    db: Session,
    current: auth.SignedIn,
    booking_id: UUID,
    user_ids: list[UUID],
    template: str,
    *,
    key_suffix: str = "",
    extra: dict[str, str],
) -> None:
    """One email per person, never to the member who made the change (they know)."""
    for user_id in dict.fromkeys(user_ids):
        if user_id != current.user_id:
            email(
                db,
                current.tenant_id,
                booking_id,
                template,
                user_id=user_id,
                key_suffix=key_suffix,
                extra=extra,
                merchant=False,
            )


PAUSED = text("SELECT access_paused_at IS NOT NULL FROM memberships WHERE id = :id")


@merchant_router.post(
    "/bookings",
    name="create",
    status_code=201,
    responses={s: {"model": Error} for s in (401, 403, 404, 409, 415, 422)},
)
def book(
    new: MerchantBookingIn, current: auth.CurrentSession, request: Request, response: Response
) -> BookingCore:
    """A member books a client in. Confirmed straight away, source `merchant`. The public route's
    gates do not apply: no Turnstile or rate limit (the caller is signed in), no publish gate (a
    business books by hand before it opens its page), no pending cap (nothing is pending).

    An owner books anyone; a worker only themselves. With `override` the grid is skipped - past
    starts, off-hours, time off, buffers - and only the exclusion constraint holds (CONTRIBUTING.md,
    "Bookings")."""
    db = current.db
    db.execute(LOCK, {"key": LOCK_KEY})  # 1: nothing above this
    row = db.execute(SERVICE, {"service_id": new.service_id}).first()  # 2
    if row is None:
        raise ApiError(404, "not_found")
    if not may_book_for(current, new.member_id):  # 3
        raise ApiError(403, "owner_only")
    # ZIF-78. Named, not left to step 7's slot_unavailable: the owner can see the team, and the
    # time is not what is wrong. Under the lock, which the enforce job does not take: a pause
    # landing after this read lets this one booking through, and it stays as existing ones do.
    if new.member_id is not None and db.scalar(PAUSED, {"id": new.member_id}):
        raise ApiError(409, "member_paused")
    # 4. An off-grid "anyone" would pick by load and could land on someone on holiday.
    if new.override and new.member_id is None:
        raise ApiError(422, "member_required")
    # 5. Checked, not left to the foreign key (a 500); RLS makes another business's id unknown,
    # and an erased client is unknown too (ZIF-58). Under the lock, so no erasure lands between.
    if new.client_id is not None:
        if (
            db.scalar(
                text("SELECT 1 FROM clients WHERE id = :id AND erased_at IS NULL"),
                {"id": new.client_id},
            )
            is None
        ):
            raise ApiError(422, "unknown_client")
        client_id = new.client_id
    else:
        assert new.new_client is not None  # the validator: exactly one
        # A plain INSERT, never find_or_create: its upsert would attach to someone else's record.
        # Same transaction, so a 409 further down takes the new client with it.
        created = clients.insert(db, new.new_client)
        client_id = created.id
        auth.record(
            db,
            request,
            "client_created",
            actor_user_id=current.user_id,
            target=f"client:{client_id}",
        )
    # 6. A lapsed, unswept pending still sits in the exclusion predicate: 23P01 on an override.
    db.execute(EXPIRE, {"expiring": list(availability.EXPIRING)})
    # 7. No probing: unassigned, no hours and unknown member all read the same.
    hours, names = availability.candidates(db, new.service_id, new.member_id)
    if not hours:
        raise ApiError(409, "slot_unavailable")
    settings = business_settings.read(db)
    if new.override:  # `hours` holds exactly the named member (step 4)
        queue = sorted(hours)
    else:
        eligible, booked_rows = eligible_for(
            db,
            settings=settings,
            now=row.now,
            hours=hours,
            starts_at=new.starts_at,
            duration=row.duration_minutes,
            buffer_minutes=row.buffer_minutes,
        )
        if not eligible:
            raise ApiError(409, "slot_unavailable")
        day = new.starts_at.astimezone(ZoneInfo(settings.timezone)).date()
        queue = by_load(eligible, booked_rows, day, settings.timezone)
    origin_ip, user_agent = auth.origin(request)
    booking, worker_id = place(
        db,
        settings=settings,
        service=row,
        service_id=new.service_id,
        client_id=client_id,
        queue=queue,
        names=names,
        starts_at=new.starts_at,
        status="confirmed",
        expires_at=None,
        source="merchant",
        event={
            "ip": origin_ip,
            "user_agent": user_agent,
            "policy_version": None,
            "consent_purposes": None,  # never json.dumps(None): jsonb 'null' fails its CHECK
            "actor_user_id": current.user_id,
            "details": None,
        },
    )
    # A booking recorded after the fact (0026's walk-in) tells nobody: it is over.
    if booking.starts_at > row.now:
        # Unconditional: send_booking returns on a client with no address.
        if email(
            db,
            current.tenant_id,
            booking.id,
            "booking_confirmed",
            extra={"starts_at": booking.starts_at.isoformat()},
            merchant=True,
        ):  # over the quota, the reminder is not queued either
            remind(db, current.tenant_id, booking.id, booking.starts_at, row.now)
        # The booking's worker only, resolved AFTER "anyone" picked one; never email_merchants()
        # (it fans out to every owner).
        tell_team(
            db,
            current,
            booking.id,
            [db.scalar(WORKER_USER, {"id": worker_id})],
            "booking_new",
            extra={"starts_at": booking.starts_at.isoformat()},
        )
    auth.record(
        db,
        request,
        "booking_created",
        actor_user_id=current.user_id,
        target=f"booking:{booking.id}",
    )
    response.headers["Cache-Control"] = "no-store"
    logger.info("booking created", extra={"booking_id": str(booking.id)})
    return BookingCore(
        id=booking.id,
        status=booking.status,
        starts_at=booking.starts_at,
        ends_at=booking.ends_at,
        duration_minutes=row.duration_minutes,
        service_name=row.name,
        price=Price(amount_minor=row.price_amount_minor, currency=row.price_currency),
        worker_id=worker_id,
        worker_display_name=names[worker_id],
        cancellation_policy_text=settings.cancellation_policy_text or None,
    )


@merchant_router.post(
    "/bookings/{booking_id}/reschedule",
    name="reschedule",
    responses={s: {"model": Error} for s in (401, 403, 404, 409, 415, 422)},
)
def reschedule(
    booking_id: UUID,
    change: RescheduleIn,
    current: auth.CurrentSession,
    request: Request,
    response: Response,
) -> RescheduledOut:
    """A member moves a confirmed booking to another time and/or worker. A pending booking is not
    moved (D7): accept it first. The client's own reschedule allowance is not spent."""
    db = current.db
    db.execute(LOCK, {"key": LOCK_KEY})  # 1: nothing above this
    row = db.execute(BOOKING, {"id": booking_id}).first()
    if row is None:
        raise ApiError(404, "not_found")
    if not members.may_manage(current, row.worker_user_id):
        raise ApiError(403, "owner_only")
    worker_id = change.member_id or row.worker_id
    # A worker cannot hand a booking to a colleague: the new worker must pass the same rule.
    if worker_id != row.worker_id and not may_book_for(current, worker_id):
        raise ApiError(403, "owner_only")
    if row.status != "confirmed":  # D7; and a cancelled one is gone
        raise ApiError(409, "invalid_transition")
    if change.starts_at == row.starts_at and worker_id == row.worker_id:
        raise ApiError(422, "unchanged")
    db.execute(EXPIRE, {"expiring": list(availability.EXPIRING)})
    # Override or not: the member must do this service and have hours, or the snapshot name below
    # would name nobody and the exclusion constraint would be the only check left.
    hours, names = availability.candidates(db, row.service_id, worker_id)
    if not hours:
        raise ApiError(409, "slot_unavailable")
    if not change.override:
        service = db.execute(SERVICE, {"service_id": row.service_id}).first()
        if service is None:  # archived since it was booked
            raise ApiError(409, "slot_unavailable")
        eligible, _ = eligible_for(
            db,
            settings=business_settings.read(db),
            now=row.now,
            hours=hours,
            starts_at=change.starts_at,
            # The booking's own length, and its own slot free (exclude): as booking_links does.
            duration=(row.ends_at - row.starts_at) // timedelta(minutes=1),
            buffer_minutes=service.buffer_minutes,
            exclude=booking_id,
        )
        if not eligible:
            raise ApiError(409, "slot_unavailable")
    try:
        moved = db.execute(
            MOVE,
            {
                "id": booking_id,
                "new": change.starts_at,
                "worker": worker_id,
                "name": names[worker_id],
            },
        ).first()
    except IntegrityError as error:
        if (
            isinstance(error.orig, ExclusionViolation)
            and error.orig.diag.constraint_name == OVERLAP
        ):
            raise ApiError(409, "slot_taken") from None
        # The worker's row was hard-deleted meanwhile (B5; members.remove takes lock 51 now).
        if (
            isinstance(error.orig, ForeignKeyViolation)
            and error.orig.diag.constraint_name == members.BOOKINGS_WORKER
        ):
            raise ApiError(409, "slot_unavailable") from None
        raise
    # Lost a race under our own lock, or the client is erased (ZIF-58): the UPDATE's qualifiers are
    # the authority.
    if moved is None:
        raise ApiError(409, "invalid_transition")
    origin_ip, user_agent = auth.origin(request)
    db.execute(
        INSERT_EVENT,
        {
            "booking_id": booking_id,
            "event": "rescheduled",
            "ip": origin_ip,
            "user_agent": user_agent,
            "policy_version": None,
            "consent_purposes": None,
            "actor_user_id": current.user_id,
            # UTC ISO strings, whatever zone the session's driver hands back (as booking_links).
            "details": json.dumps(
                {
                    "from": row.starts_at.astimezone(UTC).isoformat(),
                    "to": moved.starts_at.astimezone(UTC).isoformat(),
                }
            ),
        },
    )
    # A move into the past tells nobody (see book()).
    if moved.starts_at > row.now:
        new_iso = moved.starts_at.isoformat()
        # reschedule_count does not move, so `:r{count}` would dedupe a move back to an earlier
        # time; the transaction's clock is unique per move (they serialise on the tenant lock).
        stamp = f":m{row.now.timestamp()}"
        if email(
            db,
            current.tenant_id,
            booking_id,
            "booking_confirmed",
            key_suffix=stamp,
            extra={"starts_at": new_iso},
            merchant=True,
        ):  # over the quota, the reminder is not queued either
            remind(
                db, current.tenant_id, booking_id, moved.starts_at, row.now
            )  # the old one self-skips
        changed_member = worker_id != row.worker_id
        # The old worker hears it moved (away, when the member changed); the new one has a new
        # booking, not a move "now with" themselves. The actor is skipped either way.
        tell_team(
            db,
            current,
            booking_id,
            [row.worker_user_id],
            "booking_moved_team",
            key_suffix=stamp,
            extra={
                "starts_at": new_iso,
                "previous_starts_at": row.starts_at.isoformat(),
                **({"member_changed": "1"} if changed_member else {}),
            },
        )
        if changed_member:
            tell_team(
                db,
                current,
                booking_id,
                [db.scalar(WORKER_USER, {"id": worker_id})],
                "booking_new",
                key_suffix=stamp,
                extra={"starts_at": new_iso},
            )
    auth.record(
        db,
        request,
        "booking_rescheduled",
        actor_user_id=current.user_id,
        target=f"booking:{booking_id}",
    )
    response.headers["Cache-Control"] = "no-store"
    logger.info("booking rescheduled", extra={"booking_id": str(booking_id)})
    return RescheduledOut(
        id=moved.id, starts_at=moved.starts_at, ends_at=moved.ends_at, worker_id=moved.worker_id
    )


def sweep() -> int:
    """Expire every tenant's due pendings; the worker's housekeeping, never correctness (create()
    and availability.booked() already treat them as gone). Returns how many bookings it settled."""
    from app import payments  # here: payments imports this module

    # The ids in their own short session, closed before the loop: the worker's pool is exactly 21.
    with SessionLocal() as session:
        tenant_ids = session.scalars(text("SELECT id FROM tenants")).all()
    expired = failed = 0
    with tracing.span("bookings.sweep", SpanKind.INTERNAL, {"tenants": len(tenant_ids)}) as span:
        # ponytail: one transaction per tenant per sweep; upgrade to a SECURITY DEFINER "tenants
        # with due expiry" once the tenant count matters. A tenant that fails is logged and the
        # sweep goes on to the next (ZIF-58: its refunds' re-arm must not wait on another's
        # failure); it raises at the end, so the worker withholds its ping and retries next poll.
        for tenant_id in tenant_ids:
            try:
                with tenant_context(tenant_id) as db:
                    db.execute(LOCK, {"key": LOCK_KEY})  # 1: first, like every booking writer
                    # RETURNING, not rowcount: Session.execute gives a Result, which has none.
                    count = len(db.execute(EXPIRE, {"expiring": list(availability.EXPIRING)}).all())
                    if count:
                        logger.info("bookings expired", extra={"count": count})
                    expired += count
                    # After EXPIRE, so a hold that just lapsed is seen as lapsed (ZIF-158).
                    payments.enqueue_unsettled(db, tenant_id)
                    # until the booking_holds drop: unproven addresses are kept at most ~24h
                    db.execute(SWEEP_HOLDS)
            except Exception:
                failed += 1
                with logs.bound(tenant_id=str(tenant_id)):
                    logger.exception("business sweep failed", extra={"sweep": "bookings"})
        span.set_attribute("expired", expired)
    if failed:
        raise RuntimeError(f"the booking sweep failed for {failed} businesses")
    return expired
