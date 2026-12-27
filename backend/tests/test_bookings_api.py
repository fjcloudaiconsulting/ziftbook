"""POST /api/public/businesses/{tenant_id}/services/{service_id}/bookings (ZIF-51): the route end
to end, concurrency, and anti-abuse.

READ FIRST (spec SS14.0). This file must NOT monkeypatch availability.now: the write path takes
its clock from Postgres (row.now), so pinning the app clock and posting a date computed from it
would post a date months in the past as far as the transaction is concerned, and every candidate
would be refused. Every day here is computed from the REAL clock, two days out, with working hours
seeded on every weekday so the test never cares which weekday it lands on.
"""

import json
import os
import threading
import urllib.parse
import urllib.request
import uuid
import weakref
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from datetime import time as time_cls
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from psycopg.errors import QueryCanceled
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import NullPool

from app import auth, availability, bookings, clients, limits, members, schedule, turnstile
from app.db import SessionLocal, tenant_context
from app.main import create_app
from app.schedule import to_utc
from tests.conftest import (
    People,
    add_membership,
    add_user,
    closed,
    delete_bookings,
    email_of,
    events,
    fresh_address,
    fresh_email,
    member_id,
    migrate_tenant_context,
    new_client,
    points,
    put_settings,
    save_setting,
    set_role,
    signed_in,
    wait_until_blocked,
)
from tests.test_availability_api import (
    assign,
    new_service,
    seed_booking,
    set_display_name,
    weekdays,
)
from tests.test_opening_hours import seed_opening
from tests.test_turnstile import FakeAnswer
from tests.test_working_hours import seed

ZONE = "Europe/Amsterdam"
# The business's date, never the host's: on a UTC host between 22:00 and 24:00 the host is still
# on yesterday, and every "two days out" would land one day nearer (ZIF-54 F1).
TODAY = datetime.now(ZoneInfo(ZONE)).date()
DAY = TODAY + timedelta(days=2)


@pytest.fixture
def app(people: People) -> FastAPI:
    return create_app()


@pytest.fixture
def owner(app: FastAPI, people: People) -> TestClient:
    return signed_in(app, people.a, people.both)


@pytest.fixture(autouse=True)
def _published(people: People) -> None:
    """ZIF-145: every test in this file exercises the public booking POST, gated on published.
    Seeded once, here, rather than in every test; a fence that needs unpublished flips it back
    through the owner PUT, never a second save_setting."""
    save_setting(people.a, "published", True)


@pytest.fixture
def ready(people: People, owner: TestClient) -> str:
    """A 30-minute service performed by the owner, who works 09:00-17:00 every day."""
    service_id = new_service(owner)
    seed(people.a, people.both, weekdays("09:00", "17:00"))
    assign(people.a, service_id, member_id(people.a, people.both))
    return service_id


def at(clock_time: str, day: date = DAY) -> str:
    """A local time on `day` (default: two real days out), as the API writes it, in UTC."""
    instant = to_utc(day, time_cls.fromisoformat(clock_time), ZONE)
    return instant.strftime("%Y-%m-%dT%H:%M:%SZ")


def booking_url(tenant_id: object, service_id: object) -> str:
    return f"/api/public/businesses/{tenant_id}/services/{service_id}/bookings"


# Clients post_booking signed in itself, and as which address: a later call with another address
# signs in again. One account per address, however many bookings it makes; a lock, because
# concurrency tests post from threads.
HELPER_SESSIONS: weakref.WeakKeyDictionary[TestClient, str] = weakref.WeakKeyDictionary()
HELPER_USERS: dict[str, uuid.UUID] = {}
HELPER_LOCK = threading.Lock()


def sign_in_as(client: TestClient, tenant_id: object, email: str) -> None:
    """The public POST books as the signed-in address, or as a guest when nobody is signed in. This
    signs in a member of the business with exactly this address, and its session on this client. No
    hours and no service: never a candidate. A session proves the address whatever its business, so
    an unknown business borrows the newest real one (its POST must still answer 404, not 403)."""
    with HELPER_LOCK:
        if email not in HELPER_USERS:
            # As the migrate role: the app role creates no user (ZB-10).
            migrate = create_engine(os.environ["ZIF_MIGRATE_DATABASE_URL"], poolclass=NullPool)
            try:
                HELPER_USERS[email] = add_user(migrate, email, name="Guest")
            finally:
                migrate.dispose()
        user_id = HELPER_USERS[email]
        with SessionLocal.begin() as session:
            home = session.scalar(
                text(
                    "SELECT coalesce((SELECT id FROM tenants WHERE id = :t), "
                    "(SELECT id FROM tenants ORDER BY id DESC LIMIT 1))"
                ),
                {"t": str(tenant_id)},
            )
        # As the migrate role: the app role inserts no membership (ZB-10).
        migrate = create_engine(os.environ["ZIF_MIGRATE_DATABASE_URL"], poolclass=NullPool)
        try:
            with migrate_tenant_context(migrate, home) as conn:
                conn.execute(
                    text(
                        "INSERT INTO memberships (tenant_id, user_id, role) "
                        "VALUES (current_setting('app.tenant_id')::uuid, :u, 'worker') "
                        "ON CONFLICT DO NOTHING"
                    ),
                    {"u": user_id},
                )
        finally:
            migrate.dispose()
        with tenant_context(home) as session:
            token = auth.create(session, user_id, ip=None, user_agent=None)
    client.cookies.set(auth.COOKIE, token)
    HELPER_SESSIONS[client] = email


def post_booking(
    client: TestClient, tenant_id: object, service_id: object, **overrides: Any
) -> Response:
    """The public booking POST, signed in as the posted address (ZIF-117) unless the test's own
    client already holds a session it chose."""
    body: dict[str, Any] = {
        "starts_at": at("09:00"),
        "name": "Guest",
        "email": fresh_email(),
        "phone": "+31612345678",
        "policy_version": clients.policy_version_for("en"),
        "consents": {},
        **overrides,
    }
    mine = HELPER_SESSIONS.get(client)
    if (auth.COOKIE not in client.cookies or mine is not None) and mine != body["email"]:
        sign_in_as(client, tenant_id, body["email"])
    return client.post(booking_url(tenant_id, service_id), json=body)


# 14: GUARD. The happy path.
def test_a_guest_books_a_slot_the_public_page_offered(
    people: People, app: FastAPI, ready: str, metric_reader: InMemoryMetricReader
) -> None:
    client = new_client(app)
    availability_response = client.get(
        f"/api/public/businesses/{people.a}/services/{ready}/availability",
        params={"from": DAY.isoformat(), "to": DAY.isoformat()},
    )
    assert availability_response.status_code == 200
    slot = availability_response.json()["slots"][0]

    response = post_booking(client, people.a, ready, starts_at=slot)

    assert response.status_code == 201
    body = response.json()
    assert set(body) == {
        "id",
        "status",
        "starts_at",
        "ends_at",
        "duration_minutes",
        "service_name",
        "price",
        "worker_id",
        "worker_display_name",
        "cancellation_policy_text",
        "payment",
        # ZIF-146: whether this browser's own session placed it (tests/test_proven_booking.py).
        "placed_by_account",
    }
    assert body["status"] == "pending"
    assert response.headers["cache-control"] == "no-store"
    # M7 fence. Kills: a counter with the wrong source.
    assert {
        p.attributes["booking.source"]: p.value
        for p in points(metric_reader, "ziftbook.booking.created")
    } == {"booking_page": 1}
    closed(metric_reader)

    second = client.get(
        f"/api/public/businesses/{people.a}/services/{ready}/availability",
        params={"from": DAY.isoformat(), "to": DAY.isoformat()},
    )
    assert slot not in second.json()["slots"]


# 15: GUARD.
def test_auto_confirm_makes_the_booking_confirmed_with_no_expiry(
    people: People, app: FastAPI, owner: TestClient, ready: str
) -> None:
    assert put_settings(owner, {"auto_confirm": True}).status_code == 200

    response = post_booking(new_client(app), people.a, ready, starts_at=at("09:00"))

    assert response.status_code == 201
    assert response.json()["status"] == "confirmed"
    with tenant_context(people.a) as session:
        row = session.execute(
            text("SELECT expires_at, auto_confirm_at_booking FROM bookings WHERE id = :id"),
            {"id": response.json()["id"]},
        ).one()
    assert row.expires_at is None
    assert row.auto_confirm_at_booking is True


# 15b: FENCE - ZIF-97, the reason migration 0026 snapshots worker_display_name at all. No other
# booking test ever sets memberships.display_name, so it is None in every fixture and
# `worker_display_name=None` passed unconditionally. Wrong impl: drop `worker_display_name` from
# INSERT_BOOKING's column list and from BookingOut, or pass `None` for it.
def test_the_workers_display_name_is_snapshotted_and_answered(
    people: People, app: FastAPI, ready: str
) -> None:
    set_display_name(people.a, member_id(people.a, people.both), "Ada Lovelace")

    response = post_booking(new_client(app), people.a, ready, starts_at=at("09:00"))

    assert response.status_code == 201
    assert response.json()["worker_display_name"] == "Ada Lovelace"
    with tenant_context(people.a) as session:
        stored = session.scalar(
            text("SELECT worker_display_name FROM bookings WHERE id = :id"),
            {"id": response.json()["id"]},
        )
    assert stored == "Ada Lovelace"


# 16: FENCE - ruling 3. Wrong impl: delete step 12 (the member_slots re-derivation).
def test_a_start_inside_a_buffer_tail_is_refused(
    people: People, app: FastAPI, owner: TestClient
) -> None:
    service_id = new_service(owner, duration_minutes=30)
    seed(people.a, people.both, weekdays("09:00", "17:00"))
    assign(people.a, service_id, member_id(people.a, people.both))
    save_setting(people.a, "buffer_pct", 20)
    client = new_client(app)
    first = post_booking(client, people.a, service_id, starts_at=at("10:00"))
    assert first.status_code == 201

    response = post_booking(
        client, people.a, service_id, email=fresh_email(), starts_at=at("10:30")
    )

    assert (response.status_code, response.json()) == (409, {"code": "slot_unavailable"})


# 17: FENCE (same wrong impl as 16). Split into three tests: each seeds its own worker's hours
# once, since working_hours' own exclusion constraint refuses a second overlapping seed of the
# same member (a fresh `people` fixture per test keeps them from interfering with each other).
def test_an_off_grid_start_is_refused(people: People, app: FastAPI, owner: TestClient) -> None:
    service_id = new_service(owner)
    seed(people.a, people.both, weekdays("09:00", "17:00"))
    assign(people.a, service_id, member_id(people.a, people.both))

    response = post_booking(new_client(app), people.a, service_id, starts_at=at("09:07"))

    assert (response.status_code, response.json()) == (409, {"code": "slot_unavailable"})


def test_a_start_before_the_opening_envelope_is_refused(
    people: People, app: FastAPI, owner: TestClient
) -> None:
    service_id = new_service(owner)
    seed(people.a, people.both, weekdays("09:00", "17:00"))
    assign(people.a, service_id, member_id(people.a, people.both))
    seed_opening(people.a, [(w, "10:00", "17:00") for w in range(1, 8)])

    response = post_booking(new_client(app), people.a, service_id, starts_at=at("09:00"))

    assert (response.status_code, response.json()) == (409, {"code": "slot_unavailable"})


def test_a_start_after_the_workers_own_hours_is_refused(
    people: People, app: FastAPI, owner: TestClient
) -> None:
    service_id = new_service(owner)
    seed(people.a, people.both, weekdays("09:00", "10:00"))
    assign(people.a, service_id, member_id(people.a, people.both))

    response = post_booking(new_client(app), people.a, service_id, starts_at=at("11:00"))

    assert (response.status_code, response.json()) == (409, {"code": "slot_unavailable"})


# 18: FENCE (same wrong impl as 16). Per SS14.0 rules 3-5: never a past time for min_notice.
def test_a_start_in_the_past_or_inside_min_notice_or_beyond_the_horizon_is_refused(
    people: People, app: FastAPI, owner: TestClient, ready: str
) -> None:
    client = new_client(app)

    past = post_booking(client, people.a, ready, starts_at=at("09:00", TODAY - timedelta(days=1)))
    assert (past.status_code, past.json()) == (409, {"code": "slot_unavailable"})

    assert put_settings(owner, {"min_notice_minutes": 10080}).status_code == 200  # seven days
    notice = post_booking(client, people.a, ready, email=fresh_email(), starts_at=at("09:00"))
    assert (notice.status_code, notice.json()) == (409, {"code": "slot_unavailable"})
    assert put_settings(owner, {"min_notice_minutes": 60}).status_code == 200

    assert put_settings(owner, {"booking_horizon_days": 1}).status_code == 200
    # Stay beyond tomorrow even if midnight passed since DAY was computed at collection.
    beyond = at("09:00", DAY + timedelta(days=2))
    horizon = post_booking(client, people.a, ready, email=fresh_email(), starts_at=beyond)
    assert (horizon.status_code, horizon.json()) == (409, {"code": "slot_unavailable"})


# 18b: FENCE, made falsifiable. Wrong impl: pass availability.now() instead of row.now.
def test_the_write_path_takes_its_clock_from_postgres(
    people: People, app: FastAPI, owner: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    service_id = new_service(owner)
    seed(people.a, people.both, weekdays("00:00", "23:45"))
    assign(people.a, service_id, member_id(people.a, people.both))
    save_setting(people.a, "min_notice_minutes", 60)
    real_now = datetime.now(UTC)
    # The GET runs BEFORE the monkeypatch, deliberately: under the skewed clock the GET's own
    # `earliest` moves too and it would refuse to offer the band this test needs. Asking the engine
    # for the slot - rather than computing one - is also what removes the time dependence: a
    # computed start was 409'd by a CORRECT implementation for the half hour a day when
    # `local_now + 90 min` could not fit before 23:45, and silently pytest.skip'd near midnight.
    today = real_now.astimezone(ZoneInfo(ZONE)).date()
    offered = new_client(app).get(
        f"/api/public/businesses/{people.a}/services/{service_id}/availability",
        params={"from": today.isoformat(), "to": (today + timedelta(days=1)).isoformat()},
    )
    assert offered.status_code == 200
    # The discriminating band: past the REAL 60-minute notice, still inside the SKEWED clock's
    # (skewed now is +2h, so its earliest is +3h). Five minutes of slack at each end so a slot
    # landing on a boundary cannot make this flap. A 110-minute band on a 15-minute grid over
    # 00:00-23:45 always holds a start; only 23:15-00:00 is empty, and that is 45 minutes.
    band = [
        slot
        for slot in offered.json()["slots"]
        if real_now + timedelta(minutes=65)
        < datetime.fromisoformat(slot)
        < real_now + timedelta(minutes=175)
    ]
    assert band, f"no slot between +65 and +175 minutes of {real_now}"
    monkeypatch.setattr(availability, "now", lambda: real_now + timedelta(hours=2))

    response = post_booking(new_client(app), people.a, service_id, starts_at=band[0])

    assert response.status_code == 201, response.json()


# 18c: FENCE - B1.
@pytest.mark.parametrize("instant", ["0001-01-01T00:00:00+00:00", "9999-12-31T23:59:59+00:00"])
def test_a_year_one_or_year_9999_start_is_a_422_not_a_500(
    people: People, app: FastAPI, ready: str, instant: str
) -> None:
    response = post_booking(new_client(app), people.a, ready, starts_at=instant)

    assert (response.status_code, response.json()) == (422, {"code": "invalid_request"})


# 18d: FENCE - B1b.
def test_a_string_start_and_a_string_member_id_are_accepted(
    people: People, app: FastAPI, ready: str
) -> None:
    worker = str(member_id(people.a, people.both))

    response = post_booking(
        new_client(app), people.a, ready, starts_at=at("09:00"), member_id=worker
    )

    assert response.status_code == 201


# 19: FENCE.
def test_a_worker_not_assigned_to_the_service_is_refused_without_probing(
    people: People, app: FastAPI, ready: str
) -> None:
    client = new_client(app)
    other_business_member = member_id(people.b, people.only_b)
    unassigned_member = member_id(people.a, people.only_a)
    for candidate in (other_business_member, unassigned_member, uuid.uuid4()):
        response = post_booking(
            client,
            people.a,
            ready,
            email=fresh_email(),
            starts_at=at("09:00"),
            member_id=str(candidate),
        )
        assert (response.status_code, response.json()) == (409, {"code": "slot_unavailable"})


# 20: FENCE, but of ONE thing only: that the candidate query considers EVERY assigned worker.
# Wrong impl: add `LIMIT 1` to CANDIDATES. It is not a test of the lock (rows 50 and 51 are) and it
# is not a test of load spreading (row 21g is): under the tenant lock each loser re-derives and the
# workers already taken have left `eligible`, so `load` never decides anything here.
def test_three_concurrent_bookers_and_three_free_workers_all_get_a_booking(
    people: People, app: FastAPI, owner: TestClient, migrate_engine: Engine
) -> None:
    third_user = add_user(migrate_engine)
    add_membership(people.a, third_user)
    try:
        service_id = new_service(owner)
        third_worker = member_id(people.a, third_user)
        workers = [member_id(people.a, u) for u in (people.only_a, people.both, third_user)]
        for user in (people.only_a, people.both, third_user):
            seed(people.a, user, weekdays("09:00", "17:00"))
        assign(people.a, service_id, *workers)
        barrier = threading.Barrier(3)
        results: list[Response] = []
        lock = threading.Lock()

        def book_one() -> None:
            barrier.wait(timeout=10)
            response = post_booking(
                new_client(app), people.a, service_id, email=fresh_email(), starts_at=at("09:00")
            )
            with lock:
                results.append(response)

        threads = [threading.Thread(target=book_one) for _ in range(3)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        assert not any(thread.is_alive() for thread in threads)

        assert [r.status_code for r in results] == [201, 201, 201]
        booked_workers = {r.json()["worker_id"] for r in results}
        assert booked_workers == {str(w) for w in workers}
        assert third_worker in workers
    finally:
        # Bookings reference memberships with no ON DELETE (migration 0026): clear them first, as
        # the migrate role, exactly as the `people` fixture's own teardown does.
        with migrate_engine.begin() as conn:
            delete_bookings(conn, (people.a,))
        # The app role has no DELETE on memberships (ZB-10).
        with migrate_tenant_context(migrate_engine, people.a) as conn:
            conn.execute(text("DELETE FROM memberships WHERE user_id = :u"), {"u": third_user})
        with migrate_engine.begin() as conn:
            conn.execute(text("DELETE FROM users WHERE id = :u"), {"u": third_user})


# 21: GUARD, code changed. The AC's surviving half.
def test_two_concurrent_bookers_and_one_worker_give_one_201_and_one_clean_409(
    people: People, app: FastAPI, ready: str
) -> None:
    barrier = threading.Barrier(2)
    results: list[Response] = []
    lock = threading.Lock()

    def book_one() -> None:
        barrier.wait(timeout=10)
        response = post_booking(
            new_client(app), people.a, ready, email=fresh_email(), starts_at=at("09:00")
        )
        with lock:
            results.append(response)

    threads = [threading.Thread(target=book_one) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert not any(thread.is_alive() for thread in threads)

    statuses = sorted(r.status_code for r in results)
    assert statuses == [201, 409]
    losing = next(r for r in results if r.status_code == 409)
    assert losing.json() == {"code": "slot_unavailable"}
    with tenant_context(people.a) as session:
        count = session.scalar(text("SELECT count(*) FROM bookings"))
    assert count == 1


def commit_bypassing_the_lock(
    tenant_id: uuid.UUID, service_id: str, worker_id: uuid.UUID, starts_at: str
) -> None:
    """Commit a conflicting booking directly, taking NO advisory lock: the writer the candidate
    loop's 23P01 branch exists for. tests/test_availability_api.py's seed_booking cannot serve here
    because it DOES take the lock, and would block behind the request under test."""
    with tenant_context(tenant_id) as session:
        client_id = session.scalar(
            text(
                "INSERT INTO clients (tenant_id, name) "
                "VALUES (current_setting('app.tenant_id')::uuid, 'Direct') RETURNING id"
            )
        )
        service_row = session.execute(
            text(
                "SELECT name, price_amount_minor, price_currency, duration_minutes "
                "FROM services WHERE id = :id"
            ),
            {"id": service_id},
        ).one()
        start = datetime.fromisoformat(starts_at.replace("Z", "+00:00"))
        session.execute(
            text("""
            INSERT INTO bookings (tenant_id, client_id, worker_id, service_id, starts_at, ends_at,
                status, source, service_name, price_amount_minor, price_currency,
                duration_minutes, auto_confirm_at_booking, free_cancellation_hours,
                reschedule_cutoff_hours)
            VALUES (current_setting('app.tenant_id')::uuid, :client_id, :worker_id, :service_id,
                    :starts_at, :ends_at, 'confirmed', 'merchant', CAST(:service_name AS jsonb),
                    :price_amount_minor, :price_currency, :duration_minutes, true, 48, 24)
            """),
            {
                "client_id": client_id,
                "worker_id": worker_id,
                "service_id": service_id,
                "starts_at": start,
                "ends_at": start + timedelta(minutes=service_row.duration_minutes),
                "service_name": json.dumps(dict(service_row.name)),
                "price_amount_minor": service_row.price_amount_minor,
                "price_currency": service_row.price_currency,
                "duration_minutes": service_row.duration_minutes,
            },
        )


# 21c: FENCE - the AC's other half, part 2 (test_bookings_db's 21b is part 1).
def test_a_conflicting_row_committed_mid_request_is_a_409_slot_taken(
    people: People, app: FastAPI, ready: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    worker = member_id(people.a, people.both)
    real_booked = availability.booked
    paused_once = threading.Event()
    paused = threading.Event()
    release = threading.Event()

    def paused_booked(db: Any, members_: Any, start: Any, end: Any, *, exclude: Any = None) -> Any:
        result = real_booked(db, members_, start, end, exclude=exclude)
        if not paused_once.is_set():
            paused_once.set()
            paused.set()
            release.wait(timeout=10)
        return result

    monkeypatch.setattr(availability, "booked", paused_booked)
    results: dict[str, Response] = {}

    def request_thread() -> None:
        results["response"] = post_booking(new_client(app), people.a, ready, starts_at=at("09:00"))

    thread = threading.Thread(target=request_thread)
    thread.start()
    assert paused.wait(timeout=10)

    commit_bypassing_the_lock(people.a, ready, worker, at("09:00"))
    release.set()
    thread.join(timeout=10)
    assert not thread.is_alive()

    response = results["response"]
    assert (response.status_code, response.json()) == (409, {"code": "slot_taken"})


# 21f: FENCE - the candidate loop is a LOOP, not one attempt. Wrong impl:
# `queue = sorted(eligible, key=...)[:1]`. Both existing 23P01 and 23503 tests have exactly one
# candidate, so `continue` and `break` are indistinguishable there and the truncation was green.
# Two workers, and the one the queue puts FIRST is taken out from under us between step 11 and the
# insert; the booking must land on the second.
def test_the_loop_moves_to_the_next_candidate_when_the_first_is_taken(
    people: People, app: FastAPI, owner: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    service_id = new_service(owner)
    for user in (people.both, people.only_a):
        seed(people.a, user, weekdays("09:00", "17:00"))
    # Both loads are 0, so the queue is worker_id ascending: [0] is the head it must skip.
    workers = sorted([member_id(people.a, people.both), member_id(people.a, people.only_a)])
    assign(people.a, service_id, *workers)
    real_booked = availability.booked
    paused_once = threading.Event()
    paused = threading.Event()
    release = threading.Event()

    def paused_booked(db: Any, members_: Any, start: Any, end: Any, *, exclude: Any = None) -> Any:
        result = real_booked(db, members_, start, end, exclude=exclude)
        if not paused_once.is_set():
            paused_once.set()
            paused.set()
            release.wait(timeout=10)
        return result

    monkeypatch.setattr(availability, "booked", paused_booked)
    results: dict[str, Response] = {}

    def request_thread() -> None:
        results["response"] = post_booking(
            new_client(app), people.a, service_id, starts_at=at("09:00")
        )

    thread = threading.Thread(target=request_thread)
    thread.start()
    assert paused.wait(timeout=10)

    commit_bypassing_the_lock(people.a, service_id, workers[0], at("09:00"))
    release.set()
    thread.join(timeout=10)
    assert not thread.is_alive()

    response = results["response"]
    assert response.status_code == 201, response.json()
    assert response.json()["worker_id"] == str(workers[1])


# 21g: FENCE - "least loaded that day", a written acceptance criterion. Wrong impl:
# `queue = sorted(eligible)` (drop the `key=lambda m: (load[m], m)`). The existing 3-booker test
# cannot see this: under the tenant lock each loser re-derives and the taken worker has already
# left `eligible`, so `load` never decides anything there. Here the load is PRE-EXISTING, and the
# busier worker is deliberately the one that sorts FIRST by id, so dropping the key is red every
# run rather than half of them.
def test_a_booking_goes_to_the_least_loaded_worker_that_day(
    people: People, app: FastAPI, owner: TestClient
) -> None:
    service_id = new_service(owner)
    for user in (people.both, people.only_a):
        seed(people.a, user, weekdays("09:00", "17:00"))
    workers = sorted([member_id(people.a, people.both), member_id(people.a, people.only_a)])
    assign(people.a, service_id, *workers)
    seed_booking(people.a, service_id, workers[0], at("14:00"), at("14:30"))

    response = post_booking(new_client(app), people.a, service_id, starts_at=at("09:00"))

    assert response.status_code == 201, response.json()
    assert response.json()["worker_id"] == str(workers[1])


# 21d: FENCE - booked()'s TTL carve-out and the step-9 sweep, END TO END through the route. Every
# other booking-seam test monkeypatches availability.booked, so its SQL is only ever asserted for
# statement COUNT. Wrong impl: (a) delete `AND (b.status <> ALL(:expiring) OR b.expires_at > now())`
# from availability.BOOKED - a timed-out pending holds its worker's slot for ever; (b) delete the
# step-9 `db.execute(EXPIRE, ...)` in app/bookings.py - the row never reaches 'expired'.
def test_an_expired_pending_frees_its_slot(people: People, app: FastAPI, ready: str) -> None:
    first = post_booking(new_client(app), people.a, ready, starts_at=at("09:00"))
    assert (first.status_code, first.json()["status"]) == (201, "pending")
    with tenant_context(people.a) as session:
        session.execute(
            text("UPDATE bookings SET expires_at = now() - interval '1 hour' WHERE id = :id"),
            {"id": first.json()["id"]},
        )

    offered = new_client(app).get(
        f"/api/public/businesses/{people.a}/services/{ready}/availability",
        params={"from": DAY.isoformat(), "to": DAY.isoformat()},
    )
    assert at("09:00") in offered.json()["slots"]
    # A DIFFERENT address, as post_booking's default already is: the same one would put
    # max_pending_per_email in play and this would measure the cap instead of the slot.
    second = post_booking(new_client(app), people.a, ready, starts_at=at("09:00"))
    assert second.status_code == 201, second.json()
    with tenant_context(people.a) as session:
        status = session.scalar(
            text("SELECT status FROM bookings WHERE id = :id"), {"id": first.json()["id"]}
        )
    assert status == "expired"


# 21e: FENCE - booked()'s occupying filter, END TO END through the route (same reason as 21d).
# Wrong impl: delete `AND b.status = ANY(:occupying)` from availability.BOOKED - every cancelled,
# declined or expired booking blocks its worker's slot for ever.
def test_a_cancelled_booking_frees_its_slot_through_the_route(
    people: People, app: FastAPI, ready: str
) -> None:
    first = post_booking(new_client(app), people.a, ready, starts_at=at("09:00"))
    assert first.status_code == 201
    with tenant_context(people.a) as session:
        session.execute(
            text("UPDATE bookings SET status = 'cancelled_by_client' WHERE id = :id"),
            {"id": first.json()["id"]},
        )

    offered = new_client(app).get(
        f"/api/public/businesses/{people.a}/services/{ready}/availability",
        params={"from": DAY.isoformat(), "to": DAY.isoformat()},
    )
    assert at("09:00") in offered.json()["slots"]
    second = post_booking(new_client(app), people.a, ready, starts_at=at("09:00"))
    assert second.status_code == 201, second.json()


# 22: GUARD, demoted honestly (see spec SS14.3 for the invariant this leaves unfenced). ZIF-157 B2:
# also for a guest (the tenant advisory lock serialises create() first, so an unlocked upsert cannot
# be shown red here). ZB-19: both from one IP, since the cap counts per address and IP.
@pytest.mark.parametrize("who", ["proven", "guest"])
def test_the_pending_cap_holds_under_two_concurrent_bookings_of_one_address(
    people: People, app: FastAPI, owner: TestClient, who: str
) -> None:
    put_settings(owner, {"max_pending_per_email": 1})
    service_a = new_service(owner)
    service_b = new_service(owner)
    seed(people.a, people.both, weekdays("09:00", "17:00"))
    assign(people.a, service_a, member_id(people.a, people.both))
    assign(people.a, service_b, member_id(people.a, people.both))
    email = fresh_email()
    address = fresh_address()
    barrier = threading.Barrier(2)
    results: list[Response] = []
    lock = threading.Lock()

    def book_one(service_id: str, clock_time: str) -> None:
        barrier.wait(timeout=10)
        post = post_booking if who == "proven" else post_guest
        response = post(
            new_client(app, address), people.a, service_id, email=email, starts_at=at(clock_time)
        )
        with lock:
            results.append(response)

    threads = [
        threading.Thread(target=book_one, args=(service_a, "09:00")),
        threading.Thread(target=book_one, args=(service_b, "11:00")),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert not any(thread.is_alive() for thread in threads)

    statuses = sorted(r.status_code for r in results)
    assert statuses == [201, 429]
    with tenant_context(people.a) as session:
        client_id = session.scalar(text("SELECT id FROM clients WHERE email = :e"), {"e": email})
        live = session.scalar(
            text("""
            SELECT count(*) FROM bookings WHERE client_id = :c
              AND status = ANY(CAST(:expiring AS text[])) AND expires_at > now()
            """),
            {"c": client_id, "expiring": list(availability.EXPIRING)},
        )
    assert live == 1


# 23: FENCE.
def test_max_pending_per_email_answers_the_same_code_as_the_rate_limit(
    people: People, app: FastAPI, owner: TestClient
) -> None:
    put_settings(owner, {"max_pending_per_email": 1})
    service_a = new_service(owner)
    service_b = new_service(owner)
    seed(people.a, people.both, weekdays("09:00", "17:00"))
    assign(people.a, service_a, member_id(people.a, people.both))
    assign(people.a, service_b, member_id(people.a, people.both))
    client = new_client(app)
    email = fresh_email()
    assert (
        post_booking(client, people.a, service_a, email=email, starts_at=at("09:00")).status_code
        == 201
    )

    response = post_booking(client, people.a, service_b, email=email, starts_at=at("11:00"))

    assert (response.status_code, response.json()) == (429, {"code": "rate_limited"})


# 23b: FENCE. Row 23 exercises max_pending_per_email at exactly ONE value, so `if (pending or 0)
# >= 1:` - ignoring the setting entirely - was green. This is the DEFAULT (3): the fourth booking
# is the first refusal. Two values between the two tests is the whole point.
def test_the_pending_cap_is_the_setting_and_not_a_constant(
    people: People, app: FastAPI, owner: TestClient, ready: str
) -> None:
    assert put_settings(owner, {"max_pending_per_email": 3}).status_code == 200  # the default
    client = new_client(app)
    email = fresh_email()

    for clock_time in ("09:00", "10:00", "11:00"):
        response = post_booking(client, people.a, ready, email=email, starts_at=at(clock_time))
        assert (clock_time, response.status_code) == (clock_time, 201)

    fourth = post_booking(client, people.a, ready, email=email, starts_at=at("12:00"))

    assert (fourth.status_code, fourth.json()) == (429, {"code": "rate_limited"})


def book_twice_under_auto_confirm(
    people: People,
    app: FastAPI,
    owner: TestClient,
    ready: str,
    change: str | None = None,
    migrate_engine: Engine | None = None,
) -> Response:
    """Cap 1 with auto_confirm on: one confirmed booking, `change` applied to it, then the same
    address books again. The change runs as the migrate role: `source` is evidence, which the app
    role cannot UPDATE (0047)."""
    settings = {"auto_confirm": True, "max_pending_per_email": 1}
    assert put_settings(owner, settings).status_code == 200
    client = new_client(app)
    email = fresh_email()
    first = post_booking(client, people.a, ready, email=email, starts_at=at("09:00"))
    assert (first.status_code, first.json()["status"]) == (201, "confirmed")
    if change is not None:
        assert migrate_engine is not None
        with migrate_engine.begin() as conn:
            conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(people.a)})
            conn.execute(
                text(f"UPDATE bookings SET {change} WHERE id = :id"), {"id": first.json()["id"]}
            )
    return post_booking(client, people.a, ready, email=email, starts_at=at("11:00"))


# 23c: FENCE - ZIF-115. Wrong impls: PENDING_COUNT counting only live pendings, as before the fix
# (an auto-confirmed booking has no TTL, so one address booked without limit), and the new arm
# escaping the client_id filter (counting every address's bookings).
def test_auto_confirmed_bookings_count_toward_the_cap(
    people: People, app: FastAPI, owner: TestClient, ready: str
) -> None:
    second = book_twice_under_auto_confirm(people, app, owner, ready)
    other = post_booking(new_client(app), people.a, ready, starts_at=at("13:00"))

    assert (second.status_code, second.json()) == (429, {"code": "rate_limited"})
    assert other.status_code == 201, other.json()


# 23d: FENCE - ZIF-115, one wrong impl per case: drop `status = 'confirmed'` (a cancelled booking
# keeps the address capped for ever), drop `starts_at > :now` (a regular's past appointments lock
# them out), drop `source = 'booking_page'` (bookings the merchant made count against the client).
@pytest.mark.parametrize(
    "change",
    [
        "status = 'cancelled_by_client'",
        # earliest_starts_at moves with it: ck_bookings_earliest_starts_at_current.
        "starts_at = starts_at - interval '3 days', ends_at = ends_at - interval '3 days', "
        "earliest_starts_at = earliest_starts_at - interval '3 days'",
        "source = 'merchant'",
    ],
    ids=["cancelled", "past", "merchant"],
)
def test_only_upcoming_self_booked_confirmations_count(
    people: People,
    app: FastAPI,
    owner: TestClient,
    ready: str,
    change: str,
    migrate_engine: Engine,
) -> None:
    second = book_twice_under_auto_confirm(people, app, owner, ready, change, migrate_engine)

    assert second.status_code == 201, second.json()


# 23e: GUARD - ZIF-115: auto_confirm off is unchanged, so a booking the owner accepted does not
# count. Also the fence for dropping `auto_confirm_at_booking` from PENDING_COUNT.
def test_an_accepted_booking_does_not_count_toward_the_cap(
    people: People, app: FastAPI, owner: TestClient, ready: str
) -> None:
    assert put_settings(owner, {"max_pending_per_email": 1}).status_code == 200
    client = new_client(app)
    email = fresh_email()
    first = post_booking(client, people.a, ready, email=email, starts_at=at("09:00"))
    assert (first.status_code, first.json()["status"]) == (201, "pending")
    accepted = owner.patch(f"/api/bookings/{first.json()['id']}", json={"status": "confirmed"})
    assert accepted.status_code == 200, accepted.json()

    second = post_booking(client, people.a, ready, email=email, starts_at=at("11:00"))

    assert second.status_code == 201, second.json()


def guest_body(**overrides: Any) -> dict[str, Any]:
    return {
        "starts_at": at("09:00"),
        "name": "Guest",
        "email": fresh_email(),
        "phone": "+31612345678",
        "policy_version": clients.policy_version_for("en"),
        "consents": {},
        **overrides,
    }


def post_guest(
    client: TestClient, tenant_id: object, service_id: object, **overrides: Any
) -> Response:
    """The public booking POST exactly as the client holds it: no session is added (post_booking
    signs in as the posted address, which is the PROVEN path)."""
    return client.post(booking_url(tenant_id, service_id), json=guest_body(**overrides))


def seed_client_row(tenant_id: uuid.UUID, email: str, **columns: Any) -> None:
    with tenant_context(tenant_id) as session:
        session.execute(
            text(
                "INSERT INTO clients (tenant_id, email, "
                + ", ".join(["name", *columns])
                + ") VALUES (current_setting('app.tenant_id')::uuid, :email, 'Victim'"
                + "".join(f", :{name}" for name in columns)
                + ")"
            ),
            {"email": email, **columns},
        )


def client_row(tenant_id: uuid.UUID, email: str) -> dict[str, Any]:
    with tenant_context(tenant_id) as session:
        return dict(
            session.execute(text("SELECT * FROM clients WHERE email = :e"), {"e": email})
            .mappings()
            .one()
        )


# ZIF-157 B2 FENCE 1 (replaces 24/25 "anonymous"). Wrong impl: REFRESH for an unproven booker, or a
# KEEP that fills (`phone = coalesce(clients.phone, excluded.phone)`, same for locale): red on the
# row whose phone and locale are NULL.
@pytest.mark.parametrize("filled", [True, False])
def test_a_guest_books_directly_and_leaves_an_existing_client_untouched(
    people: People, app: FastAPI, ready: str, filled: bool
) -> None:
    email = fresh_email()
    if filled:
        seed_client_row(
            people.a,
            email,
            phone="+31600000001",
            locale="nl",
            client_note="Client note",
            internal_note="Internal note",
            user_id=people.both,
        )
    else:
        seed_client_row(people.a, email)
    before = client_row(people.a, email)

    response = post_guest(
        new_client(app),
        people.a,
        ready,
        email=email,
        name="Typed Guest",
        phone="06 1234 5678",
        locale="pt",
    )

    assert response.status_code == 201, response.json()
    assert client_row(people.a, email) == before
    with tenant_context(people.a) as session:
        snapshot = session.execute(
            text("SELECT client_name, client_phone FROM bookings WHERE id = :id"),
            {"id": response.json()["id"]},
        ).one()
    assert (snapshot.client_name, snapshot.client_phone) == ("Typed Guest", "+31612345678")


# ZIF-157 B2 FENCE 2 (replaces 24/25 "signed-in stranger"). Wrong impl: `proven = signed_in_as is
# not None`, or user_id taken from any session.
def test_signed_in_with_another_address_books_as_a_guest(
    people: People, app: FastAPI, ready: str
) -> None:
    signed = signed_in(app, people.a, people.both)
    fresh = fresh_email()
    known = fresh_email()
    seed_client_row(people.a, known, phone="+31600000001")
    known_before = client_row(people.a, known)

    created = post_guest(signed, people.a, ready, email=fresh, name="Stranger")
    existing = post_guest(
        signed, people.a, ready, email=known, name="Stranger", starts_at=at("10:00")
    )

    assert (created.status_code, existing.status_code) == (201, 201)
    row = client_row(people.a, fresh)
    assert (row["name"], row["user_id"]) == ("Stranger", None)
    assert client_row(people.a, known) == known_before


def consent_rows(tenant_id: uuid.UUID, email: str) -> int:
    with tenant_context(tenant_id) as session:
        return int(
            session.scalar(
                text(
                    "SELECT count(*) FROM consents WHERE client_id = "
                    "(SELECT id FROM clients WHERE email = :e)"
                ),
                {"e": email},
            )
            or 0
        )


def created_event(tenant_id: uuid.UUID, booking_id: str) -> Any:
    with tenant_context(tenant_id) as session:
        return session.execute(
            text(
                "SELECT policy_version, consent_purposes FROM booking_events "
                "WHERE booking_id = :id AND event = 'created'"
            ),
            {"id": booking_id},
        ).one()


# ZIF-157 B2 FENCE 4. Wrong impl: recording an unproven withdrawal (the unconditional
# record_consents call), or storing the false entry in the event.
def test_a_guest_cannot_withdraw_a_clients_consent(
    people: People, app: FastAPI, ready: str
) -> None:
    email = fresh_email()
    seed_client_row(people.a, email)
    with tenant_context(people.a) as session:
        session.execute(
            text("""
            INSERT INTO consents (tenant_id, client_id, purpose, granted, text_shown,
                                  policy_version, source)
            SELECT current_setting('app.tenant_id')::uuid, id, 'marketing_email', true, 'shown',
                   '2026-09-01', 'booking_page' FROM clients WHERE email = :e
            """),
            {"e": email},
        )

    response = post_guest(
        new_client(app), people.a, ready, email=email, consents={"marketing_email": False}
    )

    assert response.status_code == 201, response.json()
    assert consent_rows(people.a, email) == 1
    assert created_event(people.a, response.json()["id"]).consent_purposes == {}


# ZIF-157 B2 FENCE 6. Wrong impl: the cross-business key not spent by the booking path.
def test_one_address_is_capped_across_businesses(people: People, app: FastAPI, ready: str) -> None:
    email = fresh_email()
    for _ in range(9):  # nine bookings at other businesses this hour
        assert not limits.hit({limits.email_key("booking_verify", email): 10}, timedelta(hours=1))

    tenth = post_guest(new_client(app), people.a, ready, email=email)
    eleventh = post_guest(new_client(app), people.a, ready, email=email, starts_at=at("10:00"))

    assert tenth.status_code == 201, tenth.json()
    assert (eleventh.status_code, eleventh.json()) == (429, {"code": "rate_limited"})


# ZB-19. Wrong impl: an address key charged before the placement (ten refusals would lock it),
# whether the cross-business key or the per-business one.
def test_refused_bookings_spend_no_address_budget(people: People, app: FastAPI, ready: str) -> None:
    email = fresh_email()
    for _ in range(10):
        refused = post_guest(new_client(app), people.a, ready, email=email, starts_at=at("09:07"))
        assert (refused.status_code, refused.json()) == (409, {"code": "slot_unavailable"})

    assert post_guest(new_client(app), people.a, ready, email=email).status_code == 201


# ZB-19. Wrong impl: the address key built from the address as entered.
def test_an_alias_of_a_capped_address_is_capped(people: People, app: FastAPI, ready: str) -> None:
    email = f"someone{uuid.uuid4().hex[:8]}@example.com"
    for _ in range(10):
        assert not limits.hit(
            {limits.email_key("booking_verify", limits.address_for_limits(email)): 10},
            timedelta(hours=1),
        )

    response = post_guest(new_client(app), people.a, ready, email=email.replace("@", "+tag@"))

    assert (response.status_code, response.json()) == (429, {"code": "rate_limited"})


def placements(tenant_id: uuid.UUID, email: str) -> tuple[int, int]:
    """The hits on an address's two placement keys this hour: every business, and this one."""
    folded, hour = limits.address_for_limits(email), timedelta(hours=1)
    return (
        limits.count(limits.email_key("booking_verify", folded), hour),
        limits.count(limits.email_key("booking_placed", f"{tenant_id}:{folded}"), hour),
    )


# ZB-19. Wrong impl: the per-business address key built from the address as entered.
def test_aliases_share_the_per_business_placement_limit(
    people: People, app: FastAPI, ready: str
) -> None:
    mailbox = f"some.one{uuid.uuid4().hex[:8]}"
    for n, clock_time in enumerate(("09:00", "10:00", "11:00", "12:00", "13:00")):
        alias = f"{mailbox}+{n}@gmail.com"
        placed = post_guest(new_client(app), people.a, ready, email=alias, starts_at=at(clock_time))
        assert (clock_time, placed.status_code) == (clock_time, 201)

    sixth = post_guest(
        new_client(app),
        people.a,
        ready,
        email=f"{mailbox.replace('.', '')}@googlemail.com",
        starts_at=at("14:00"),
    )

    assert (sixth.status_code, sixth.json()) == (429, {"code": "rate_limited"})


# ZB-19. Wrong impl: the per-business attempt key on the address alone, so one requester's
# refusals lock the address out of the business for everyone.
def test_refusals_from_one_ip_leave_the_address_bookable_from_another(
    people: People, app: FastAPI, ready: str
) -> None:
    email = fresh_email()
    elsewhere = new_client(app)
    for _ in range(5):
        refused = post_guest(elsewhere, people.a, ready, email=email, starts_at=at("09:07"))
        assert (refused.status_code, refused.json()) == (409, {"code": "slot_unavailable"})
    sixth = post_guest(elsewhere, people.a, ready, email=email, starts_at=at("09:07"))
    assert (sixth.status_code, sixth.json()) == (429, {"code": "rate_limited"})

    response = post_guest(new_client(app), people.a, ready, email=email)

    assert response.status_code == 201, response.json()


# ZB-19. Wrong impl: the cross-business key read before the placement and charged after it, so a
# booking that starts while another holds the address's last placement reads it free too.
def test_a_booking_racing_for_the_last_placement_is_refused(
    people: People, app: FastAPI, ready: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    email = fresh_email()
    for _ in range(bookings.ADDRESS_LIMIT - 1):
        assert not limits.hit({limits.email_key("booking_verify", email): 10}, timedelta(hours=1))
    real_booked = availability.booked
    holding, release = threading.Event(), threading.Event()

    def paused_booked(db: Any, members_: Any, start: Any, end: Any, *, exclude: Any = None) -> Any:
        result = real_booked(db, members_, start, end, exclude=exclude)
        if not holding.is_set():
            holding.set()
            release.wait(timeout=10)
        return result

    monkeypatch.setattr(availability, "booked", paused_booked)
    results: dict[str, Response] = {}

    def first() -> None:
        results["first"] = post_guest(new_client(app), people.a, ready, email=email)

    thread = threading.Thread(target=first)
    thread.start()
    assert holding.wait(timeout=10)
    try:
        second = post_guest(new_client(app), people.a, ready, email=email, starts_at=at("11:00"))
    finally:
        release.set()
        thread.join(timeout=10)

    assert (second.status_code, second.json()) == (429, {"code": "rate_limited"})
    assert results["first"].status_code == 201, results["first"].json()
    assert placements(people.a, email) == (bookings.ADDRESS_LIMIT, 1)


# ZB-19. Wrong impls: the placement keys reserved and not given back when nothing is placed, or
# given back twice (each key starts at one hit, so a second refund shows), or given back inside the
# booking transaction (a second pooled connection under the tenant lock, see bookings.accounts).
@pytest.mark.parametrize("failure", ["refused", "busy", "error"])
def test_a_booking_not_placed_gives_its_placement_back(
    people: People,
    app: FastAPI,
    ready: str,
    migrate_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    def boom(db: object) -> Any:
        if failure == "busy":
            raise OperationalError("boom", {}, Exception("boom"))
        raise RuntimeError("boom")

    if failure != "refused":
        monkeypatch.setattr(schedule, "envelope", boom)
    real_refund = limits.refund
    locked_at_refund: list[int] = []

    def watched_refund(keys: list[str], window: timedelta) -> None:
        with migrate_engine.connect() as conn:
            locked_at_refund.append(
                conn.scalar(
                    text(
                        "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' "
                        "AND classid = 51 AND granted AND database = (SELECT oid FROM "
                        "pg_database WHERE datname = current_database())"
                    )
                )
            )
        real_refund(keys, window)

    monkeypatch.setattr(limits, "refund", watched_refund)
    email = fresh_email()
    folded = limits.address_for_limits(email)
    limits.hit(
        {
            limits.email_key("booking_verify", folded): 10,
            limits.email_key("booking_placed", f"{people.a}:{folded}"): 5,
        },
        timedelta(hours=1),
    )

    response = post_guest(
        new_client(app),
        people.a,
        ready,
        email=email,
        starts_at=at("09:07" if failure == "refused" else "09:00"),
    )

    assert response.status_code == {"refused": 409, "busy": 503, "error": 500}[failure]
    assert placements(people.a, email) == (1, 1)
    assert locked_at_refund == [0]


# ZB-19. Wrong impl: the refund in a path where its own failure replaces the answer.
def test_a_failed_refund_still_answers_the_refusal(
    people: People, app: FastAPI, ready: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(keys: list[str], window: timedelta) -> None:
        raise OperationalError("boom", {}, Exception("boom"))

    monkeypatch.setattr(limits, "refund", broken)

    response = post_guest(new_client(app), people.a, ready, starts_at=at("09:07"))

    assert (response.status_code, response.json()) == (409, {"code": "slot_unavailable"})


# ZB-19. Wrong impl: the pending cap on the address alone, so live pendings from one requester
# lock the address out of the business for everyone. The bucket is the booking IP key's: one
# IPv6 /64 is one requester.
def test_pendings_from_one_ip_leave_the_address_bookable_from_another(
    people: People, app: FastAPI, ready: str
) -> None:
    email = fresh_email()
    network = fresh_address().removesuffix("::1")
    elsewhere = new_client(app, f"{network}::1")
    for clock_time in ("09:00", "10:00", "11:00"):  # the default cap, 3
        placed = post_guest(elsewhere, people.a, ready, email=email, starts_at=at(clock_time))
        assert (clock_time, placed.status_code) == (clock_time, 201)
    same_network = new_client(app, f"{network}::2")
    capped = post_guest(same_network, people.a, ready, email=email, starts_at=at("12:00"))
    assert (capped.status_code, capped.json()) == (429, {"code": "rate_limited"})

    response = post_guest(new_client(app), people.a, ready, email=email, starts_at=at("13:00"))

    assert response.status_code == 201, response.json()


# ZB-19. Wrong impl: the pending cap per IP with no ceiling across them.
def test_the_pending_cap_has_a_ceiling_across_ips(
    people: People, app: FastAPI, owner: TestClient, ready: str
) -> None:
    assert put_settings(owner, {"max_pending_per_email": 1}).status_code == 200
    email = fresh_email()
    for clock_time in ("09:00", "10:00", "11:00"):  # 3 x the cap, each from its own IP
        placed = post_guest(new_client(app), people.a, ready, email=email, starts_at=at(clock_time))
        assert (clock_time, placed.status_code) == (clock_time, 201)

    response = post_guest(new_client(app), people.a, ready, email=email, starts_at=at("12:00"))

    assert (response.status_code, response.json()) == (429, {"code": "rate_limited"})
    assert placements(people.a, email) == (3, 3)


def unproven(tenant_id: uuid.UUID) -> int:
    """The unproven bookings counted at a business this hour (ZB-05)."""
    return limits.count(f"booking_unproven:{tenant_id}", timedelta(hours=1))


def flood_alerts(tenant_id: uuid.UUID) -> list[str]:
    """The owners an `email.booking_flood` job was queued for at a business (ZB-05)."""
    with SessionLocal.begin() as session:
        return list(
            session.scalars(
                text(
                    "SELECT payload->>'user_id' FROM jobs "
                    "WHERE kind = 'email.booking_flood' AND tenant_id = :t"
                ),
                {"t": tenant_id},
            )
        )


# ZB-05. Wrong impls: no cap across addresses and IPs; the owners alerted on every refusal rather
# than once an hour (the fourth); the refused booking keeping its address's placements.
def test_unproven_bookings_are_capped_per_business_and_the_owner_is_alerted_once(
    people: People, app: FastAPI, ready: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bookings, "UNPROVEN_PER_BUSINESS_HOUR", 2)
    first = post_guest(new_client(app), people.a, ready, starts_at=at("09:00"))
    second = post_guest(new_client(app), people.a, ready, starts_at=at("10:00"))
    email = fresh_email()

    third = post_guest(new_client(app), people.a, ready, email=email, starts_at=at("11:00"))

    assert (first.status_code, second.status_code) == (201, 201)
    assert (third.status_code, third.json()) == (429, {"code": "rate_limited"})
    assert placements(people.a, email) == (0, 0)
    assert flood_alerts(people.a) == [str(people.both)]

    fourth = post_guest(new_client(app), people.a, ready, starts_at=at("12:00"))

    assert (fourth.status_code, fourth.json()) == (429, {"code": "rate_limited"})
    assert flood_alerts(people.a) == [str(people.both)]
    assert unproven(people.a) == 2


# ZB-05. Wrong impl: the booker's own signed-in address counted as unproven, so it spends the
# guests' budget or is refused while guest bookings are paused.
def test_a_proven_booking_is_not_counted_against_the_unproven_cap(
    people: People, app: FastAPI, ready: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bookings, "UNPROVEN_PER_BUSINESS_HOUR", 1)
    proven = post_booking(new_client(app), people.a, ready, starts_at=at("09:00"))
    guest = post_guest(new_client(app), people.a, ready, starts_at=at("10:00"))
    paused = post_guest(new_client(app), people.a, ready, starts_at=at("11:00"))

    still_proven = post_booking(new_client(app), people.a, ready, starts_at=at("12:00"))

    assert (proven.status_code, guest.status_code) == (201, 201)
    assert (paused.status_code, paused.json()) == (429, {"code": "rate_limited"})
    assert still_proven.status_code == 201, still_proven.json()
    assert unproven(people.a) == 1


# ZB-05. Wrong impl: the business's key charged on every attempt, or never given back, so refused
# attempts pause a business's guest bookings.
def test_a_refused_attempt_does_not_consume_the_unproven_cap(
    people: People, app: FastAPI, ready: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bookings, "UNPROVEN_PER_BUSINESS_HOUR", 1)
    for _ in range(3):
        refused = post_guest(new_client(app), people.a, ready, starts_at=at("09:07"))
        assert (refused.status_code, refused.json()) == (409, {"code": "slot_unavailable"})
    assert unproven(people.a) == 0

    placed = post_guest(new_client(app), people.a, ready)

    assert placed.status_code == 201, placed.json()
    assert unproven(people.a) == 1
    assert flood_alerts(people.a) == []


# ZIF-157 B2 FENCE 9 (replaces "a refused anonymous post spends no limit": its 403-before-limits
# premise is gone). Wrong impl: booking_verify hit before Turnstile (the 11th would answer 429).
def test_a_turnstile_refused_post_spends_no_address_budget(
    people: People, app: FastAPI, ready: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    email = fresh_email()
    monkeypatch.setattr(turnstile, "verify", lambda *args, **kwargs: False)
    for _ in range(10):
        refused = post_guest(new_client(app), people.a, ready, email=email)
        assert (refused.status_code, refused.json()) == (403, {"code": "turnstile_failed"})
    monkeypatch.setattr(turnstile, "verify", lambda *args, **kwargs: True)

    assert post_guest(new_client(app), people.a, ready, email=email).status_code == 201


# ZIF-157 B2 FENCE 10. Wrong impl: a constant or a missing attribute.
def test_the_created_counter_says_whether_the_booker_was_proven(
    people: People, app: FastAPI, ready: str, metric_reader: InMemoryMetricReader
) -> None:
    assert post_guest(new_client(app), people.a, ready).status_code == 201
    assert post_booking(new_client(app), people.a, ready, starts_at=at("10:00")).status_code == 201

    counted = {
        p.attributes["booking.proven"]: p.value
        for p in points(metric_reader, "ziftbook.booking.created")
    }
    assert counted == {"false": 1, "true": 1}
    closed(metric_reader)


# 26a: GUARD + FENCE.
def test_the_address_s_own_account_refreshes_and_links_a_new_client_row(
    people: People, app: FastAPI, ready: str
) -> None:
    signed = signed_in(app, people.a, people.both)
    own_email = email_of(people.both)

    response = post_booking(
        signed, people.a, ready, starts_at=at("09:00"), name="Self Typed", email=own_email
    )

    assert response.status_code == 201
    with tenant_context(people.a) as session:
        row = session.execute(
            text("SELECT name, user_id FROM clients WHERE email = :e"), {"e": own_email}
        ).one()
    assert row.name == "Self Typed"
    assert row.user_id == people.both


# 26b: FENCE (ZIF-146; supersedes ZIF-51's D3, "refreshed but never claimed", on the ticket's
# acceptance criterion and the owner's 2026-10-25 ruling 8). Wrong impl: today's REFRESH without
# user_id, which never links a row that existed before the person's first signed-in booking.
def test_an_existing_client_row_is_refreshed_and_claimed_by_its_proven_owner(
    people: People, app: FastAPI, ready: str
) -> None:
    own_email = email_of(people.both)
    with tenant_context(people.a) as session:
        session.execute(
            text("""
            INSERT INTO clients (tenant_id, name, email)
            VALUES (current_setting('app.tenant_id')::uuid, 'Old Name', :email)
            """),
            {"email": own_email},
        )
    signed = signed_in(app, people.a, people.both)

    response = post_booking(
        signed,
        people.a,
        ready,
        starts_at=at("09:00"),
        name="New Name",
        email=own_email,
        phone="+31611111111",
    )

    assert response.status_code == 201
    with tenant_context(people.a) as session:
        row = session.execute(
            text("SELECT name, phone, user_id FROM clients WHERE email = :e"), {"e": own_email}
        ).one()
    assert (row.name, row.phone) == ("New Name", "+31611111111")
    assert row.user_id == people.both


# 26c: GUARD (kept from D3 for the guest path). Wrong impl: book_online passing the signed-in but
# non-proving person's id: someone signed in who types another person's address would claim that
# person's row. (KEEP itself writing user_id is pinned in tests/test_clients_db.py.)
def test_an_existing_client_row_is_never_claimed_by_a_guest(
    people: People, app: FastAPI, ready: str
) -> None:
    own_email = email_of(people.both)
    with tenant_context(people.a) as session:
        session.execute(
            text("""
            INSERT INTO clients (tenant_id, name, email)
            VALUES (current_setting('app.tenant_id')::uuid, 'Old Name', :email)
            """),
            {"email": own_email},
        )
    other = signed_in(app, people.a, people.only_a)  # signed in, but not as this address

    response = post_booking(
        other, people.a, ready, starts_at=at("09:00"), name="New Name", email=own_email
    )

    assert response.status_code == 201
    with tenant_context(people.a) as session:
        row = session.execute(
            text("SELECT name, user_id FROM clients WHERE email = :e"), {"e": own_email}
        ).one()
    assert (row.name, row.user_id) == ("Old Name", None)


# 27: FENCE - archived-service race. Wrong impl: drop FOR SHARE from step 2. The helper is what
# proves the booking queued (ZIF-310). Without FOR SHARE, or with FOR KEY SHARE, it goes red on the
# helper ("never waited"); with the lock taken after the read, the booking lands on the archived
# service (201). With the helper as a bare return all three stay green: the booking can run after
# the archive commits.
def test_an_archived_service_loses_a_booking_that_read_it_first(
    people: People, app: FastAPI, ready: str, app_engine: Engine
) -> None:
    holding = threading.Event()
    release = threading.Event()

    def archiver() -> None:
        with app_engine.connect() as conn:
            conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(people.a)})
            conn.execute(
                text("UPDATE services SET archived_at = now() WHERE id = :id"), {"id": ready}
            )
            holding.set()
            release.wait(timeout=10)
            conn.commit()

    archiver_thread = threading.Thread(target=archiver)
    archiver_thread.start()
    assert holding.wait(timeout=10)
    results: dict[str, Response] = {}

    def request_thread() -> None:
        results["response"] = post_booking(new_client(app), people.a, ready, starts_at=at("09:00"))

    thread = threading.Thread(target=request_thread)
    thread.start()
    wait_until_blocked(app_engine, 1)
    release.set()
    archiver_thread.join(timeout=10)
    thread.join(timeout=10)
    assert not archiver_thread.is_alive() and not thread.is_alive()

    response = results["response"]
    assert (response.status_code, response.json()) == (404, {"code": "not_found"})
    with tenant_context(people.a) as session:
        count = session.scalar(
            text("SELECT count(*) FROM bookings WHERE service_id = :id"), {"id": ready}
        )
    assert count == 0


# 28: FENCE - ruling 13.
def test_the_rate_limits_run_in_order_and_as_two_calls(
    people: People, app: FastAPI, ready: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(turnstile, "verify", lambda token, ip, action: False)
    client = new_client(app, fresh_address())
    email = fresh_email()

    for _ in range(6):
        response = post_booking(client, people.a, ready, email=email, starts_at=at("09:00"))
        assert response.status_code == 403

    monkeypatch.setattr(turnstile, "verify", lambda token, ip, action: True)
    seventh = post_booking(client, people.a, ready, email=email, starts_at=at("09:00"))

    assert seventh.status_code == 201


# 28b: FENCE - the token's journey from the request body to Cloudflare. Two wrong impls, both
# measured GREEN against the whole suite before this test existed, and each of them refuses EVERY
# booking with 403 in any deployment that configures a secret (the test suite configures none, so
# nothing else notices): (a) `turnstile.verify(None, ip)` in the route - the posted token never
# reaches verify(); (b) `form = {"secret": secret}` in turnstile.verify - it never reaches the wire.
def test_the_posted_turnstile_token_reaches_cloudflare(
    people: People, app: FastAPI, ready: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ZIF_TURNSTILE_SECRET", "a-test-secret")
    calls: list[tuple[Any, float | None]] = []

    def fake_urlopen(outbound: Any, timeout: float | None = None) -> Any:
        calls.append((outbound, timeout))
        return FakeAnswer(
            json.dumps({"success": True, "hostname": "localhost", "action": "booking"}).encode()
        )

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    address = fresh_address()

    response = post_booking(
        new_client(app, address),
        people.a,
        ready,
        starts_at=at("09:00"),
        turnstile_token="the-exact-token-the-browser-sent",
    )

    assert response.status_code == 201, response.json()
    assert len(calls) == 1
    outbound, timeout = calls[0]
    assert outbound.full_url == turnstile.SITEVERIFY
    assert timeout == turnstile.TIMEOUT
    assert urllib.parse.parse_qs(outbound.data.decode()) == {
        "secret": ["a-test-secret"],
        "response": ["the-exact-token-the-browser-sent"],
        "remoteip": [address],
    }


# ZIF-157 B2 FENCE 7 (replaces 29: 30 posts per IP to one business). Wrong impl: a global-only IP
# limit. Keeps the per-(business, address) 5/h half, which since ZB-19 counts placed bookings.
def test_one_ip_books_one_business_ten_times_an_hour(
    people: People, app: FastAPI, owner: TestClient, ready: str
) -> None:
    set_role(people.b, people.only_b, "owner")  # F-j: `b` has no owner otherwise
    b_owner = signed_in(app, people.b, people.only_b)
    b_service = new_service(b_owner)
    seed(people.b, people.only_b, weekdays("09:00", "17:00"))
    assign(people.b, b_service, member_id(people.b, people.only_b))
    save_setting(people.b, "published", True)

    client = new_client(app, fresh_address())
    for _ in range(10):
        assert post_guest(client, people.a, ready).status_code != 429
    over = post_guest(client, people.a, ready)
    assert (over.status_code, over.json()) == (429, {"code": "rate_limited"})
    assert post_guest(client, people.b, b_service).status_code != 429

    email = fresh_email()
    for clock_time in ("10:00", "11:00", "12:00", "13:00", "14:00"):  # 09:00 went above
        placed = post_guest(new_client(app), people.a, ready, email=email, starts_at=at(clock_time))
        assert (clock_time, placed.status_code) == (clock_time, 201)
    sixth = post_guest(new_client(app), people.a, ready, email=email, starts_at=at("15:00"))
    assert (sixth.status_code, sixth.json()) == (429, {"code": "rate_limited"})
    other = post_guest(new_client(app), people.b, b_service, email=email, starts_at=at("10:00"))
    assert other.status_code == 201


# ZIF-157 B2 FENCE 8 (replaces 29b). Wrong impl: dropping the 30/h global key.
def test_the_per_ip_limit_spans_businesses(
    people: People, app: FastAPI, ready: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bookings, "BUSINESS_IP_LIMIT", 100)
    client = new_client(app, fresh_address())
    for _ in range(30):
        assert post_guest(client, people.a, ready).status_code != 429
    over = post_guest(client, people.a, ready)
    assert (over.status_code, over.json()) == (429, {"code": "rate_limited"})
    assert post_guest(new_client(app), people.a, ready).status_code != 429


# 30: FENCE.
def test_the_booking_post_writes_no_audit_event(
    people: People, app: FastAPI, ready: str, migrate_engine: Engine
) -> None:
    # `ready` itself records a `service_created` event: compare before/after, not against [].
    before = events(migrate_engine, tenant_id=people.a)

    response = post_booking(new_client(app), people.a, ready, starts_at=at("09:00"))

    assert response.status_code == 201
    assert events(migrate_engine, tenant_id=people.a) == before


# 31: GUARD.
def test_the_creation_event_carries_the_address_the_browser_and_the_consent_seam(
    people: People, app: FastAPI, ready: str
) -> None:
    address = fresh_address()
    client = new_client(app, address)
    client.headers.update({"User-Agent": "zif-booking-test/1"})

    response = post_booking(
        client,
        people.a,
        ready,
        starts_at=at("09:00"),
        consents={"marketing_email": True},
    )

    assert response.status_code == 201
    with tenant_context(people.a) as session:
        row = session.execute(
            text("""
            SELECT event, host(ip) AS ip, user_agent, policy_version, consent_purposes
            FROM booking_events WHERE booking_id = :id
            """),
            {"id": response.json()["id"]},
        ).one()
    assert row.event == "created"
    # The Art. 7(1) evidence half: the address was SELECTed and never asserted, so writing
    # `"ip": None` was green. auth.origin takes it from the connection, never from a header.
    assert row.ip == address
    assert row.user_agent == "zif-booking-test/1"
    assert row.policy_version == clients.policy_version_for("en")
    assert row.consent_purposes == {"marketing_email": True}


# 32: FENCE - ruling 18.
def test_a_withdrawal_is_recorded_immediately_and_a_grant_is_not(
    people: People, app: FastAPI, ready: str
) -> None:
    response = post_booking(
        new_client(app),
        people.a,
        ready,
        starts_at=at("09:00"),
        consents={"marketing_email": False},
    )

    assert response.status_code == 201
    with tenant_context(people.a) as session:
        client_id = session.execute(
            text("SELECT client_id FROM bookings WHERE id = :id"), {"id": response.json()["id"]}
        ).scalar_one()
        rows = session.execute(
            text("SELECT purpose, granted, source FROM consents WHERE client_id = :c"),
            {"c": client_id},
        ).all()
    assert [(r.purpose, r.granted, r.source) for r in rows] == [
        ("marketing_email", False, "booking_page")
    ]


# ZB-27: GUARD. The legacy version still reads back (stored rows) but no new booking takes it.
def test_a_new_booking_refuses_the_legacy_consent_version(
    people: People, app: FastAPI, ready: str
) -> None:
    email = fresh_email()

    response = post_booking(
        new_client(app),
        people.a,
        ready,
        starts_at=at("09:00"),
        email=email,
        policy_version="2026-09-01",
        consents={"sms": True},
    )

    assert (response.status_code, response.json()) == (422, {"code": "unknown_policy_version"})
    with tenant_context(people.a) as session:
        assert session.scalar(text("SELECT count(*) FROM bookings")) == 0


def test_a_new_booking_takes_the_version_the_page_offers(
    people: People, app: FastAPI, ready: str
) -> None:
    response = post_booking(
        new_client(app),
        people.a,
        ready,
        starts_at=at("09:00"),
        policy_version=clients.policy_version_for("en"),
        consents={"marketing_email": True},
    )

    assert response.status_code == 201


# 33: GUARD.
def test_an_unknown_policy_version_is_a_422_and_writes_nothing(
    people: People, app: FastAPI, ready: str
) -> None:
    email = fresh_email()

    response = post_booking(
        new_client(app),
        people.a,
        ready,
        starts_at=at("09:00"),
        email=email,
        policy_version="1999-01-01",
    )

    assert (response.status_code, response.json()) == (422, {"code": "unknown_policy_version"})
    with tenant_context(people.a) as session:
        booking_count = session.scalar(text("SELECT count(*) FROM bookings"))
        client_count = session.scalar(
            text("SELECT count(*) FROM clients WHERE email = :e"), {"e": email}
        )
    assert (booking_count, client_count) == (0, 0)


# F2/F3/F10. fence (ZIF-145). Kills: gating only the slug route; a check placed after
# find_or_create/record_consents, after texts_for, or after the slot checks (a past starts_at
# still 404s, not 409/422); the gate hoisted above Turnstile or the rate limits (existence oracle:
# a bad Turnstile token gives the identical 403 whether the business is published or not).
def test_an_unpublished_business_refuses_every_booking_and_writes_nothing(
    people: People, app: FastAPI, owner: TestClient, ready: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    email = fresh_email()
    assert put_settings(owner, {"published": False}).status_code == 200

    response = post_booking(new_client(app), people.a, ready, starts_at=at("09:00"), email=email)
    past = post_booking(
        new_client(app), people.a, ready, starts_at=at("09:00", day=TODAY - timedelta(days=1))
    )
    bad_version = post_booking(
        new_client(app), people.a, ready, starts_at=at("09:00"), policy_version="unknown"
    )
    monkeypatch.setattr(turnstile, "verify", lambda token, ip, action: False)
    bad_token = post_booking(new_client(app), people.a, ready, starts_at=at("09:00"))
    unknown_tenant_bad_token = post_booking(
        new_client(app), uuid.uuid4(), ready, starts_at=at("09:00")
    )

    assert (response.status_code, response.json()) == (404, {"code": "not_found"})
    assert (past.status_code, past.json()) == (404, {"code": "not_found"})
    assert (bad_version.status_code, bad_version.json()) == (404, {"code": "not_found"})
    # F10: an unpublished business and an unknown tenant_id must be indistinguishable to a prober
    # who cannot yet know whether the business exists - both fail on Turnstile, checked before the
    # publish gate ever runs.
    assert bad_token.json() == unknown_tenant_bad_token.json() == {"code": "turnstile_failed"}
    assert bad_token.status_code == unknown_tenant_bad_token.status_code == 403
    with tenant_context(people.a) as session:
        booking_count = session.scalar(text("SELECT count(*) FROM bookings"))
        client_count = session.scalar(
            text("SELECT count(*) FROM clients WHERE email = :e"), {"e": email}
        )
    assert (booking_count, client_count) == (0, 0)


# 34: FENCE - ruling 9. Two wrong impls, one per half. (a) Write the snapshot columns from anything
# but the FOR SHARE service row - `price_amount_minor=0`, `source='merchant'`,
# `auto_confirm_at_booking=True` all used to pass. (b) SNAPSHOT THE BUFFER: give 0026 a
# `buffer_minutes` column, carry it in INSERT_BOOKING, and read `b.buffer_minutes` instead of
# `s.buffer_minutes` in availability.BOOKED. A buffer is a scheduling rule, not evidence.
def test_the_snapshot_is_the_service_as_it_was_and_the_buffer_is_not_snapshotted(
    people: People, app: FastAPI, owner: TestClient, ready: str
) -> None:
    client = new_client(app)
    response = post_booking(client, people.a, ready, starts_at=at("09:00"))
    assert response.status_code == 201
    booking_id = response.json()["id"]

    patched = owner.patch(
        f"/api/services/{ready}",
        json={
            "name": {"en": "Renamed"},
            "price": {"amount_minor": 9999},
            "duration_minutes": 45,
            "buffer_minutes": 30,
        },
    )
    assert patched.status_code == 200

    with tenant_context(people.a) as session:
        row = session.execute(
            text("""
            SELECT service_name, price_amount_minor, price_currency, duration_minutes, source,
                   auto_confirm_at_booking
            FROM bookings WHERE id = :id
            """),
            {"id": booking_id},
        ).one()
    # EQUALITY against the PRE-PATCH values, never `!=` against the post-PATCH ones: the booking is
    # written before the PATCH, so `!= {"en": "Renamed"}` can never fail - a row that stored `{}`,
    # `0` and `5` passed all three. source is here because ZIF-77's platform fee reads it and it
    # cannot be reconstructed afterwards.
    assert row.service_name == {"en": "Cut"}
    assert row.price_amount_minor == 2500
    # Honest label: this one line is a column-presence check, NOT a fence. Every test tenant is
    # EUR and tenants.currency cannot change under a price (0016:52), so a hardcoded 'EUR' is
    # indistinguishable here. Give it teeth by adding a non-EUR business to the fixtures.
    assert row.price_currency == "EUR"
    assert row.duration_minutes == 30
    assert row.source == "booking_page"
    assert row.auto_confirm_at_booking is False

    slots = client.get(
        f"/api/public/businesses/{people.a}/services/{ready}/availability",
        params={"from": DAY.isoformat(), "to": DAY.isoformat()},
    ).json()["slots"]
    assert at("09:30") not in slots  # blocked by the NEW 30-minute buffer, applied live
    # 09:45 is the ONLY discriminator for "live, not snapshotted": with the 30-minute buffer read
    # live, 09:45-10:30 runs into the booking's tail; with the buffer snapshotted onto the booking
    # (NULL at booking time, so buffer_pct's 10% of 45 = 5 minutes) it is offered. 09:30 and 10:00
    # hold under BOTH, which is why this row was not a fence before.
    assert at("09:45") not in slots
    assert at("10:00") in slots


# 34b: FENCE - C6. No test in the repo ever set cancellation_policy_text to a non-empty value, so
# writing NULL, or joining the LIVE setting at read time, was green. The second half is the whole
# reason the column stores TEXT rather than a key: the wording the client agreed to is evidence and
# a later edit must not reach back. Wrong impl: pass `None` for cancellation_policy_text in
# INSERT_BOOKING, or omit it from BookingOut.
def test_the_cancellation_policy_text_is_snapshotted_and_never_rewritten(
    people: People, app: FastAPI, owner: TestClient, ready: str
) -> None:
    agreed = "Free cancellation up to 24 hours before."
    assert put_settings(owner, {"cancellation_policy_text": agreed}).status_code == 200

    response = post_booking(new_client(app), people.a, ready, starts_at=at("09:00"))

    assert response.status_code == 201
    assert response.json()["cancellation_policy_text"] == agreed
    with tenant_context(people.a) as session:
        stored = session.scalar(
            text("SELECT cancellation_policy_text FROM bookings WHERE id = :id"),
            {"id": response.json()["id"]},
        )
    assert stored == agreed

    assert put_settings(owner, {"cancellation_policy_text": "No refunds."}).status_code == 200
    with tenant_context(people.a) as session:
        after = session.scalar(
            text("SELECT cancellation_policy_text FROM bookings WHERE id = :id"),
            {"id": response.json()["id"]},
        )
    assert after == agreed


# 35: FENCE. Wrong impl: add a client_email column (or the client row's own name/phone/locale
# columns) to bookings. ZIF-157 (0041) deliberately snapshots client_name, client_phone and
# client_message on the booking, so those three are the only client-typed columns allowed.
def test_no_client_personal_data_reaches_the_booking_row(migrate_engine: Engine) -> None:
    with migrate_engine.connect() as conn:
        columns = set(
            conn.scalars(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'bookings'"
                )
            )
        )
    assert columns.isdisjoint({"name", "email", "phone", "locale", "client_email"})
    assert {c for c in columns if c.startswith("client_")} == {
        "client_id",
        "client_name",
        "client_phone",
        "client_message",
    }


# 36: FENCE. Wrong impl: echo Found.phone into BookingOut.
def test_the_booking_answer_carries_no_contact_details(
    people: People, app: FastAPI, ready: str
) -> None:
    phone = "+31699998888"
    email = fresh_email()
    with tenant_context(people.a) as session:
        session.execute(
            text("""
            INSERT INTO clients (tenant_id, name, email, phone)
            VALUES (current_setting('app.tenant_id')::uuid, 'Has Phone', :email, :phone)
            """),
            {"email": email, "phone": phone},
        )

    response = post_booking(new_client(app), people.a, ready, starts_at=at("09:00"), email=email)

    assert response.status_code == 201
    assert phone not in response.text
    assert "+31612345678" not in response.text  # nor the one just typed (ZIF-152)


# 42b: FENCE - B5. The helper is what proves the booking queued behind the removal (ZIF-310). With
# lock 51 dropped from the booking, the removal or both, or taken by the booking after CANDIDATES,
# it still queues, later, and then books the removed member (201, never the 500 in the name). With
# the helper as a bare return all four stay green: the booking can run after the removal commits.
# The removal's own order is not covered here; tests/test_members_api.py,
# test_a_removal_takes_the_booking_lock_before_any_member_row, goes red on it.
def test_a_booking_racing_a_member_removal_is_a_409_never_a_500(
    people: People,
    app: FastAPI,
    owner: TestClient,
    app_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    worker = member_id(people.a, people.only_a)
    service_id = new_service(owner)
    seed(people.a, people.only_a, weekdays("09:00", "17:00"))
    assign(people.a, service_id, worker)
    holding = threading.Event()
    release = threading.Event()
    real_guarded = members.guarded

    def paused_guarded(
        current: Any, statement: str, target_member: uuid.UUID, **values: object
    ) -> None:
        holding.set()
        release.wait(timeout=10)
        real_guarded(current, statement, target_member, **values)

    monkeypatch.setattr(members, "guarded", paused_guarded)
    remove_results: dict[str, Response] = {}

    def remover() -> None:
        remove_results["response"] = owner.request(
            "DELETE",
            f"/api/members/{worker}",
            headers={"content-type": "application/json"},
            json={},
        )

    remover_thread = threading.Thread(target=remover)
    remover_thread.start()
    assert holding.wait(timeout=10)
    booking_results: dict[str, Response] = {}

    def booker() -> None:
        booking_results["response"] = post_booking(
            new_client(app), people.a, service_id, starts_at=at("09:00")
        )

    booker_thread = threading.Thread(target=booker)
    booker_thread.start()
    wait_until_blocked(app_engine, 1)
    release.set()
    remover_thread.join(timeout=10)
    booker_thread.join(timeout=10)
    assert not remover_thread.is_alive() and not booker_thread.is_alive()

    # The booker blocks on the booking lock (51) the removal holds, not on a foreign key: once the
    # removal commits it finds no assignment left (CANDIDATES), so the slot is unavailable.
    assert remove_results["response"].status_code == 204
    booking_response = booking_results["response"]
    assert (booking_response.status_code, booking_response.json()) == (
        409,
        {"code": "slot_unavailable"},
    )
    with tenant_context(people.a) as session:
        booked = session.scalar(
            text("SELECT count(*) FROM bookings WHERE worker_id = :w"), {"w": worker}
        )
    assert booked == 0


# 42c: FENCE - B6.
def test_a_probe_with_an_unbookable_slot_cannot_tell_whether_an_address_books_here(
    people: People, app: FastAPI, owner: TestClient
) -> None:
    put_settings(owner, {"max_pending_per_email": 1})
    service_id = new_service(owner)
    seed(people.a, people.both, weekdays("09:00", "17:00"))
    assign(people.a, service_id, member_id(people.a, people.both))
    holder_email = fresh_email()
    holder_response = post_booking(
        new_client(app), people.a, service_id, email=holder_email, starts_at=at("09:00")
    )
    assert holder_response.status_code == 201
    off_grid = at("09:07")  # deliberately unbookable: off the 15-minute grid

    known = post_booking(
        new_client(app), people.a, service_id, email=holder_email, starts_at=off_grid
    )
    unknown = post_booking(
        new_client(app), people.a, service_id, email=fresh_email(), starts_at=off_grid
    )

    assert (known.status_code, known.json()) == (409, {"code": "slot_unavailable"})
    assert (unknown.status_code, unknown.json()) == (409, {"code": "slot_unavailable"})


# 50: FENCE, structural. One of the two fences that prove the lock (F-c).
def test_the_booking_transaction_takes_the_tenant_lock_first(
    people: People, app: FastAPI, ready: str, app_engine: Engine
) -> None:
    executed: list[tuple[str, Any]] = []

    def count(conn: object, cursor: object, statement: str, parameters: Any, *args: Any) -> None:
        executed.append((statement, parameters))

    client, email = new_client(app), fresh_email()
    sign_in_as(client, people.a, email)  # its own statements, not the booking's
    event.listen(app_engine, "before_cursor_execute", count)
    try:
        response = post_booking(client, people.a, ready, starts_at=at("09:00"), email=email)
    finally:
        event.remove(app_engine, "before_cursor_execute", count)

    assert response.status_code == 201
    # The booking's own transaction: the last tenant switch before the service row is read (step 0's
    # account() reads the session under its own tenant first, ZIF-117).
    service_read = next(i for i, (s, _) in enumerate(executed) if "FOR SHARE" in s)
    tenant_set = max(
        i
        for i, (s, _) in enumerate(executed[:service_read])
        if s.startswith("SELECT set_config('app.tenant_id'")
    )
    lock_statement, lock_params = executed[tenant_set + 1]
    assert lock_statement.startswith("SELECT pg_advisory_xact_lock(")
    # The LITERAL, never `bookings.LOCK_KEY` read back out of the module under test: that compared
    # the constant with itself, so `LOCK_KEY = 105` - a collision with schedule.OPENING_LOCK, which
    # would make the two locks serialise against each other - kept this green.
    assert lock_params == {"key": 51}
    assert bookings.LOCK_KEY != schedule.OPENING_LOCK


# 51: FENCE, behavioural. The other fence that proves the lock (F-c). The helper is what goes red
# (ZIF-310): without lock 51, or with it taken after the slot check, the second booking never
# waits. With the helper as a bare return both stay green: the second booking can run after the
# first commits. The lock taken after CANDIDATES but before the slot check stays green here; test
# 50 goes red on it. No deadlock between the two bookings was seen under any of these, so this
# test does not prove that half of its name.
def test_a_second_booker_waits_for_the_first_rather_than_deadlocking(
    people: People, app: FastAPI, ready: str, app_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_booked = availability.booked
    paused_once = threading.Event()
    holding = threading.Event()
    release = threading.Event()

    def paused_booked(db: Any, members_: Any, start: Any, end: Any, *, exclude: Any = None) -> Any:
        result = real_booked(db, members_, start, end, exclude=exclude)
        if not paused_once.is_set():
            paused_once.set()
            holding.set()
            release.wait(timeout=10)
        return result

    monkeypatch.setattr(availability, "booked", paused_booked)
    results: dict[str, Response] = {}

    def first() -> None:
        results["a"] = post_booking(new_client(app), people.a, ready, starts_at=at("09:00"))

    thread_a = threading.Thread(target=first)
    thread_a.start()
    assert holding.wait(timeout=10)

    def second() -> None:
        results["b"] = post_booking(
            new_client(app), people.a, ready, email=fresh_email(), starts_at=at("09:00")
        )

    thread_b = threading.Thread(target=second)
    thread_b.start()
    wait_until_blocked(app_engine, 1)
    release.set()
    thread_a.join(timeout=10)
    thread_b.join(timeout=10)
    assert not thread_a.is_alive() and not thread_b.is_alive()

    assert results["a"].status_code == 201
    assert (results["b"].status_code, results["b"].json()) == (409, {"code": "slot_unavailable"})


# 52: GUARD.
def test_an_operational_error_is_a_503_not_a_500(
    people: People, app: FastAPI, ready: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(db: object) -> Any:
        raise OperationalError("boom", {}, Exception("boom"))

    monkeypatch.setattr(schedule, "envelope", boom)

    response = post_booking(new_client(app), people.a, ready, starts_at=at("09:00"))

    assert (response.status_code, response.json()) == (503, {"code": "busy"})


def while_the_tenant_lock_is_held(
    client: TestClient, tenant_id: uuid.UUID, hold: float, send: Callable[[TestClient], Response]
) -> Response:
    """Send a request through the API's own engine (the lifespan's, not the suite's) while a second
    session holds the tenant lock, for at most `hold` seconds and never past the response."""
    holding, release = threading.Event(), threading.Event()

    def holder() -> None:
        with tenant_context(tenant_id) as session:
            session.execute(bookings.LOCK, {"key": bookings.LOCK_KEY})
            holding.set()
            release.wait(timeout=hold)

    suite_bind = SessionLocal.kw["bind"]
    try:
        with client:  # entering runs the lifespan, which binds the production engine
            thread = threading.Thread(target=holder)
            thread.start()
            assert holding.wait(timeout=10)
            try:
                response = send(client)
            finally:
                release.set()
                thread.join(timeout=10)
    finally:
        SessionLocal.configure(bind=suite_bind)  # the lifespan unbinds on exit; teardown needs it
    return response


def merchant_book(client: TestClient, service_id: str) -> Response:
    body = {"service_id": service_id, "new_client": {"name": "Walk-in"}, "starts_at": at("09:00")}
    return client.post("/api/bookings", json=body)


# 52b: FENCE (ZIF-114). A stalled holder of the tenant lock costs a booker a 503 after the API's
# lock_timeout, not a wait that pins a pooled connection until every tenant's requests hang on
# checkout. Kills: the API engine without a lock_timeout (the booking waits out the hold, 201).
def test_a_stalled_tenant_lock_holder_is_a_503_not_a_hang(people: People, ready: str) -> None:
    response = while_the_tenant_lock_is_held(
        new_client(create_app()), people.a, 30, lambda c: post_booking(c, people.a, ready)
    )

    assert (response.status_code, response.json()) == (503, {"code": "busy"})


# 52c: FENCE (ZIF-114). A brief, legitimate wait (a queue of bookers) still books. Kills: a timeout
# too short for a queue, such as `-c lock_timeout=5`, which Postgres reads as 5 milliseconds.
def test_a_booker_queued_behind_a_brief_holder_still_books(people: People, ready: str) -> None:
    response = while_the_tenant_lock_is_held(
        new_client(create_app()), people.a, 1, lambda c: post_booking(c, people.a, ready)
    )

    assert response.status_code == 201


# 52d: FENCE (ZIF-114). A route with no OperationalError catch of its own (the merchant booking)
# answers a lock timeout as 503 busy too. Kills: no app-level 55P03 handler (500 internal).
def test_a_lock_timeout_on_a_merchant_route_is_a_503(people: People, ready: str) -> None:
    owner = signed_in(create_app(), people.a, people.both)

    response = while_the_tenant_lock_is_held(owner, people.a, 30, lambda c: merchant_book(c, ready))

    assert (response.status_code, response.json()) == (503, {"code": "busy"})


# 52e: GUARD (ZIF-114). Any other OperationalError on that route is still a 500, logged: a lost
# database is not "busy". Kills: the app-level handler answering every OperationalError with 503.
def test_another_operational_error_on_a_merchant_route_is_still_a_500(
    owner: TestClient, ready: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*args: object) -> Any:
        raise OperationalError("boom", {}, QueryCanceled())  # a sqlstate, just not 55P03

    monkeypatch.setattr(availability, "candidates", boom)

    response = merchant_book(owner, ready)

    assert (response.status_code, response.json()) == (500, {"code": "internal"})


def thresholds_of(tenant_id: uuid.UUID, booking_id: str) -> tuple[int, int]:
    with tenant_context(tenant_id) as session:
        row = session.execute(
            text(
                "SELECT free_cancellation_hours, reschedule_cutoff_hours "
                "FROM bookings WHERE id = :id"
            ),
            {"id": booking_id},
        ).one()
    return (row.free_cancellation_hours, row.reschedule_cutoff_hours)


# 36: FENCE (T9) - AC-1. The two thresholds in force at booking time are SNAPSHOTTED onto the row,
# from the business's settings and from nowhere else. Modelled on 34b.
# Kills: INSERT_BOOKING omitting either column (23502, a 500 on the public POST); filling either
# from a constant, or from the other settings key.
def test_the_cancellation_thresholds_are_snapshotted_onto_the_booking(
    people: People, app: FastAPI, owner: TestClient, ready: str
) -> None:
    assert (
        put_settings(
            owner, {"free_cancellation_hours": 12, "reschedule_cutoff_hours": 6}
        ).status_code
        == 200
    )

    response = post_booking(new_client(app), people.a, ready, starts_at=at("09:00"))

    assert response.status_code == 201, response.json()
    assert thresholds_of(people.a, response.json()["id"]) == (12, 6)


# 36b: GUARD (T9b) - AC-1's immutability half, honestly labelled. It kills NOTHING in ZIF-55: the
# engine ships no caller (D5), so no reader resolves the thresholds from business_settings.read()
# at decision time, and nothing rewrites the row. Held for ZIF-54's reader to be fenced against.
def test_a_later_settings_change_does_not_reach_a_booking_already_made(
    people: People, app: FastAPI, owner: TestClient, ready: str
) -> None:
    assert (
        put_settings(
            owner, {"free_cancellation_hours": 12, "reschedule_cutoff_hours": 6}
        ).status_code
        == 200
    )
    booking_id = post_booking(new_client(app), people.a, ready, starts_at=at("09:00")).json()["id"]

    assert (
        put_settings(
            owner, {"free_cancellation_hours": 6, "reschedule_cutoff_hours": 1}
        ).status_code
        == 200
    )

    assert thresholds_of(people.a, booking_id) == (12, 6)


# 37: FENCE (T10) - the pydantic bound and the column CHECK are ONE pair, for BOTH columns. A
# value the registry accepts and the column's CHECK rejects is a 500 on the public booking POST,
# so the upper bound is asserted by BOOKING at it, not by reading the number back.
# Kills, on either column: a pydantic bound wider than its CHECK (le=8760 on
# reschedule_cutoff_hours: the 720 leg 500s on the insert); a bound narrower than the CHECK (the
# 720 leg 422s); a non-strict field (the "48" leg). Parametrised over both keys because varying
# only free_cancellation_hours left `reschedule_cutoff_hours: Field(ge=0, le=8760)` paired with
# `CHECK (reschedule_cutoff_hours BETWEEN 0 AND 24)` green - proved, both directions at once.
COLUMNS = ("free_cancellation_hours", "reschedule_cutoff_hours")


@pytest.mark.parametrize("key", COLUMNS)
@pytest.mark.parametrize(
    "value,expected",
    [(720, 200), (721, 422), (-1, 422), ("48", 422)],
    ids=["720", "721", "-1", "str"],
)
def test_the_threshold_bounds_match_the_column_check(
    people: People,
    app: FastAPI,
    owner: TestClient,
    ready: str,
    key: str,
    value: object,
    expected: int,
) -> None:
    response = put_settings(owner, {key: value})

    assert response.status_code == expected
    if expected == 200:
        booked = post_booking(new_client(app), people.a, ready, starts_at=at("09:00"))
        assert booked.status_code == 201, booked.json()
        assert thresholds_of(people.a, booked.json()["id"])[COLUMNS.index(key)] == 720


# 38: FENCE (ZIF-101) - the real clock (the booking path uses Postgres now()), never fixed calendar
# dates. A whole-day block on DAY refuses the DAY slot the public GET offered and never touches
# DAY + 1. Kills updating only the GET's reader and leaving bookings.TIME_OFF (which must no
# longer exist) reading the old instants-only shape.
def test_a_whole_day_block_refuses_the_booking_and_leaves_the_next_day_untouched(
    people: People, app: FastAPI, owner: TestClient, ready: str
) -> None:
    # Also seed DAY's own local midnight, which (Europe/Amsterdam always being ahead of UTC) falls
    # on the PREVIOUS UTC calendar date: a day_span derived from the UTC date instead of the
    # business's zone would miss it and leave it wrongly bookable.
    seed(people.a, people.both, [(d, "00:00", "01:00") for d in range(1, 8)])
    midnight_slot = to_utc(DAY, time_cls(0, 0), ZONE).strftime("%Y-%m-%dT%H:%M:%SZ")
    next_day_midnight_slot = to_utc(DAY + timedelta(days=1), time_cls(0, 0), ZONE).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )

    client = new_client(app)
    day_availability = client.get(
        f"/api/public/businesses/{people.a}/services/{ready}/availability",
        params={"from": DAY.isoformat(), "to": DAY.isoformat()},
    ).json()
    next_day = (DAY + timedelta(days=1)).isoformat()
    next_day_availability = client.get(
        f"/api/public/businesses/{people.a}/services/{ready}/availability",
        params={"from": next_day, "to": next_day},
    ).json()
    assert day_availability["slots"]
    assert next_day_availability["slots"]
    assert midnight_slot in day_availability["slots"]
    assert next_day_midnight_slot in next_day_availability["slots"]

    with tenant_context(people.a) as session:
        session.execute(
            text("""
            INSERT INTO time_off (tenant_id, member_id, first_day, last_day, reason)
            VALUES (:t, :m, :f, :l, 'Holiday')
            """),
            {
                "t": people.a,
                "m": member_id(people.a, people.both),
                "f": DAY.isoformat(),
                "l": DAY.isoformat(),
            },
        )

    blocked = post_booking(client, people.a, ready, starts_at=day_availability["slots"][0])
    assert (blocked.status_code, blocked.json()["code"]) == (409, "slot_unavailable")
    blocked_midnight = post_booking(client, people.a, ready, starts_at=midnight_slot)
    assert (blocked_midnight.status_code, blocked_midnight.json()["code"]) == (
        409,
        "slot_unavailable",
    )

    # Not next_day_availability["slots"][0]: with the added 00:00-01:00 shift, the earliest slot
    # IS next_day_midnight_slot itself (chronologically first), so booking it here would collide
    # with the still_open_midnight booking below. A distinct, unrelated slot on the same day.
    still_open = post_booking(
        client, people.a, ready, starts_at=at("09:00", DAY + timedelta(days=1))
    )
    assert still_open.status_code == 201
    still_open_midnight = post_booking(client, people.a, ready, starts_at=next_day_midnight_slot)
    assert still_open_midnight.status_code == 201


# ZIF-54 33: GUARD. create() re-derives the slot through availability.offered() and takes its
# least-loaded tiebreak from the rows offered() already read: exactly one booked() read per booking.
def test_create_reads_booked_exactly_once(
    people: People, app: FastAPI, ready: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[Any] = []
    real = availability.booked

    def counting(*args: Any, **kwargs: Any) -> Any:
        calls.append(kwargs.get("exclude"))
        return real(*args, **kwargs)

    monkeypatch.setattr(availability, "booked", counting)

    assert post_booking(new_client(app), people.a, ready).status_code == 201
    assert calls == [None]


# ZIF-157 B1 FENCE. Wrong impl: the message written to clients.client_note (per client, shown on
# every future booking), or a model-level length check (a bare invalid_request: the page cannot
# mark the field).
def test_the_message_is_the_booking_s_not_the_client_s(
    people: People, app: FastAPI, owner: TestClient, ready: str
) -> None:
    email = fresh_email()
    client = new_client(app)

    booked = post_booking(
        client, people.a, ready, email=email, message="  Please\nbe quiet  ", starts_at=at("09:00")
    )
    assert booked.status_code == 201, booked.json()
    detail = owner.get(f"/api/bookings/{booked.json()['id']}").json()
    assert detail["client_message"] == "Please\nbe quiet"
    with tenant_context(people.a) as session:
        note = session.scalar(
            text("SELECT client_note FROM clients WHERE email = :e"), {"e": email}
        )
    assert note is None

    for bad in ("x" * 1001, "a​b"):
        refused = post_booking(
            client, people.a, ready, email=email, message=bad, starts_at=at("11:00")
        )
        assert (refused.status_code, refused.json()) == (422, {"code": "message_invalid"})
    with tenant_context(people.a) as session:
        assert session.scalar(text("SELECT count(*) FROM bookings")) == 1

    blank = post_booking(client, people.a, ready, email=email, message="   ", starts_at=at("11:00"))
    assert blank.status_code == 201, blank.json()
    assert owner.get(f"/api/bookings/{blank.json()['id']}").json()["client_message"] is None


# ZIF-102, the accepted mid-booking currency race, closed. The booking page shows a price in the
# business's currency; the owner may change that currency until the first booking. The page sends
# the currency it showed (a query parameter, so either release reads the request during a rolling
# deploy), and a booking against a currency that changed meanwhile is refused.


def post_shown(
    client: TestClient, tenant_id: object, service_id: object, shown: str | None, **overrides: Any
) -> Response:
    params = {} if shown is None else {"shown_currency": shown}
    return client.post(
        booking_url(tenant_id, service_id), params=params, json=guest_body(**overrides)
    )


def change_currency_to(owner: TestClient, currency: str) -> None:
    body = {"currency": currency, "confirmed_prices": 1}
    changed = owner.put("/api/settings/currency", json=body)
    assert changed.status_code == 200, changed.json()


# FENCE. Wrong impl: today's code, which books the client at the number they saw in a currency
# they never saw.
def test_a_booking_from_a_page_that_showed_another_currency_is_refused(
    people: People, app: FastAPI, owner: TestClient, ready: str
) -> None:
    change_currency_to(owner, "USD")
    email = fresh_email()

    refused = post_shown(new_client(app), people.a, ready, "EUR", email=email)

    assert (refused.status_code, refused.json()) == (409, {"code": "currency_changed"})
    with tenant_context(people.a) as session:
        assert session.scalar(text("SELECT count(*) FROM bookings")) == 0
    assert placements(people.a, email) == (0, 0)  # given back: nothing was placed


# GUARD. The page showed the current currency: booked. (The lock is fenced by the concurrent test
# below, test_a_booking_that_waits_on_a_currency_change_is_refused_once_it_commits.)
def test_a_booking_from_a_page_that_showed_the_current_currency_is_placed(
    people: People, app: FastAPI, owner: TestClient, ready: str
) -> None:
    change_currency_to(owner, "USD")

    placed = post_shown(new_client(app), people.a, ready, "USD")

    assert placed.status_code == 201, placed.json()
    assert placed.json()["price"]["currency"] == "USD"


# GUARD (rolling deploy). A page from the previous release sends no currency, and still books.
def test_a_page_that_sends_no_currency_still_books(
    people: People, app: FastAPI, ready: str
) -> None:
    placed = post_shown(new_client(app), people.a, ready, None)

    assert placed.status_code == 201, placed.json()


# FENCE. Wrong impl: a free-form string, compared or not.
@pytest.mark.parametrize("shown", ["JPY", "eur", "", "EURO"])
def test_a_shown_currency_outside_the_list_is_a_422(
    people: People, app: FastAPI, ready: str, shown: str
) -> None:
    refused = post_shown(new_client(app), people.a, ready, shown)

    assert refused.status_code == 422
    with tenant_context(people.a) as session:
        assert session.scalar(text("SELECT count(*) FROM bookings")) == 0


# GUARD (rolling deploy). The shown currency is a query parameter, never a body key: the previous
# release's strict body refuses an unknown key with a 422, but ignores an unknown query parameter,
# so a page from this release still books through an API still on the previous one.
def test_the_shown_currency_is_a_query_parameter_not_a_body_key() -> None:
    assert "shown_currency" not in bookings.BookingIn.model_fields
    operation = create_app().openapi()["paths"][
        "/api/public/businesses/{tenant_id}/services/{service_id}/bookings"
    ]["post"]
    (param,) = [p for p in operation["parameters"] if p["name"] == "shown_currency"]
    assert (param["in"], param["required"]) == ("query", False)


# FENCE (concurrency). Wrong impl: comparing with a currency read before the service's FOR SHARE
# (say tenants.currency): it reads EUR while the change is uncommitted, then books the relabelled
# service at $35 after the client saw EUR 35. The booking must wait on the service row the change
# relabels, and compare with what it reads once the change commits. The helper is what proves it
# queued (ZIF-310). Without FOR SHARE, or with it taken after the read, the booking still queues,
# later, and is a 500 on the currency's foreign key. With the helper as a bare return all three
# stay green: the booking can run after the change commits.
def test_a_booking_that_waits_on_a_currency_change_is_refused_once_it_commits(
    people: People, app: FastAPI, ready: str, app_engine: Engine
) -> None:
    results: dict[str, Response] = {}

    def book() -> None:
        results["response"] = post_shown(new_client(app), people.a, ready, "EUR")

    with tenant_context(people.a) as db:
        changed = db.execute(text("SELECT outcome FROM change_currency('USD', 1)")).scalar()
        assert changed == "changed"
        thread = threading.Thread(target=book)
        thread.start()
        wait_until_blocked(app_engine, 1)  # on the service row the change relabelled
        assert thread.is_alive()
    thread.join(timeout=30)
    assert not thread.is_alive()

    response = results["response"]
    assert (response.status_code, response.json()) == (409, {"code": "currency_changed"})
    with tenant_context(people.a) as session:
        assert session.scalar(text("SELECT count(*) FROM bookings")) == 0
