"""The never-log fence: real flows, at DEBUG, checked for personal data reaching a log line.

CONTRIBUTING "Logging": ids only, never a password, token or its hash, cookie, email address,
name, business or service name, IP address, user agent, request body, query string or header.
"""

import asyncio
import base64
import hashlib
import json
import logging
import uuid
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI
from mypy_boto3_s3 import S3Client
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace import ReadableSpan
from sqlalchemy import Engine, text

from app import (
    admin_auth,
    auth,
    bookings,
    clients,
    csp_reports,
    erasure_holds,
    google_calendar_gateway,
    ledger,
    logs,
    payments,
    photos,
    retention,
    storage,
    totp,
)
from app import worker as worker_module
from app.config import MailSettings
from app.db import tenant_context
from app.jobs import Job, run_once
from app.mail import render, send_booking
from app.main import create_app
from app.worker import KINDS
from tests.conftest import (
    People,
    add_password,
    add_user,
    close_idle_app_connections,
    email_of,
    fresh_email,
    jobs_as_the_worker,
    mailed,
    member_id,
    migrate_tenant_context,
    new_client,
    put_settings,
    save_setting,
    sent_to,
    signed_in,
    token_in,
    upload,
)
from tests.stripe_fake import FakeGateway
from tests.test_booking_payments_api import make_shop, resume, run, sync
from tests.test_bookings_api import post_booking, sign_in_as
from tests.test_erased_client_reads import erase_in
from tests.test_erasure_holds import erase_announcing
from tests.test_erasure_ledger import ledger_store
from tests.test_photo_isolation import PROBE, probe
from tests.test_second_factor_db import issue_ticket
from tests.test_working_hours import seed

UA = {"User-Agent": "zif-never-log-agent/7"}


@pytest.fixture
def app(people: People) -> FastAPI:
    return create_app()


@pytest.fixture(autouse=True)
def clean_outbox(people: People, migrate_engine: Engine) -> Iterator[None]:
    yield
    # As the migrate role: the app role has no DELETE on email_outbox (ZB-10).
    for tenant_id in (people.a, people.b):
        with migrate_tenant_context(migrate_engine, tenant_id) as conn:
            conn.execute(text("DELETE FROM email_outbox"))


def run_jobs_once() -> None:
    """One batch of due jobs, run as the worker does, as ziftbook_worker: only it mints a link or
    sets an invite token (ZB-08)."""
    with jobs_as_the_worker():
        asyncio.run(run_once(KINDS))


def client_for(app: FastAPI) -> Any:
    client = new_client(app)
    client.headers.update(UA)
    return client


def test_no_personal_data_ever_reaches_a_log(
    people: People,
    app: FastAPI,
    migrate_engine: Engine,
    log_lines: Callable[[], list[dict[str, Any]]],
    mailgun_replies: dict[str, int | Exception],
    spans: Callable[[], list[ReadableSpan]],
    metric_reader: InMemoryMetricReader,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    never: list[str] = ["2001:db8:", "@example.com", UA["User-Agent"]]
    # The audit table persists across runs: only this run's rows are scanned for names.
    with migrate_engine.begin() as conn:
        conn.execute(text("SET LOCAL app.audit_review = 'on'"))
        started = conn.scalar(text("SELECT clock_timestamp()"))
    templates = (
        "sign_up",
        "sign_up_registered",
        "password_reset",
        "invite",
        "account_sign_up",
        "account_registered",
    )
    never += [render(template, "en")[0] for template in templates]

    def secret(value: str) -> None:
        never.append(value)

    def token_secret(token: str) -> None:
        secret(token)
        secret(hashlib.sha256(token.encode()).hexdigest())

    def cookie_secret(response: Any) -> None:
        value = response.cookies.get(auth.COOKIE)
        if value:
            secret(value)
            secret(hashlib.sha256(value.encode()).hexdigest())

    # 1: sign up, complete with a distinctive password and business name.
    sign_up_email = fresh_email()
    sign_up_password = "Studio-Zzyzx-Pw-1"
    business_name = "Studio Zzyzx-9"
    signer_name = "Zzyzx Signer-9"
    secret(sign_up_email)
    secret(sign_up_password)
    secret(business_name)
    secret(signer_name)

    anon = client_for(app)
    signed_up = anon.post("/api/sign-up", json={"email": sign_up_email, "locale": "en"})
    assert signed_up.status_code == 202
    signup_token = token_in(mailed(sign_up_email))
    token_secret(signup_token)
    response = anon.post(
        "/api/sign-up/complete",
        content=json.dumps(
            {
                "token": signup_token,
                "password": sign_up_password,
                "business_name": business_name,
                "country": "NL",
                "name": signer_name,
            }
        ),
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 201
    cookie_secret(response)

    # 2: sign in, wrong password then the right one.
    sign_in_password = "Right-Pw2-88"
    wrong_password = "wrong-Qx81"
    secret(sign_in_password)
    secret(wrong_password)
    secret(email_of(people.only_a))
    add_password(migrate_engine, people.only_a, sign_in_password)

    wrong = client_for(app).post(
        "/api/session", json={"email": email_of(people.only_a), "password": wrong_password}
    )
    assert wrong.status_code == 401
    right = client_for(app).post(
        "/api/session", json={"email": email_of(people.only_a), "password": sign_in_password}
    )
    assert right.status_code == 200
    cookie_secret(right)

    # 2b: a sign-up for an address that already has an account gets the "registered" mail.
    assert (
        client_for(app)
        .post("/api/sign-up", json={"email": email_of(people.only_a), "locale": "en"})
        .status_code
        == 202
    )
    mailed(email_of(people.only_a))

    # 3: password reset for a second account.
    reset_old_password = "Old-Pw3-77"
    reset_new_password = "New-Pw3-9977"
    secret(reset_old_password)
    secret(reset_new_password)
    secret(email_of(people.only_b))
    add_password(migrate_engine, people.only_b, reset_old_password)

    reset_client = client_for(app)
    assert (
        reset_client.post(
            "/api/password-reset", json={"email": email_of(people.only_b), "locale": "en"}
        ).status_code
        == 202
    )
    reset_token = token_in(mailed(email_of(people.only_b)))
    token_secret(reset_token)
    reset_response = reset_client.post(
        "/api/password-reset/complete",
        content=json.dumps({"token": reset_token, "password": reset_new_password}),
        headers={"content-type": "application/json"},
    )
    assert reset_response.status_code == 204
    cookie_secret(reset_response)

    # 4: PUT /api/settings with a distinctive value.
    timezone = "America/Argentina/ComodRivadavia"
    secret(timezone)
    owner = signed_in(app, people.a, people.both)
    owner.headers.update(UA)
    # published too: step 6c below hits the public availability route (ZIF-145 gate).
    assert put_settings(owner, {"timezone": timezone, "published": True}).status_code == 200
    # 4b: ZIF-232, a typed contact email (it waits for its inbox to confirm it).
    contact = "zzyzx-contact@example.net"
    secret(contact)
    assert put_settings(owner, {"contact_email": contact}).status_code == 200
    # 4c: a new link for it, the worker's send (the first job finds its request replaced) and the
    # confirm, with a dead link first.
    assert owner.post("/api/settings/contact-email/confirmation", json={}).status_code == 200
    assert owner.get("/api/settings/contact-email").status_code == 200
    contact_token = token_in(mailed(contact))
    token_secret(contact_token)
    token_secret(contact_token.partition(".")[2])
    linked = client_for(app)
    assert linked.post("/api/contact-email/confirm", json={"token": "x.y"}).status_code == 400
    confirmed = linked.post("/api/contact-email/confirm", json={"token": contact_token})
    assert confirmed.status_code == 204

    # 5: PATCH /api/members/{id} role change, as the owner.
    target = member_id(people.a, people.only_a)
    assert owner.patch(f"/api/members/{target}", json={"role": "owner"}).status_code == 200

    # 5b: PUT /api/members/{id}/display-name with a distinctive name, and working hours so the
    # public availability call below (6c) actually renders it.
    member_name = "Vivi Qzx-3"
    secret(member_name)
    assert (
        owner.put(
            f"/api/members/{target}/display-name", json={"display_name": member_name}
        ).status_code
        == 200
    )
    seed(people.a, people.only_a, [(d, "09:00", "17:00") for d in range(1, 8)])

    # 6: POST /api/services with a distinctive name.
    service_name = "Service Qwyx-4"
    secret(service_name)
    created = owner.post(
        "/api/services",
        json={
            "name": {"en": service_name},
            "price": {"amount_minor": 1000},
            "duration_minutes": 15,
        },
    )
    assert created.status_code == 201

    # 6b: PUT /api/services/{id}/workers, assigning a member.
    workers = owner.put(f"/api/services/{created.json()['id']}/workers", json=[str(target)])
    assert workers.status_code == 200

    # 6c: public availability for that service, no session.
    availability = client_for(app).get(
        f"/api/public/businesses/{people.a}/services/{created.json()['id']}/availability",
        params={"from": "2026-09-17", "to": "2026-09-18"},
    )
    assert availability.status_code == 200

    # 6d: a client, its notes, a recorded consent, and a search for it (ZIF-49).
    client_name = "Client Zqx-8"
    client_email = fresh_email()
    client_phone = "+31 6 55 44 33 22"
    client_note = "Note Wvx-5"
    internal_note = "Private Vbn-6"
    # Registered on its own: the search below sends this, not the whole name, and a log line that
    # echoed the raw query string would not contain "Client Zqx-8" for secret(client_name) to find
    # (a space is %20 on the wire anyway). CONTRIBUTING "Logging" forbids the query string.
    client_search = "Zqx-8"
    secret(client_search)
    secret(client_name)
    secret(client_email)
    secret(client_phone)
    secret("+31655443322")  # as stored (ZIF-152)
    secret(client_note)
    secret(internal_note)
    added_client = owner.post(
        "/api/clients", json={"name": client_name, "email": client_email, "phone": client_phone}
    )
    assert added_client.status_code == 201
    client_id = added_client.json()["id"]
    assert (
        owner.patch(
            f"/api/clients/{client_id}",
            json={"client_note": client_note, "internal_note": internal_note},
        ).status_code
        == 200
    )
    assert (
        owner.post(
            f"/api/clients/{client_id}/consents",
            json={"policy_version": "2026-09-01", "purposes": {"sms": True}},
        ).status_code
        == 201
    )
    assert owner.get("/api/clients", params={"q": client_search}).status_code == 200

    # 6e (ZIF-51): a guest booking POST at DEBUG, and the availability GET that finds its slot.
    # F-i: the 6c call above is fixed-dated and now in the past, so its slots list is empty - this
    # flow needs its OWN future-dated GET.
    # The business's date (the default zone), never the host's (ZIF-54 F1).
    today = datetime.now(ZoneInfo("Europe/Amsterdam")).date()
    booking_day = (today + timedelta(days=2)).isoformat()
    own_availability = client_for(app).get(
        f"/api/public/businesses/{people.a}/services/{created.json()['id']}/availability",
        params={"from": booking_day, "to": booking_day},
    )
    assert own_availability.status_code == 200
    slots = own_availability.json()["slots"]
    assert slots, "no slots offered for the logging flow to book"
    booker_name = "Booker Zvq-9"
    booker_email = fresh_email()
    booker_phone = "+31 6 11 22 33 44"
    secret(booker_name)
    secret(booker_email)
    secret(booker_phone)
    secret("+31611223344")  # as stored (ZIF-152)
    # ZIF-157: the client's message for the merchant, through the merchant email and a 422.
    booker_message = "Message Qx-7 for the salon"
    bad_message = "Message Qx-8\twith a tab"
    secret(booker_message)
    secret("Message Qx-8")
    # ZIF-117: the public POST books only for the signed-in address itself.
    booker = client_for(app)
    sign_in_as(booker, people.a, booker_email)

    # 6f (ZIF-53): a pending booking sends booking_received (client) and booking_request (merchant);
    # the owner's confirm then sends booking_confirmed with its .ics. The reminder's due_at is a day
    # away, so run_once leaves it queued.
    refused = booker.post(
        f"/api/public/businesses/{people.a}/services/{created.json()['id']}/bookings",
        json={
            "starts_at": slots[0],
            "name": booker_name,
            "email": booker_email,
            "phone": booker_phone,
            "message": bad_message,
            "policy_version": clients.policy_version_for("en"),
            "consents": {},
        },
    )
    assert refused.status_code == 422, refused.text
    assert refused.json()["code"] == "message_invalid"
    booked = booker.post(
        f"/api/public/businesses/{people.a}/services/{created.json()['id']}/bookings",
        json={
            "starts_at": slots[0],
            "name": booker_name,
            "email": booker_email,
            "phone": booker_phone,
            "message": booker_message,
            "policy_version": clients.policy_version_for("en"),
            "consents": {},
        },
    )
    assert booked.status_code == 201
    run_jobs_once()
    confirmed = owner.patch(f"/api/bookings/{booked.json()['id']}", json={"status": "confirmed"})
    assert confirmed.status_code == 200
    run_jobs_once()

    # 6g (ZIF-122): a second booking's hold runs out and the sweep settles it, logging its count.
    assert len(slots) >= 2  # slots[-1] must not be 6f's slot, which is taken
    lapsed = booker.post(
        f"/api/public/businesses/{people.a}/services/{created.json()['id']}/bookings",
        json={
            "starts_at": slots[-1],
            "name": booker_name,
            "email": booker_email,
            "phone": booker_phone,
            "policy_version": clients.policy_version_for("en"),
            "consents": {},
        },
    )
    assert lapsed.status_code == 201
    with tenant_context(people.a) as session:
        session.execute(
            text("UPDATE bookings SET expires_at = now() - interval '1 hour' WHERE id = :id"),
            {"id": lapsed.json()["id"]},
        )
    assert bookings.sweep() >= 1

    # 6h (ZIF-121): a decline with a message; the text goes to the client's email and nowhere else.
    assert len(slots) >= 4  # clear of 6f's slot and its buffer; 6g's expired hold is free again
    declined = booker.post(
        f"/api/public/businesses/{people.a}/services/{created.json()['id']}/bookings",
        json={
            "starts_at": slots[-2],
            "name": booker_name,
            "email": booker_email,
            "phone": booker_phone,
            "policy_version": clients.policy_version_for("en"),
            "consents": {},
        },
    )
    assert declined.status_code == 201
    decline_message = "Zzyzx-9 fully booked that day"
    secret(decline_message)
    assert (
        owner.patch(
            f"/api/bookings/{declined.json()['id']}",
            json={"status": "declined", "message": decline_message},
        ).status_code
        == 200
    )
    run_jobs_once()

    # 6i (ZIF-130): a block over 6f's confirmed booking is refused with its client's name in the
    # body, and only there.
    in_the_way = datetime.fromisoformat(slots[0])
    refused = owner.post(
        f"/api/members/{target}/time-off",
        json={
            "starts_at": in_the_way.isoformat(),
            "ends_at": (in_the_way + timedelta(minutes=30)).isoformat(),
        },
    )
    assert refused.status_code == 409
    assert refused.json()["bookings"][0]["client_name"] == booker_name

    # 6j (ZB-05): a guest over the business's unproven cap is refused and the owners' alert goes.
    monkeypatch.setattr(bookings, "UNPROVEN_PER_BUSINESS_HOUR", 0)
    paused = client_for(app).post(
        f"/api/public/businesses/{people.a}/services/{created.json()['id']}/bookings",
        json={
            "starts_at": slots[1],
            "name": booker_name,
            "email": booker_email,
            "phone": booker_phone,
            "policy_version": clients.policy_version_for("en"),
            "consents": {},
        },
    )
    assert paused.status_code == 429
    run_jobs_once()

    # 6k (ZIF-58): the booker's client is erased as the erase route will erase it (its confirmed
    # booking cancelled by the owner first, then the erase function), and the console reads around
    # it.
    with tenant_context(people.a) as session:
        gone = session.scalar(
            text("SELECT client_id FROM bookings WHERE id = :id"), {"id": booked.json()["id"]}
        )
    cancelled = owner.patch(
        f"/api/bookings/{booked.json()['id']}", json={"status": "cancelled_by_merchant"}
    )
    assert cancelled.status_code == 200
    run_jobs_once()
    with migrate_tenant_context(migrate_engine, people.a) as conn:
        erase_in(conn, gone)
    assert str(gone) not in [c["id"] for c in owner.get("/api/clients").json()]
    assert owner.patch(f"/api/clients/{gone}", json={"client_note": client_note}).status_code == 404
    assert (
        owner.post(
            f"/api/clients/{gone}/consents",
            json={"policy_version": "2026-09-01", "purposes": {"sms": True}},
        ).status_code
        == 404
    )
    rebooked = owner.post(
        "/api/bookings",
        json={
            "service_id": created.json()["id"],
            "member_id": str(target),
            "client_id": str(gone),
            "starts_at": slots[1],
        },
    )
    assert rebooked.status_code == 422
    assert owner.get("/api/bookings/pending").status_code == 200
    agenda = owner.get("/api/bookings", params={"from": slots[0], "to": slots[-1]})
    assert agenda.status_code == 200
    assert owner.get(f"/api/bookings/{booked.json()['id']}").json()["client_erased"] is True
    team_mail = {"booking_id": booked.json()["id"], "template": "booking_new"}
    send_booking(
        Job(uuid.uuid4(), "email.booking", people.a, {**team_mail, "user_id": str(people.both)})
    )

    # 6l (ZIF-58): the 6d client, with its notes and consent, is erased by erase_client as the
    # owner's live session, the database half of the erase route.
    with tenant_context(people.a) as session:
        session.execute(bookings.LOCK, {"key": bookings.LOCK_KEY})
        assert session.scalar(
            text("SELECT erase_client(:h, :id)"),
            {"h": auth.hash_token(owner.cookies[auth.COOKIE]), "id": client_id},
        )
    assert client_id not in [c["id"] for c in owner.get("/api/clients").json()]

    # 6m (ZIF-58): a client erased by its owner, its booking still to come cancelled by the
    # erasure, keeps a contact hold. Its cancellation and a failed refund are mailed through the
    # hold; then the hold, found two days past its purge date, is purged by the backstop job and
    # the sweep, with the ERROR that says so.
    held_email = fresh_email()
    held_name = "Held Client Zqh-4"
    secret(held_email)
    secret(held_name)
    held_booking = owner.post(
        "/api/bookings",
        json={
            "service_id": created.json()["id"],
            "member_id": str(target),
            "new_client": {"name": held_name, "email": held_email},
            "starts_at": slots[1],
        },
    )
    assert held_booking.status_code == 201, held_booking.text
    held_id = held_booking.json()["id"]
    with tenant_context(people.a) as session:
        held_client = session.scalar(
            text("SELECT client_id FROM bookings WHERE id = :id"), {"id": held_id}
        )
    erase_announcing(migrate_engine, people, held_client)
    with tenant_context(people.a) as session:
        session.execute(bookings.LOCK, {"key": bookings.LOCK_KEY})
        bookings.email(session, people.a, held_id, "booking_cancelled", merchant=True)
        told = session.scalar(
            payments.TELL_REFUND_FAILED,
            {
                "booking_id": held_id,
                "refund_id": None,
                "details": json.dumps({"amount_minor": 1000, "refund": None}),
            },
        )
        payments._mail_refund_failed(session, people.a, held_id, told)
    run_jobs_once()  # the two emails, through the hold
    assert len(sent_to(held_email)) == 2
    with tenant_context(people.a) as session:
        erasure_holds.enqueue_purge(
            session, people.a, held_client, datetime.now().astimezone() - timedelta(days=32)
        )
    with migrate_tenant_context(migrate_engine, people.a) as conn:
        conn.execute(
            text(
                "UPDATE client_erasure_holds SET purge_after = now() - interval '2 days',"
                " created_at = now() - interval '32 days' WHERE client_id = :c"
            ),
            {"c": held_client},
        )
    run_jobs_once()  # the overdue backstop purge
    with jobs_as_the_worker():
        erasure_holds.sweep()

    # 6n (ZIF-58): the ledger. The 6l erasure's entry is written by its job; a client whose
    # erasure a restore undid (its entry in the ledger, the client back in the database, with
    # its name, address and notes) is erased again by reapply; backfill queues the worker, which
    # writes the reapplied tombstone's entry (the core stamped a new time) and skips the rest.
    restored_name = "Client Restored-4"
    restored_email = fresh_email()
    restored_note = "Note Rst-4"
    for value in (restored_name, restored_email, restored_note):
        secret(value)
    restored = owner.post("/api/clients", json={"name": restored_name, "email": restored_email})
    assert restored.status_code == 201
    restored_id = uuid.UUID(restored.json()["id"])
    assert (
        owner.patch(f"/api/clients/{restored_id}", json={"client_note": restored_note}).status_code
        == 200
    )
    with ledger_store(monkeypatch):
        with tenant_context(people.a) as session:
            erased_at = session.scalar(
                text("SELECT erased_at FROM clients WHERE id = :id"), {"id": client_id}
            )
            ledger.enqueue(session, people.a, uuid.UUID(client_id), erased_at)
        run_jobs_once()
        lost = ledger.Entry(people.a, restored_id, datetime.now(ZoneInfo("UTC")))
        storage.ledger_write(lost.key, lost.body())
        since = (lost.erased_at - timedelta(hours=1)).isoformat()
        close_idle_app_connections()  # reapply refuses while an app session is connected
        assert ledger.main(["reapply", "--since", since, "--reason", "restore drill"]) == 0
        assert ledger.main(["backfill", "--since", since]) == 0
        run_jobs_once()
    assert str(restored_id) not in [c["id"] for c in owner.get("/api/clients").json()]

    # 7: invite flow — send, list, a wrong token, then accept with a brand-new account.
    invite_email = fresh_email()
    invite_password = "Invite-Pw7-55"
    invitee_name = "Zzyzx Invitee-7"
    secret(invite_email)
    secret(invite_password)
    secret(invitee_name)

    assert owner.post("/api/invites", json={"email": invite_email}).status_code == 201
    assert owner.get("/api/invites").status_code == 200

    invite_token = token_in(mailed(invite_email))
    token_secret(invite_token)

    # Same shape, wrong digest: exercises the "no matching invite" path, not just the regex one.
    tenant_part, _, secret_part = invite_token.partition(".")
    flipped = "A" if secret_part[-1] != "A" else "B"
    wrong_token = f"{tenant_part}.{secret_part[:-1]}{flipped}"
    wrong_accept = client_for(app).post(
        "/api/invites/accept",
        json={"token": wrong_token, "password": invite_password, "name": invitee_name},
    )
    assert wrong_accept.status_code == 400

    accepted = client_for(app).post(
        "/api/invites/accept",
        json={"token": invite_token, "password": invite_password, "name": invitee_name},
    )
    assert accepted.status_code == 201
    cookie_secret(accepted)

    # 7b: a person from before names were asked for gives theirs.
    legacy_name = "Zzyzx Legacy-3"
    secret(legacy_name)
    with migrate_engine.begin() as conn:
        conn.execute(text("UPDATE users SET name = NULL WHERE id = :u"), {"u": people.only_b})
    assert (
        signed_in(app, people.b, people.only_b)
        .put("/api/session/name", json={"name": legacy_name})
        .status_code
        == 200
    )
    # Names are never event details or targets either (the audit trail is not a log, but the same
    # rule holds: it would be read by whoever reads events).
    with migrate_engine.begin() as conn:
        conn.execute(text("SET LOCAL app.audit_review = 'on'"))
        recorded = json.dumps(
            [
                dict(row)
                for row in conn.execute(
                    text(
                        "SELECT action, target, details FROM audit_events "
                        "WHERE created_at >= :started"
                    ),
                    {"started": started},
                ).mappings()
            ],
            default=str,
        )
    assert '"user_name_set"' in recorded  # the window holds this test's events
    for value in (signer_name, invitee_name, legacy_name):
        assert value not in recorded, value

    # 8: forced 500, a real duplicate-email error, the email known only at runtime.
    def duplicate_email() -> None:
        with migrate_engine.begin() as conn:
            conn.execute(
                text("INSERT INTO users (email) VALUES (:email), (:email)"),
                {"email": sign_up_email},
            )

    app.add_api_route("/api/test/duplicate-email", duplicate_email, methods=["POST"], tags=["test"])
    forced = client_for(app).post("/api/test/duplicate-email", json={})
    assert forced.status_code == 500

    # 8b (ZIF-234): a platform admin enrols, then sends a wrong code: "totp enrolment failed" and
    # "second factor failed" carry the user id and the count, never the email, code or secret.
    admin_id = add_user(migrate_engine)
    admin_password = "Admin-Zzyzx-Pw-5"
    secret(email_of(admin_id))
    secret(admin_password)
    add_password(migrate_engine, admin_id, admin_password)
    with migrate_engine.begin() as conn:
        conn.execute(text("INSERT INTO platform_admins (user_id) VALUES (:u)"), {"u": admin_id})
    ticket = issue_ticket(admin_id)
    secret(ticket)
    console = client_for(app)
    started_admin = console.post(
        "/api/admin/session", json={"email": email_of(admin_id), "password": admin_password}
    )
    assert started_admin.status_code == 200
    admin_cookie = console.cookies[admin_auth.ADMIN_COOKIE]
    secret(admin_cookie)
    secret(hashlib.sha256(admin_cookie.encode()).hexdigest())
    begun = console.post("/api/admin/totp/enrolment", json={"ticket": ticket})
    assert begun.status_code == 200
    totp_secret = base64.b32decode(begun.json()["secret"])
    secret(begun.json()["secret"])
    secret(totp_secret.hex())
    now_step = int(datetime.now().timestamp()) // totp.STEP
    taken = {totp.code(totp_secret, step) for step in range(now_step - 2, now_step + 4)}
    wrong_code = next(c for c in (f"{i:06d}" for i in range(1_000_000)) if c not in taken)
    secret(f'"{wrong_code}"')
    refused_setup = console.post("/api/admin/totp/enrolment/confirm", json={"code": wrong_code})
    assert refused_setup.status_code == 401
    confirmed = console.post(
        "/api/admin/totp/enrolment/confirm", json={"code": totp.code(totp_secret, now_step)}
    )
    assert confirmed.status_code == 200
    for code in confirmed.json()["recovery_codes"]:
        secret(code)
    refused_code = console.post("/api/admin/session/second-factor", json={"code": wrong_code})
    assert refused_code.status_code == 401

    # 9: Mailgun refuses a fresh sign-up link, its reply quoting the address; run directly.
    fail_email = fresh_email()
    secret(fail_email)
    assert (
        client_for(app).post("/api/sign-up", json={"email": fail_email, "locale": "en"}).status_code
        == 202
    )

    mailgun_replies[fail_email] = 400
    try:
        run_jobs_once()
    finally:
        with migrate_engine.begin() as conn:
            conn.execute(
                text("""
                DELETE FROM jobs WHERE kind = 'email.token'
                  AND payload->>'token_id' IN (SELECT id::text FROM email_tokens WHERE email = :e)
                """),
                {"e": fail_email},
            )

    # 10 (ZIF-236): CSP violation reports quoting this run's token, business name, email and the
    # user agent, in both formats. Only route templates and categories may reach a line.
    csp_reports.reset()
    app_url = MailSettings().app_url.rstrip("/")
    reporter = client_for(app)
    # The blocked host below carries the token lower-cased, a checkout's URL Stripe's secret.
    secret(signup_token.lower()[:40])
    client_secret = "pi_Zzyzx9_secret_" + hashlib.sha256(signup_token.encode()).hexdigest()[:24]
    secret(client_secret)
    legacy_report = {
        "csp-report": {
            "document-uri": f"{app_url}/en/reset-password?e={sign_up_email}#{signup_token}",
            "referrer": f"https://hooks.stripe.com/?t={signup_token}",
            "effective-directive": "script-src-elem",
            "original-policy": "script-src 'self'",
            "disposition": "report",
            "blocked-uri": f"https://{signup_token.lower()[:40]}.example.com/x?e={sign_up_email}",
            "source-file": f"{app_url}/en/{business_name}?n={signer_name}",
            "script-sample": f"{signer_name} {sign_up_email}",
        }
    }
    batch_report = [
        {
            "type": "csp-violation",
            "url": f"{app_url}/en/booking#{signup_token}",
            "user_agent": UA["User-Agent"],
            "body": {
                "documentURL": f"{app_url}/en/booking?n={business_name}#{signup_token}",
                "blockedURL": f"https://{sign_up_email.replace('@', '-')}.test/",
                "effectiveDirective": "connect-src",
                "sample": f"{signer_name} {sign_up_email}",
                "disposition": "enforce",
            },
        },
        {
            "type": "csp-violation",
            "url": f"{app_url}/en/{business_name}/book",
            "body": {
                "documentURL": f"{app_url}/en/salon-zzyzx/book?service=1&booking=2"
                f"&payment_intent=pi_Zzyzx9&payment_intent_client_secret={client_secret}"
                "&redirect_status=succeeded",
                "blockedURL": f"https://js.stripe.com/v3?secret={client_secret}",
                "sourceFile": f"{app_url}/en/salon-zzyzx/book?s={client_secret}",
                "effectiveDirective": "frame-src",
                "disposition": "report",
            },
        },
    ]
    for body, media in (
        (legacy_report, "application/csp-report"),
        (batch_report, "application/reports+json"),
    ):
        reported = reporter.post(
            "/api/csp-reports", content=json.dumps(body), headers={"content-type": media}
        )
        assert reported.status_code == 204
    assert len([line for line in log_lines() if line["msg"] == "csp violation"]) == 3
    # The drop line too: a batch past its cap and a cross-site report, written at once.
    over_cap = batch_report * (csp_reports.MAX_REPORTS + 1)
    cross_site = {"content-type": "application/reports+json", "sec-fetch-site": "cross-site"}
    for headers in ({"content-type": "application/reports+json"}, cross_site):
        reported = reporter.post("/api/csp-reports", content=json.dumps(over_cap), headers=headers)
        assert reported.status_code == 204
    csp_reports.flush_drops_now()
    assert [line for line in log_lines() if line["msg"] == "csp reports dropped"]

    dumped = json.dumps(log_lines())
    for value in never:
        assert value not in dumped, value

    # INFRA-106: what leaves over OTLP too, every span and metric point of the same flows.
    exported = json.dumps([s.to_json() for s in spans()])
    data = metric_reader.get_metrics_data()
    assert data is not None
    exported += data.to_json()
    for value in never:
        assert value not in exported, value

    lines = log_lines()
    assert any(line["msg"] == "access" for line in lines)
    unhandled = [line for line in lines if line["msg"] == "unhandled error"]
    assert len(unhandled) == 1
    failed = [line for line in lines if line["msg"] == "job failed"]
    assert len(failed) == 1
    assert failed[0]["error"] == "HTTPError"
    sent = {line["template"] for line in lines if line["msg"] == "email sent"}
    assert {"sign_up", "sign_up_registered", "password_reset", "invite"} <= sent
    assert {"contact_email_confirm", "contact_email_changed"} <= sent
    assert {"booking_received", "booking_request", "booking_confirmed", "booking_declined"} <= sent
    assert "booking_flood" in sent
    assert {"booking_cancelled", "booking_refund_failed"} <= sent
    late = [line for line in lines if line["msg"] == "contact hold purged late"]
    assert [(line["level"], line["client_id"]) for line in late] == [("ERROR", str(held_client))]
    ledgered = {line["msg"] for line in lines} & {
        "erasure ledgered",
        "erasures reapplied",
        "ledger backfill queued",
    }
    assert len(ledgered) == 3
    flood = [line for line in lines if line["msg"] == "booking flood"]
    assert [(line["level"], line["tenant_id"]) for line in flood] == [("WARNING", str(people.a))]
    for msg in ("totp enrolment failed", "second factor failed"):
        failed_codes = [line for line in lines if line["msg"] == msg]
        assert [(line["level"], line["user_id"], line["failures"]) for line in failed_codes] == [
            ("WARNING", str(admin_id), 1)
        ], msg
    email_failed = [line for line in lines if line["msg"] == "email failed"]
    assert [(line["template"], line["error"]) for line in email_failed] == [
        ("sign_up", "HTTPError")
    ]


# ZIF-158 B2 14. fence. Kills: logging the PaymentStart (a client_secret finishes a payment for
# whoever reads it).
def test_a_client_secret_never_reaches_a_log_a_span_or_a_job(
    people: People,
    app: FastAPI,
    migrate_engine: Engine,
    fake_stripe: FakeGateway,
    log_lines: Callable[[], list[dict[str, Any]]],
    spans: Callable[[], list[ReadableSpan]],
) -> None:
    save_setting(people.a, "published", True)
    owner = signed_in(app, people.a, people.both)
    service_id = make_shop(people, owner, fake_stripe)
    client = new_client(app)
    made = post_booking(client, people.a, service_id, payment="check")
    booking_id = made.json()["id"]
    resume(client, people, booking_id)
    fake_stripe.confirm(fake_stripe.latest(booking_id))
    sync(client, people, booking_id)
    run("payment.settle", "stripe.event")
    payments.reconcile(people.a, fake_stripe.latest(booking_id))
    secrets = [got["client_secret"] for got in fake_stripe.intents.values()]
    assert secrets and made.json()["payment"]["client_secret"] in secrets

    with migrate_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(people.a)})
        stored = " ".join(
            str(value)
            for value in [
                *conn.scalars(text("SELECT payload::text FROM jobs")),
                *conn.scalars(text("SELECT details::text FROM booking_events")),
            ]
        )
    everything = json.dumps(log_lines()) + json.dumps(
        [dict(span.attributes or {}) | {"name": span.name} for span in spans()]
    )
    for secret in secrets:
        assert secret not in everything + stored


# ZIF-146 (security N12): the account routes log ids and outcome codes only. Kills: logging the
# typed email, the name or phone, the account cookie or its hash.
def test_the_account_routes_log_no_personal_data(
    people: People,
    app: FastAPI,
    migrate_engine: Engine,
    log_lines: Callable[[], list[dict[str, Any]]],
) -> None:
    password = "Account-Pw-Zq-71"
    add_password(migrate_engine, people.both, password)
    email = email_of(people.both)
    name, phone = "Zzyzx Account-7", "+31687654321"
    never = [email, name, phone, "2001:db8:", UA["User-Agent"], password]
    client = client_for(app)

    wrong = client.post("/api/account/session", json={"email": email, "password": "Wrong-1"})
    assert wrong.status_code == 401
    right = client.post("/api/account/session", json={"email": email, "password": password})
    assert right.status_code == 200
    token = right.cookies.get(auth.ACCOUNT_COOKIE)
    assert token
    never += [token, hashlib.sha256(token.encode()).hexdigest()]
    changed = client.patch("/api/account", json={"name": name, "phone": phone})
    assert changed.status_code == 200
    assert client.get("/api/account").json()["phone"] == phone
    assert client.request("DELETE", "/api/account/session", json={}).status_code == 204

    dumped = json.dumps(log_lines())
    assert any(line["msg"] == "access" for line in log_lines())
    for value in never:
        assert value not in dumped, value


@pytest.fixture
def sql_logging(monkeypatch: pytest.MonkeyPatch) -> None:
    """ZIF_LOG_SQL on, before log_lines configures logging: statements reach the log too."""
    monkeypatch.setenv("ZIF_LOG_SQL", "true")


# ZIF-235 (build review, security #7): the retention flows at DEBUG with SQL logging: a sweep that
# deletes rows holding addresses, browsers and a hashed email, a held sweep with an invalid hold
# value, and a worker iteration whose sweep fails (as the app role, which may not call it). Their
# lines carry counts, booleans, the hold value and error classes, never what the rows held.
def test_the_retention_sweep_never_logs_what_it_deletes(
    people: People,
    app_engine: Engine,
    superuser: Engine,
    audit_marker: str,
    sql_logging: None,
    log_lines: Callable[[], list[dict[str, Any]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    address, agent = "2001:db8:5ec:7e7::9", "zif-retention-never-log/3"
    email_hash = hashlib.sha256(fresh_email().encode()).hexdigest()
    never = [address, "192.0.2.199", agent, email_hash]
    with app_engine.begin() as conn:
        conn.execute(
            text("""
            INSERT INTO rate_limits (key, window_start, hits) VALUES
              ('test-retention-log:ip:' || :a, now() - interval '3 days', 1),
              ('test-retention-log:email:' || :e, now() - interval '3 days', 1)
            """),
            {"a": address, "e": email_hash},
        )
    with tenant_context(people.a) as session:
        token = auth.create(session, people.only_a, ip=address, user_agent=agent)
    never.append(token)
    with app_engine.begin() as conn:
        conn.execute(
            text("UPDATE sessions SET expires_at = now() - interval '2 hours' WHERE id_hash = :h"),
            {"h": auth.hash_token(token)},
        )
    with superuser.begin() as conn:
        conn.execute(
            text("""
            INSERT INTO audit_events (action, target, ip, user_agent, created_at)
            VALUES ('sign_in_failed', :t, '192.0.2.199', :ua, now() - interval '40 days')
            """),
            {"t": f"{audit_marker}:old", "ua": agent},
        )

    # The seeding above runs on test engines that log their parameters: only what follows counts.
    seeded = len(log_lines())
    with jobs_as_the_worker():
        retention.sweep()
        retention.sweep(hold=retention.parse_hold("0", datetime.now().date()))
    direct = log_lines()[seeded:]

    # A worker iteration as ziftbook_app: the sweep fails (42501) and the invalid hold errs.
    monkeypatch.setattr(bookings, "sweep", lambda: 0)

    async def one_iteration() -> None:
        stop = asyncio.Event()
        hold = retention.parse_hold("0", datetime.now().date())
        worker_start = len(log_lines())
        task = asyncio.create_task(worker_module.work({}, None, stop, hold))
        try:
            async with asyncio.timeout(10):
                while not any(
                    line["msg"] == "retention sweep failed" for line in log_lines()[worker_start:]
                ):
                    await asyncio.sleep(0.01)
        finally:
            stop.set()
            await asyncio.wait_for(task, 5)

    asyncio.run(one_iteration())

    lines = log_lines()[seeded:]
    dumped = json.dumps(lines)
    for value in never:
        assert value not in dumped, value
    swept = [line for line in direct if line["msg"] == "retention swept"]
    assert len(swept) == 2 and swept[1]["hold_until"] == "0"
    failed = [line for line in lines if line["msg"] == "retention sweep failed"]
    assert failed and all(line["level"] == "ERROR" and "exc" in line for line in failed)
    assert any(line["msg"].startswith("retention hold value invalid") for line in lines)
    assert any(line["logger"] == "sqlalchemy.engine.Engine" for line in lines)  # SQL was logged


# ZIF-230 fence. Kills: a failing photo decode logging the upload's bytes, the store's secret or
# anything personal: its lines carry ids, integers and closed sets only.
def test_a_failing_photo_decode_logs_ids_only(
    people: People,
    app: FastAPI,
    s3: S3Client,
    log_lines: Callable[[], list[dict[str, Any]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(photos, "CHILD", PROBE)
    monkeypatch.setattr(photos, "DECODE_TIMEOUT", 1.0)
    marker = "zif230-upload-" + uuid.uuid4().hex
    never = [marker, email_of(people.both), "dev-secret", "testclient"]
    owner = signed_in(app, people.a, people.both)
    for mode in ("probe-crash", "probe-sleep", "probe-exit-before:4", "probe-raw"):
        upload_id = upload(s3, people.a, probe(mode, marker.encode()))
        assert owner.post(f"/api/photo-uploads/{upload_id}/check", json={}).status_code in (
            422,
            503,
        )
    lines = log_lines()
    dumped = json.dumps(lines)
    for value in never:
        assert value not in dumped, value
    decoder = [
        line
        for line in lines
        if line["msg"] in ("photo decoder failed", "photo decoder could not start")
    ]
    assert [line["decoder"] for line in decoder] == ["signal", "starved", "import", "protocol"]
    allowed = {"decoder", "upload_id", "cpu_ms", "signal", "exit_code", "peak_kb"}
    for line in decoder:
        assert set(line) - set(lines[0]) - {"msg"} <= allowed | {"ts", "level", "logger"}


@pytest.mark.parametrize("kind", ("json", "text"))
def test_google_calendar_logs_allow_only_outcome_fields(kind: Literal["json", "text"]) -> None:
    sentinel = "private-google-calendar-zzyzx"
    logger = logging.getLogger(google_calendar_gateway.__name__)
    record = logger.makeRecord(
        logger.name,
        logging.INFO,
        __file__,
        0,
        "unsafe message %s",
        (sentinel,),
        (ValueError, ValueError(sentinel), None),
        extra={
            "op": google_calendar_gateway.Operation.EXCHANGE,
            "outcome": google_calendar_gateway.Outcome.INVALID_IDENTITY,
            "status_class": google_calendar_gateway.StatusClass.SUCCESS,
            "duration_ms": 12,
            "body": sentinel,
            "token": sentinel,
            "query": sentinel,
        },
    )
    record.context = {"user": sentinel}
    line = logs.Formatter(kind).format(record)
    assert sentinel not in line
    if kind == "json":
        payload = json.loads(line)
        assert set(payload) == {
            "ts",
            "level",
            "logger",
            "msg",
            "op",
            "outcome",
            "status_class",
            "duration_ms",
        }
        assert payload["msg"] == "google calendar gateway"
        assert payload["op"] == "exchange_code"
        assert payload["outcome"] == "invalid_identity"
        assert payload["status_class"] == "2xx"
        assert payload["duration_ms"] == 12
    else:
        assert line.endswith(
            "op=exchange_code outcome=invalid_identity status_class=2xx duration_ms=12"
        )
