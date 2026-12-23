"""Server-side sessions: an opaque random token in a cookie, only its hash in the database."""

import hashlib
import ipaddress
import json
import logging
import secrets
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import timedelta
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import Row, text
from sqlalchemy.orm import Session

from app import limits, passwords, turnstile
from app.db import SessionLocal, join_tenant, tenant_context
from app.errors import ApiError, Error
from app.locales import Locale

logger = logging.getLogger(__name__)

IDLE = timedelta(days=7)
ABSOLUTE = timedelta(days=30)
TOUCH_EVERY = timedelta(minutes=5)
SIGN_IN_WINDOW = timedelta(minutes=15)
# ZB-01: the hard cap on an account is per address (IPv6 /64), so nobody elsewhere can use it up;
# the account's failures from anywhere ask for a challenge instead of locking it. Admin sign-in
# spends the same attempts (attempt_key): one address gets this many at an email across both.
PER_ADDRESS_LIMIT = 10
# ZB-18: one more than one address gets across both sign-in routes, so one address alone never
# challenges an account through them. Admin sign-in's too: an admin's password works on both
# routes, they share one count of failures (count_failure), and a threshold of its own for admins
# would tell who is one.
FAILURES_BEFORE_CHALLENGE = PER_ADDRESS_LIMIT + 1
COOKIE = "__Host-session"  # __Host-: Secure, Path=/ and no Domain, so no subdomain can set it
# ZIF-146: the person's own account session, beside the business one: no tenant, no role, its own
# table (0057), reached only through definer functions. No console route reads it.
ACCOUNT_COOKIE = "__Host-account-session"


def hash_token(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def create(session: Session, user_id: UUID, *, ip: str | None, user_agent: str | None) -> str:
    """Start a session for user_id in the session's tenant and return the cookie's token.

    `session` is a tenant_context: the membership (and so the tenant and role) comes from it.
    """
    token = secrets.token_urlsafe(32)
    # FOR SHARE: a sign-in racing a removal (target() holds the row FOR UPDATE) waits, then
    # re-reads the row; an ended one yields no row, so the caller's ValueError answers 403
    # no_tenant instead of a foreign key 500. The filter alone is not enough: an unlocked read sees
    # the old row. ZIF-78: a membership paused past its plan's places starts none either; a sign-in
    # racing the pause waits for it the same way.
    inserted = session.scalar(
        text("""
        INSERT INTO sessions (id_hash, tenant_id, user_id, role, expires_at, ip, user_agent)
        SELECT :id_hash, tenant_id, user_id, role, now() + :lifetime, :ip, :user_agent
        FROM memberships
        WHERE user_id = :user_id AND role <> 'removed' AND access_paused_at IS NULL
        FOR SHARE
        RETURNING true
        """),
        {
            "id_hash": hash_token(token),
            "user_id": user_id,
            "lifetime": ABSOLUTE,
            "ip": _inet(ip),
            "user_agent": user_agent[:512] if user_agent else None,
        },
    )
    if inserted is None:
        raise ValueError("the user is not a member of this tenant")
    # Purges on every sign-in; the worker's retention sweep (app.retention) also removes idle and
    # expired rows, so this is a convenience, not the retention. After the insert and SKIP LOCKED:
    # waiting on rows another transaction holds (a membership being removed) would queue sign-ins
    # or deadlock.
    session.execute(
        text("""
        DELETE FROM sessions WHERE id_hash IN (
            SELECT id_hash FROM sessions WHERE expires_at <= now() FOR UPDATE SKIP LOCKED)
        """)
    )
    return token


Action = Literal[
    "setting_changed",
    "sign_in_succeeded",
    "sign_in_failed",
    "signed_out",
    "signed_out_everywhere",
    "password_reset_completed",
    "business_created",
    "service_created",
    "service_changed",
    "service_workers_changed",
    "member_role_changed",
    "member_removed",
    "member_display_name_changed",
    # ZIF-78: an owner picks who keeps access while the business is over its places.
    "member_keeps_access_changed",
    "user_name_set",
    "working_hours_changed",
    "opening_hours_changed",
    "time_off_created",
    "time_off_changed",
    "time_off_deleted",
    "member_invited",
    "invite_revoked",
    "invite_accepted",
    "client_created",
    "client_changed",
    "consent_recorded",
    "booking_confirmed",
    "booking_declined",
    # ZIF-55. "cancelled_by_merchant", not "cancelled": ZIF-54 adds a client-side cancellation
    # next, and renaming an audit action once rows exist is not a rename. Every value above ends
    # in a past-tense verb, which is why the third is not "booking_no_show": the STATUS is
    # `no_show`, the act this row records is recording one.
    "booking_cancelled_by_merchant",
    "booking_completed",
    "booking_no_show_recorded",
    # ZIF-57: a member books or moves on the calendar.
    "booking_created",
    "booking_rescheduled",
    # ZIF-158: an owner connects the business to Stripe, first time only.
    "payment_account_created",
    # ZIF-146: a person's own account, outside any business (tenant_id NULL).
    "account_created",
    "account_signed_in",
    "account_signed_out",
    "account_details_changed",
    # ZIF-232: an owner typed a new contact email; it waits for its inbox to confirm it.
    "contact_email_requested",
    # ZIF-232: an owner dropped the waiting address; the one in effect stays.
    "contact_email_request_cancelled",
]


def origin(request: Request) -> tuple[str | None, str | None]:
    """The requester's address and browser, from the connection and the header, never from a
    forwarding header (CONTRIBUTING.md, "Client IP"). Shared with the consent record (ZIF-49),
    whose Art. 7(1) evidence must come from the same source an audit event's does."""
    user_agent = request.headers.get("user-agent")
    return (
        _inet(request.client.host if request.client else None),
        user_agent[:512] if user_agent else None,
    )


def record(
    session: Session,
    request: Request,
    action: Action,
    *,
    actor_user_id: UUID | None,
    target: str | None = None,
    details: dict[str, object] | None = None,
) -> None:
    """Add an audit event to this transaction, in its tenant (none outside tenant_context).

    target names what the event is about ("user:<id>", "setting:<key>"); details holds what changed,
    such as a setting's old and new value. Never a password, token, cookie, email or personal data.
    """
    ip, user_agent = origin(request)
    # No RETURNING: an event of no tenant isn't visible to the app, not even to the one adding it.
    session.execute(
        text("""
        INSERT INTO audit_events (actor_user_id, action, target, details, ip, user_agent)
        VALUES (:actor_user_id, :action, :target, CAST(:details AS jsonb), :ip, :user_agent)
        """),
        {
            "actor_user_id": actor_user_id,
            "action": action,
            "target": target,
            # Left as SQL NULL, not a JSON null, when the event carries no values.
            "details": None if details is None else json.dumps(details),
            "ip": ip,
            "user_agent": user_agent,
        },
    )


def _inet(host: str | None) -> str | None:
    try:
        address = ipaddress.ip_address(host or "")
    except ValueError:
        return None
    # Postgres inet has no IPv6 zone ids ("fe80::1%eth0").
    return None if getattr(address, "scope_id", None) else str(address)


def set_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        COOKIE,
        token,
        max_age=int(ABSOLUTE.total_seconds()),
        path="/",
        secure=True,
        httponly=True,
        samesite="lax",
    )


def clear_cookie(response: Response) -> None:
    response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="lax")


def set_account_cookie(response: Response, token: str) -> None:
    # Strict, unlike the business cookie: only same-site requests carry it, and no page renders
    # account data on the server, so a navigation from another site never needs it (ZIF-146).
    response.set_cookie(
        ACCOUNT_COOKIE,
        token,
        max_age=int(ABSOLUTE.total_seconds()),
        path="/",
        secure=True,
        httponly=True,
        samesite="strict",
    )


def clear_account_cookie(response: Response) -> None:
    response.delete_cookie(ACCOUNT_COOKIE, path="/", secure=True, httponly=True, samesite="strict")


def account_cookie_cleared() -> dict[str, str]:
    """The header that clears the account cookie, for an error answer (ApiError.headers)."""
    cleared = Response()
    clear_account_cookie(cleared)
    return {"set-cookie": cleared.headers["set-cookie"]}


def end_previous_account_session(request: Request) -> None:
    """End this browser's account session, whoever it belongs to, in its own transaction: a sign-in
    whose credentials passed ends it on every later path (started, stale, a platform admin), so a
    shared browser never keeps the previous person (one browser, one person; ZIF-146). A failed
    password ends nothing: the browser still holds only its previous person, who can sign out."""
    if old := request.cookies.get(ACCOUNT_COOKIE):
        with SessionLocal.begin() as session:
            session.execute(text("SELECT end_account_session(:h)"), {"h": hash_token(old)})


def start_account(
    session: Session,
    request: Request,
    user_id: UUID,
    password_hash: str,
    started_by: bytes | None = None,
) -> str | None:
    """Start an account session for user_id on this browser and return its cookie's token; None for
    a platform admin, who gets none (0057). Whatever account session this browser had ends here,
    whoever it belonged to, whatever the outcome (callers also end it beforehand in a transaction
    of its own, end_previous_account_session, so a rollback cannot bring it back).

    password_hash is the stored hash the caller just verified: a reset that changed it since answers
    401 invalid_credentials, so the caller's transaction rolls back and no session of either kind
    survives the reset. Lock order (CONTRIBUTING): password_credentials, then account_sessions.

    started_by: the hash of the business session a console sign-in starts alongside: the account
    session then ends with it (0057), so a shop's shared device keeps no member's personal session
    past their console session or their membership.
    """
    if old := request.cookies.get(ACCOUNT_COOKIE):
        session.execute(text("SELECT end_account_session(:h)"), {"h": hash_token(old)})
    token = secrets.token_urlsafe(32)
    ip, user_agent = origin(request)
    outcome = session.scalar(
        text("SELECT start_account_session(:u, :h, :id_hash, CAST(:ip AS inet), :ua, :by)"),
        {
            "u": user_id,
            "h": password_hash,
            "id_hash": hash_token(token),
            "ip": ip,
            "ua": user_agent,
            "by": started_by,
        },
    )
    if outcome == "stale":
        raise ApiError(401, "invalid_credentials", headers=account_cookie_cleared())
    if outcome == "admin":
        return None
    return token


@dataclass(frozen=True)
class Started:
    """A sign-in's two cookies: the business session's and, unless the person is a platform admin,
    the account session's (ZIF-146: one sign-in issues both)."""

    token: str
    account_token: str | None


def set_cookies(response: Response, started: Started) -> None:
    set_cookie(response, started.token)
    if started.account_token is not None:
        set_account_cookie(response, started.account_token)
    else:  # a platform admin: whatever account cookie this browser held is ended, so clear it
        clear_account_cookie(response)


# One statement: the live session (neither idle nor past its absolute expiry), and last_seen_at
# refreshed only when older than TOUCH_EVERY, so an active user doesn't write on every request.
RESOLVE = text("""
WITH live AS (
    SELECT id_hash, tenant_id, user_id, role, last_seen_at FROM sessions
    WHERE id_hash = :id_hash AND expires_at > now() AND last_seen_at > now() - :idle
      -- ZIF-73: a suspended business's sessions are not deleted, so lifting it revives them, until
      -- the idle limit (7 days) ends them as it does any session.
      AND NOT EXISTS (SELECT FROM tenants t
                      WHERE t.id = sessions.tenant_id AND t.suspended_at IS NOT NULL)
), touched AS (
    UPDATE sessions SET last_seen_at = now() FROM live
    WHERE sessions.id_hash = live.id_hash AND live.last_seen_at < now() - :touch_every
)
SELECT tenant_id, user_id, role FROM live
""")


@dataclass(frozen=True)
class SignedIn:
    user_id: UUID
    tenant_id: UUID
    role: str
    db: Session  # a tenant_context for the session's tenant


def resolve(request: Request) -> Row[Any]:
    """The request's session (tenant_id, user_id, role), or 401."""
    token = request.cookies.get(COOKIE)
    row = None
    if token:
        # Its own transaction: the tenant for the endpoint's transaction is only known after it.
        # Accepted: a sign-out or membership removal committing while this runs lets this one
        # request through; the next is rejected.
        with SessionLocal.begin() as session:
            row = session.execute(
                RESOLVE, {"id_hash": hash_token(token), "idle": IDLE, "touch_every": TOUCH_EVERY}
            ).first()
    if row is None:
        raise ApiError(401, "unauthenticated")
    # For the access line: this dependency runs in a worker thread whose context the middleware
    # never sees.
    request.state.tenant_id = row.tenant_id
    return row


# ZIF-78: a membership paused past its plan's places. Here, not in RESOLVE: memberships is under
# row-level security, and RESOLVE runs before the tenant is known. Deny by default: no row denies.
LIVE_PLACE = text(
    "SELECT access_paused_at IS NULL /* place gate */ FROM memberships"
    " WHERE user_id = :u AND role <> 'removed'"
)


def live_place(current: SignedIn) -> None:
    """401 while the session's membership is paused past its plan's places (ZIF-78): the session
    stops resolving, and works again once the pause lifts, until the idle limit ends it as any
    session (the pause also deletes it, enforcement.run). Read once per transaction: signed_in and
    named both call it, and so does every route that resolves its session itself through named."""
    if current.db.info.get("live_place"):
        return
    if current.db.scalar(LIVE_PLACE, {"u": current.user_id}) is not True:
        raise ApiError(401, "unauthenticated")
    current.db.info["live_place"] = True


def signed_in(request: Request) -> Iterator[SignedIn]:
    row = resolve(request)
    with tenant_context(row.tenant_id) as db:
        current = SignedIn(row.user_id, row.tenant_id, row.role, db)
        live_place(current)
        yield current


# scope="function": the endpoint's transaction commits before the response is sent, so a failed
# commit is an error response instead of a success that didn't happen.
# Any signed-in person, named or not: only what a nameless person needs (read the session, give a
# name, sign out everywhere) takes this. Everything else takes CurrentSession.
AnySession = Annotated[SignedIn, Depends(signed_in, scope="function")]


def named(current: AnySession) -> SignedIn:
    # ZIF-78: first, so a route that builds its SignedIn from auth.resolve (photos, payments,
    # services' Save) is gated too.
    live_place(current)
    # Deny by default (ZIF-131): read on every request, so a name removed while a session is live
    # gates it at once, and anything but a definite True (no row, NULL) denies.
    if (
        current.db.scalar(
            text("SELECT name IS NOT NULL /* name gate */ FROM users WHERE id = :u"),
            {"u": current.user_id},
        )
        is not True
    ):
        raise ApiError(403, "name_required")
    return current


CurrentSession = Annotated[SignedIn, Depends(named)]


def owner(current: CurrentSession) -> SignedIn:
    # A dependency, not a check in the handler: FastAPI runs it before validating the body, so
    # anyone else gets 403 whatever they send.
    if current.role != "owner":
        raise ApiError(403, "owner_only")
    return current


CurrentOwner = Annotated[SignedIn, Depends(owner)]

router = APIRouter(prefix="/api", tags=["session"])


class SessionOut(BaseModel):
    user_id: UUID
    tenant_id: UUID
    member_id: UUID
    role: str
    email: str
    display_name: str | None
    name: str | None  # the person's own; None until they give it (ZIF-131)
    locale: Locale | None  # the person's own language (ZIF-102); None: they chose none
    business_name: str
    currency: str
    slug: str  # ZIF-145: the console builds the public booking-page address from this


def describe(db: Session, user_id: UUID) -> SessionOut:
    """The signed-in person as the web app shows them; db is a tenant_context for their business."""
    row = db.execute(
        text("""
        SELECT m.user_id, m.tenant_id, m.id AS member_id, m.role, m.display_name, u.email, u.name,
               u.locale, t.name AS business_name, t.currency, t.slug
        FROM memberships m JOIN users u ON u.id = m.user_id JOIN tenants t ON t.id = m.tenant_id
        WHERE m.user_id = :user_id AND m.role <> 'removed'
        """),
        {"user_id": user_id},
    ).first()
    if row is None:  # the membership was removed while this request was under way
        raise ApiError(401, "unauthenticated")
    return SessionOut.model_validate(row, from_attributes=True)


@router.get("/session", responses={401: {"model": Error}})
def read(current: AnySession, response: Response) -> SessionOut:
    # One person's identity: never for a shared cache.
    response.headers["Cache-Control"] = "no-store"
    return describe(current.db, current.user_id)


PASSWORD_UNCHANGED = text("SELECT password_unchanged(:user_id, :hash)")


def start(session: Session, request: Request, user_id: UUID, password_hash: str) -> Started:
    """Sign user_id in on this browser: whatever session it had ends here, whoever it belonged to.
    The person's account session starts with it (ZIF-146), so a console sign-in also fills in a
    booking page; password_hash is the stored hash the caller verified (start_account).

    session is a tenant_context for the business; returns the new cookies' tokens.
    """
    # The lock order every writer keeps (CONTRIBUTING): password_credentials, then sessions, then
    # account_sessions. The stored hash first, FOR SHARE: a reset either already won (401) or waits.
    if not session.scalar(PASSWORD_UNCHANGED, {"user_id": user_id, "hash": password_hash}):
        raise ApiError(401, "invalid_credentials", headers=account_cookie_cleared())
    # create() before any session row is touched: it may wait on the membership (a removal in
    # flight), and must do so holding no session row, or it deadlocks against members.remove
    # deleting that row.
    token = create(
        session,
        user_id,
        ip=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )
    if old := request.cookies.get(COOKIE):
        session.execute(
            text("DELETE FROM sessions WHERE id_hash = :id_hash"), {"id_hash": hash_token(old)}
        )
    # account_sessions last.
    account_token = start_account(session, request, user_id, password_hash, hash_token(token))
    record(session, request, "sign_in_succeeded", actor_user_id=user_id)
    return Started(token, account_token)


class Credentials(BaseModel):
    email: passwords.Email
    password: str = Field(min_length=1, max_length=passwords.MAX_PASSWORD)
    # Only looked at once the account has FAILURES_BEFORE_CHALLENGE recent failures (ZB-01).
    turnstile_token: Annotated[str, StringConstraints(max_length=turnstile.MAX_TOKEN)] | None = None


def limit_attempt(
    email: str, address_key: str, turnstile_token: str | None, ip: str | None
) -> None:
    """Sign-in's checks on a password attempt for email, after the caller's own address limit.

    At most PER_ADDRESS_LIMIT attempts (attempt_key) from address_key, the caller's default ip_key:
    IPv6 per /64, not the address limit's /48, which is shared too widely to key one person's
    sign-in on. Once the account has FAILURES_BEFORE_CHALLENGE recent wrong passwords from
    anywhere, admin sign-in included (count_failure), a Turnstile challenge, never a lock. The
    failures are only read here: an attempt refused before its password is checked adds none.
    """
    if limits.hit({attempt_key(email, address_key): PER_ADDRESS_LIMIT}, SIGN_IN_WINDOW):
        raise ApiError(429, "rate_limited")
    require_challenge("sign_in", email, turnstile_token, ip)


def attempt_key(email: str, address_key: str) -> str:
    """The key of the PER_ADDRESS_LIMIT password attempts at email from address_key (an ip_key).
    Admin sign-in charges business sign-in's, address_key ip_key("sign_in", ip), with its own."""
    return limits.email_key("sign_in", f"{email}|{address_key}")


def failures_key(email: str) -> str:
    """The one count of wrong passwords for email, whichever route they came by (ZIF-315): guesses
    spread over the routes get no further than one route allows, and the failure that starts the
    challenge is one exact number, so it warns once."""
    return limits.email_key("sign_in_failed", email)


def require_challenge(action: str, email: str, turnstile_token: str | None, ip: str | None) -> None:
    """429 challenge_required once email's recent failures (count_failure) reach
    FAILURES_BEFORE_CHALLENGE, unless turnstile_token passes for action. Only reads the failures."""
    failures = limits.count(failures_key(email), SIGN_IN_WINDOW)
    # No token is refused before verify(): with Turnstile switched off, verify() passes anything.
    if failures >= FAILURES_BEFORE_CHALLENGE and (
        not turnstile_token or not turnstile.verify(turnstile_token, ip, action=action)
    ):
        raise ApiError(429, "challenge_required")


def count_failure(email: str) -> bool:
    """A wrong password for email (an unknown email too): one more towards its challenge. True when
    this failure is the one that starts it: exactly one is, however many land at once."""
    return limits.charge(failures_key(email), SIGN_IN_WINDOW) == FAILURES_BEFORE_CHALLENGE


# Whether the email's account is a platform admin's (0117). It reads the stored hash itself: the one
# a caller checked is stale once a reset lands. One row for an unknown email too, and the same call.
IS_ADMIN_EMAIL = text("""
SELECT is_admin_account(a.user_id, a.password_hash)
FROM (SELECT) one LEFT JOIN account_by_email(:email) a ON true
""")


def report_failure(email: str, target: str | None) -> None:
    """count_failure, and one line logged when this failure starts the challenge: a warning for a
    platform admin's email. For every route but admin sign-in, which warns whoever's email it is.

    The lookup is asked for every email that gets there, an unknown one too, and one line is logged
    whatever the answer: the work tells no one who is an admin (ZIF-249). Call it before anything
    else that can fail: no later failure in the window reports it.
    """
    if not count_failure(email):
        return
    with SessionLocal.begin() as session:
        is_admin = session.scalar(IS_ADMIN_EMAIL, {"email": email})
    if is_admin:
        logger.warning("admin sign-in failures", extra={"target": target})
    else:
        logger.info("sign-in failures", extra={"target": target})


def check_credentials(credentials: Credentials, request: Request) -> Row[Any]:
    """Sign-in's checks, shared by the business and the account sign-in (ZIF-146) so both spend one
    budget of guesses: the limits, the challenge, and the password. Returns account_by_email's row.

    An unknown email and a wrong password get the same answer, and cost the same time.
    """
    ip = request.client.host if request.client else None
    # Every attempt counts, before anything else, so a correct password doesn't get past the limit.
    # Alone: an address over its limit charges no account's key.
    if limits.hit(
        {limits.ip_key("sign_in", ip, v6_prefix=limits.AUTH_V6_PREFIX): 50}, SIGN_IN_WINDOW
    ):
        raise ApiError(429, "rate_limited")
    limit_attempt(credentials.email, limits.ip_key("sign_in", ip), credentials.turnstile_token, ip)
    with SessionLocal.begin() as session:
        account = session.execute(
            text("SELECT * FROM account_by_email(:email)"), {"email": credentials.email}
        ).first()
    # No database connection is held while hashing.
    if not passwords.verify(account.password_hash if account else None, credentials.password):
        target = f"user:{account.user_id}" if account else None
        report_failure(credentials.email, target)
        # One insert either way; the account, if any, only as its id. Never the email typed.
        with SessionLocal.begin() as session:
            record(session, request, "sign_in_failed", actor_user_id=None, target=target)
        raise ApiError(401, "invalid_credentials")
    assert account is not None
    end_previous_account_session(request)
    return account


@router.post(
    "/session",
    responses={status: {"model": Error} for status in (401, 403, 415, 422, 429, 503)},
)
def sign_in(credentials: Credentials, request: Request, response: Response) -> SessionOut:
    """Sign in with email and password, into the oldest business the person belongs to, and to
    their account (ZIF-146).

    An unknown email and a wrong password get the same answer, and cost the same time.
    """
    account = check_credentials(credentials, request)
    if account.tenant_id is None:
        # ZIF-251: start_account stays over a yes/no admin check (is_admin_account): it tells a
        # stale hash (401) from a non-admin (403), where a yes/no check answers false for both.
        # Never committed: no account session starts here for anyone else either.
        with SessionLocal() as session:
            is_admin = (
                start_account(session, request, account.user_id, account.password_hash) is None
            )
        if is_admin:
            raise ApiError(403, "use_admin_sign_in", headers=account_cookie_cleared())
        raise ApiError(403, "no_tenant", headers=account_cookie_cleared())
    with tenant_context(account.tenant_id) as session:
        # account_by_email puts suspended businesses last, so this one is all the person has.
        # Not business_settings.suspended: that module imports this one.
        if session.scalar(
            text("SELECT suspended_at IS NOT NULL FROM tenants WHERE id = :t"),
            {"t": account.tenant_id},
        ):
            logger.info("sign-in refused: business suspended")  # tenant_context binds tenant_id
            raise ApiError(403, "business_suspended", headers=account_cookie_cleared())
        # ZIF-78: past the password check, as the suspension, so it tells nothing more than a
        # correct password already does. account_by_email puts paused memberships last too.
        if session.scalar(LIVE_PLACE, {"u": account.user_id}) is False:
            logger.info("sign-in refused: place paused")
            raise ApiError(403, "place_paused", headers=account_cookie_cleared())
        if not session.scalar(
            text("SELECT password_unchanged(:user_id, :hash)"),
            {"user_id": account.user_id, "hash": account.password_hash},
        ):  # reset while it was being checked
            raise ApiError(401, "invalid_credentials", headers=account_cookie_cleared())
        try:
            started = start(session, request, account.user_id, account.password_hash)
        except ValueError:  # the membership went away since the lookup
            raise ApiError(403, "no_tenant", headers=account_cookie_cleared()) from None
        signed_in_as = describe(session, account.user_id)
    set_cookies(response, started)
    response.headers["Cache-Control"] = "no-store"
    return signed_in_as


def end_browser_sessions(request: Request, response: Response) -> None:
    """End this browser's sessions of both kinds, whoever they belong to, and clear both cookies
    (ZIF-146: any sign-out ends both). Needs no live session: an expired cookie is cleared all the
    same. Each kind in its own transaction, as each event belongs to its own place: the account's in
    none, the business's in that business. The account first: deleting the business session would
    delete a bound account session with it (0057) and its event would go unrecorded."""
    if token := request.cookies.get(ACCOUNT_COOKIE):
        with SessionLocal.begin() as session:
            user_id = session.scalar(
                text("SELECT end_account_session(:h)"), {"h": hash_token(token)}
            )
            if user_id:
                record(
                    session,
                    request,
                    "account_signed_out",
                    actor_user_id=user_id,
                    target=f"user:{user_id}",
                )
    if token := request.cookies.get(COOKIE):
        with SessionLocal.begin() as session:
            ended = session.execute(
                text("DELETE FROM sessions WHERE id_hash = :id_hash RETURNING tenant_id, user_id"),
                {"id_hash": hash_token(token)},
            ).first()
            if ended:
                join_tenant(session, ended.tenant_id)
                record(session, request, "signed_out", actor_user_id=ended.user_id)
    clear_cookie(response)
    clear_account_cookie(response)


@router.delete("/session", status_code=204, responses={415: {"model": Error}})
def sign_out(request: Request, response: Response) -> None:
    """Sign out this browser, of the business and of the account (ZIF-146). Needs no live session:
    an expired cookie is cleared all the same."""
    end_browser_sessions(request, response)


# Sign out everywhere, in the lock order every writer keeps (CONTRIBUTING): the person's business
# sessions first, then their account sessions. A password reset deletes them in the same order, so
# the two never wait on each other the other way round (a deadlock, answered 500). The business rows
# are locked, not deleted, first: end_account_sessions finds the person through a live session hash,
# which on the console is one of them.
EVERY_SESSION = (
    text("SELECT 1 FROM sessions WHERE user_id = :u FOR UPDATE"),
    text("SELECT end_account_sessions(:h)"),
    text("DELETE FROM sessions WHERE user_id = :u"),
)


def end_every_session(db: Session, user_id: UUID, id_hash: bytes) -> bool:
    """End every session of user_id, of both kinds, on every browser; id_hash is the caller's own
    live session, of either kind. False when that session ended meanwhile."""
    params = {"u": user_id, "h": id_hash}
    db.execute(EVERY_SESSION[0], params)
    ended = db.scalar(EVERY_SESSION[1], params)
    db.execute(EVERY_SESSION[2], params)
    return ended is not None


@router.delete(
    "/sessions", status_code=204, responses={401: {"model": Error}, 415: {"model": Error}}
)
def sign_out_everywhere(current: AnySession, request: Request, response: Response) -> None:
    """Sign the user out of every session, in every tenant, and of every account session
    (ZIF-146)."""
    token = request.cookies.get(COOKIE)
    assert token is not None  # AnySession resolved it
    end_every_session(current.db, current.user_id, hash_token(token))
    record(current.db, request, "signed_out_everywhere", actor_user_id=current.user_id)
    clear_cookie(response)
    clear_account_cookie(response)
