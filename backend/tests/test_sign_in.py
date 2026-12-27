import secrets
import threading
import time
import unicodedata
import uuid
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import Engine, text

from app import auth, limits, passwords, turnstile
from app.db import SessionLocal, tenant_context
from app.errors import ApiError
from app.main import create_app
from tests.conftest import (
    PASSWORD,
    People,
    add_password,
    add_user,
    cookie_named,
    email_of,
    fresh_address,
    fresh_email,
    member_id,
    migrate_tenant_context,
    new_client,
    signed_in,
    suspend,
    wait_until_blocked,
)


@pytest.fixture
def app(people: People, migrate_engine: Engine) -> FastAPI:
    add_password(migrate_engine, people.only_a, PASSWORD)
    add_password(migrate_engine, people.both, PASSWORD)
    app = create_app()

    @app.get("/api/probe/boom", tags=["probe"])
    def boom() -> None:
        raise RuntimeError("unexpected")

    return app


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    return new_client(app)


@pytest.fixture
def stranger(migrate_engine: Engine) -> Iterator[uuid.UUID]:
    """A user with a password and no business."""
    user_id = add_user(migrate_engine)
    add_password(migrate_engine, user_id, PASSWORD)
    yield user_id
    with migrate_engine.begin() as conn:
        conn.execute(text("DELETE FROM password_credentials WHERE user_id = :u"), {"u": user_id})
        conn.execute(text("DELETE FROM users WHERE id = :u"), {"u": user_id})


def sign_in(client: TestClient, email: str, password: str = PASSWORD) -> Response:
    return client.post("/api/session", json={"email": email, "password": password})


def test_signing_in_starts_a_session_in_the_business(
    people: People, client: TestClient, app_engine: Engine
) -> None:
    with app_engine.connect() as conn:
        slug = conn.scalar(text("SELECT slug FROM tenants WHERE id = :t"), {"t": people.a})

    response = sign_in(client, email_of(people.only_a))

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "user_id": str(people.only_a),
        "tenant_id": str(people.a),
        "member_id": str(member_id(people.a, people.only_a)),
        "role": "worker",
        "email": email_of(people.only_a),
        "business_name": "a",
        "currency": "EUR",
        "display_name": None,
        "name": "Test Person",
        "locale": None,  # only_a chose none (ZIF-102)
        "slug": slug,
    }
    client.cookies.set(auth.COOKIE, cookie_named(response, auth.COOKIE).value)
    assert client.get("/api/session").json()["business_name"] == "a"


def test_an_unknown_email_and_a_wrong_password_get_the_same_answer(
    people: People, client: TestClient
) -> None:
    unknown = sign_in(client, f"{uuid.uuid4()}@example.com")
    wrong = sign_in(client, email_of(people.only_a), "not-the-password-1")

    for response in (unknown, wrong):
        assert response.status_code == 401
        assert "set-cookie" not in response.headers
    assert unknown.content == wrong.content == b'{"code":"invalid_credentials"}'
    assert {k: v for k, v in unknown.headers.items() if k not in ("date", "x-request-id")} == {
        k: v for k, v in wrong.headers.items() if k not in ("date", "x-request-id")
    }


@pytest.mark.parametrize("who", ["unknown", "no_password"])
def test_an_account_that_can_not_sign_in_is_still_checked_against_the_decoy(
    people: People, client: TestClient, monkeypatch: pytest.MonkeyPatch, who: str
) -> None:
    checked: list[str] = []
    real = passwords._verify_hash

    def spy(stored: str, password: str) -> bool:
        checked.append(stored)
        return real(stored, password)

    monkeypatch.setattr(passwords, "_verify_hash", spy)
    email = f"{uuid.uuid4()}@example.com" if who == "unknown" else email_of(people.only_b)

    response = sign_in(client, email)

    assert (response.status_code, checked) == (401, [passwords.DUMMY])


def test_the_email_is_matched_whatever_its_case_and_spacing(
    people: People, client: TestClient
) -> None:
    assert sign_in(client, f"  {email_of(people.only_a).upper()} ").status_code == 200


@pytest.mark.parametrize(
    "password",
    [
        "  lavender harbour 19  ",  # spaces are part of a password: never stripped
        unicodedata.normalize("NFC", "crème brûlée à la maison"),
    ],
)
def test_a_password_is_matched_exactly_up_to_unicode_composition(
    people: People, app: FastAPI, migrate_engine: Engine, password: str
) -> None:
    with migrate_engine.begin() as conn:
        conn.execute(
            text("UPDATE password_credentials SET hash = :h WHERE user_id = :u"),
            {"h": passwords.hash_password(password), "u": people.only_a},
        )

    # A password manager may send the same accents decomposed (NFD).
    typed = unicodedata.normalize("NFD", password)
    assert sign_in(new_client(app), email_of(people.only_a), typed).status_code == 200
    assert sign_in(new_client(app), email_of(people.only_a), password.strip()).status_code == (
        401 if password != password.strip() else 200
    )


def test_a_member_of_several_businesses_lands_in_the_oldest_membership(
    people: People, stranger: uuid.UUID, client: TestClient, migrate_engine: Engine
) -> None:
    older, newer = uuid.uuid7(), uuid.uuid7()
    for membership_id, tenant_id, role in ((newer, people.a, "owner"), (older, people.b, "worker")):
        # As the migrate role: the app role inserts no membership (ZB-10).
        with migrate_tenant_context(migrate_engine, tenant_id) as conn:
            conn.execute(
                text(
                    "INSERT INTO memberships (id, tenant_id, user_id, role) VALUES (:i, :t, :u, :r)"
                ),
                {"i": membership_id, "t": tenant_id, "u": stranger, "r": role},
            )
    try:
        assert sign_in(client, email_of(stranger)).json()["tenant_id"] == str(people.b)
    finally:
        drop_memberships(migrate_engine, people, stranger)


def sessions_of(migrate_engine: Engine, tenant_id: uuid.UUID, user_id: uuid.UUID) -> int:
    with migrate_tenant_context(migrate_engine, tenant_id) as conn:
        found: int = conn.scalar(
            text("SELECT count(*) FROM sessions WHERE user_id = :u"), {"u": user_id}
        )
    return found


# ZIF-73 F1 FENCE. Wrong impl: the suspension checked in auth.signed_in instead of RESOLVE, so a
# route that depends on auth.resolve directly (services, payments) still answers. G0 guard: the
# session is dormant, not deleted, so lifting the suspension revives the same cookie.
def test_a_suspended_business_s_session_is_dead_until_it_is_lifted(
    people: People, app: FastAPI
) -> None:
    owner = signed_in(app, people.a, people.both)
    assert owner.get("/api/session").status_code == 200  # positive control
    assert owner.get("/api/payments/account").status_code == 200

    elsewhere = signed_in(app, people.b, people.both)  # control: another business is untouched
    suspend(people.a)

    assert owner.get("/api/session").status_code == 401
    assert owner.get("/api/payments/account").status_code == 401
    assert elsewhere.get("/api/session").status_code == 200
    assert elsewhere.get("/api/payments/account").status_code == 200

    suspend(people.a, on=False)  # G0

    assert owner.get("/api/session").status_code == 200
    assert owner.get("/api/payments/account").status_code == 200


# ZIF-73 F2 FENCE. Wrong impl: account_by_email ordering unchanged, so the oldest membership (the
# suspended business) is picked and the person is refused though another business is live.
def test_a_person_with_a_live_business_signs_into_it_past_an_older_suspended_one(
    people: People, stranger: uuid.UUID, client: TestClient, migrate_engine: Engine
) -> None:
    for tenant_id, role in ((people.a, "worker"), (people.b, "worker")):  # a first: the older
        insert_membership(migrate_engine, tenant_id, stranger, role)
    suspend(people.a)
    try:
        response = sign_in(client, email_of(stranger))

        assert response.status_code == 200
        assert response.json()["tenant_id"] == str(people.b)
    finally:
        drop_memberships(migrate_engine, people, stranger)


# ZIF-73 F3 FENCE. Wrong impl: no check at sign-in, so the session row is created and only
# RESOLVE refuses it later.
def test_a_person_whose_only_business_is_suspended_is_refused_and_gets_no_session(
    people: People,
    app: FastAPI,
    stranger: uuid.UUID,
    client: TestClient,
    migrate_engine: Engine,
) -> None:
    insert_membership(migrate_engine, people.a, stranger, "worker")
    assert sign_in(client, email_of(stranger)).status_code == 200  # positive control
    with migrate_tenant_context(migrate_engine, people.a) as conn:
        conn.execute(text("DELETE FROM sessions WHERE user_id = :u"), {"u": stranger})
    suspend(people.a)
    try:
        refused = sign_in(new_client(app), email_of(stranger))

        assert (refused.status_code, refused.json()) == (403, {"code": "business_suspended"})
        assert auth.COOKIE not in refused.cookies
        assert sessions_of(migrate_engine, people.a, stranger) == 0
    finally:
        drop_memberships(migrate_engine, people, stranger)


# ZIF-73 F3b FENCE. Wrong impl: the suspension checked before the password, which tells anyone who
# knows an address that its business is suspended.
def test_a_wrong_password_for_a_suspended_business_is_an_ordinary_401(
    people: People, client: TestClient
) -> None:
    suspend(people.a)

    response = sign_in(client, email_of(people.only_a), "not-the-password-1")

    assert (response.status_code, response.json()) == (401, {"code": "invalid_credentials"})


def insert_membership(
    migrate_engine: Engine, tenant_id: uuid.UUID, user_id: uuid.UUID, role: str, **ids: uuid.UUID
) -> None:
    """As the migrate role: the app role inserts no membership (ZB-10)."""
    removed_at = "now()" if role == "removed" else "NULL"
    with migrate_tenant_context(migrate_engine, tenant_id) as conn:
        conn.execute(
            text(
                "INSERT INTO memberships (id, tenant_id, user_id, role, removed_at) "
                f"VALUES (:i, :t, :u, :r, {removed_at})"
            ),
            {"i": ids.get("id", uuid.uuid7()), "t": tenant_id, "u": user_id, "r": role},
        )


def drop_memberships(migrate_engine: Engine, people: People, user_id: uuid.UUID) -> None:
    """As the migrate role: the app role has no DELETE on memberships (ZB-10)."""
    for tenant_id in (people.a, people.b):
        with migrate_tenant_context(migrate_engine, tenant_id) as conn:
            conn.execute(text("DELETE FROM memberships WHERE user_id = :u"), {"u": user_id})


# 16: the oldest ACTIVE membership, not the oldest.
def test_a_removed_oldest_membership_lands_in_the_oldest_active_one(
    people: People, stranger: uuid.UUID, client: TestClient, migrate_engine: Engine
) -> None:
    older, newer = uuid.uuid7(), uuid.uuid7()
    insert_membership(migrate_engine, people.b, stranger, "removed", id=older)
    insert_membership(migrate_engine, people.a, stranger, "worker", id=newer)
    try:
        response = sign_in(client, email_of(stranger))
        assert response.status_code == 200
        assert response.json()["tenant_id"] == str(people.a)
    finally:
        drop_memberships(migrate_engine, people, stranger)


# 17
def test_only_removed_memberships_is_no_tenant(
    people: People, stranger: uuid.UUID, client: TestClient, migrate_engine: Engine
) -> None:
    insert_membership(migrate_engine, people.a, stranger, "removed")
    try:
        response = sign_in(client, email_of(stranger))
        assert (response.status_code, response.json()) == (403, {"code": "no_tenant"})
    finally:
        drop_memberships(migrate_engine, people, stranger)


# 18: the sign-in waits for the removal, then finds no live membership.
def test_a_sign_in_racing_a_removal_is_no_tenant_and_starts_no_session(
    people: People, app: FastAPI, app_engine: Engine
) -> None:
    results: list[object] = []

    def sign() -> None:
        try:
            results.append(sign_in(new_client(app), email_of(people.only_a)))
        except Exception as error:  # would be a bug, not the expected outcome
            results.append(error)

    with app_engine.begin() as holder:
        holder.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(people.a)})
        holder.execute(
            text("SELECT FROM memberships WHERE user_id = :u FOR UPDATE"), {"u": people.only_a}
        )
        thread = threading.Thread(target=sign)
        thread.start()
        wait_until_blocked(app_engine, 1)
        holder.execute(
            text("DELETE FROM sessions WHERE tenant_id = :t AND user_id = :u"),
            {"t": people.a, "u": people.only_a},
        )
        holder.execute(
            text("UPDATE memberships SET role = 'removed', removed_at = now() WHERE user_id = :u"),
            {"u": people.only_a},
        )
    thread.join(timeout=10)
    assert not thread.is_alive()

    assert len(results) == 1
    response = results[0]
    assert isinstance(response, Response)
    assert (response.status_code, response.json()) == (403, {"code": "no_tenant"})
    with app_engine.connect() as conn:
        count = conn.scalar(
            text("SELECT count(*) FROM sessions WHERE tenant_id = :t AND user_id = :u"),
            {"t": people.a, "u": people.only_a},
        )
    assert count == 0


def test_without_a_business_a_correct_password_is_the_only_way_to_learn_it(
    stranger: uuid.UUID, client: TestClient
) -> None:
    assert sign_in(client, email_of(stranger), "not-the-password-1").status_code == 401
    response = sign_in(client, email_of(stranger))
    assert (response.status_code, response.json()) == (403, {"code": "no_tenant"})


def account_sessions_of(migrate_engine: Engine, user_id: uuid.UUID) -> int:
    with migrate_engine.connect() as conn:
        count: int = conn.scalar(
            text("SELECT count(*) FROM account_sessions WHERE user_id = :u"), {"u": user_id}
        )
    return count


# fence (ZIF-251): the admin check asks start_account_session, which starts a session for anyone
# else. Kills a check that commits: a refused sign-in would leave an account session behind.
def test_a_refused_sign_in_without_a_business_leaves_no_account_session(
    stranger: uuid.UUID, client: TestClient, migrate_engine: Engine
) -> None:
    assert sign_in(client, email_of(stranger)).json() == {"code": "no_tenant"}

    assert account_sessions_of(migrate_engine, stranger) == 0


def make_admin(migrate_engine: Engine, user_id: uuid.UUID) -> None:
    """Goes with the user (ON DELETE CASCADE)."""
    with migrate_engine.begin() as conn:
        conn.execute(text("INSERT INTO platform_admins (user_id) VALUES (:u)"), {"u": user_id})


# fence (ZIF-251): kills the removed-member answer for a platform admin with no business, telling
# who is an admin before the password is right, and starting a session of any kind for them.
def test_a_platform_admin_without_a_business_is_sent_to_the_admin_sign_in(
    stranger: uuid.UUID, client: TestClient, migrate_engine: Engine
) -> None:
    make_admin(migrate_engine, stranger)

    wrong = sign_in(client, email_of(stranger), "not-the-password-1")
    right = sign_in(client, email_of(stranger))

    assert (wrong.status_code, wrong.json()) == (401, {"code": "invalid_credentials"})
    assert (right.status_code, right.json()) == (403, {"code": "use_admin_sign_in"})
    assert not client.cookies
    assert account_sessions_of(migrate_engine, stranger) == 0


# fence (ZIF-251): a password reset while it was being checked is no longer the right one. Kills
# answering by user id alone, which would tell the old password's holder that this is an admin.
@pytest.mark.parametrize("is_admin", [True, False])
def test_without_a_business_a_password_reset_meanwhile_is_a_401(
    stranger: uuid.UUID,
    client: TestClient,
    migrate_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    is_admin: bool,
) -> None:
    if is_admin:
        make_admin(migrate_engine, stranger)
    verify, reset_to = passwords.verify, passwords.hash_password("another-password-1")

    def verify_then_reset(stored: str | None, password: str) -> bool:
        matched = verify(stored, password)
        with migrate_engine.begin() as conn:
            conn.execute(
                text("UPDATE password_credentials SET hash = :h WHERE user_id = :u"),
                {"h": reset_to, "u": stranger},
            )
        return matched

    monkeypatch.setattr(passwords, "verify", verify_then_reset)

    response = sign_in(client, email_of(stranger))

    assert (response.status_code, response.json()) == (401, {"code": "invalid_credentials"})


def test_signing_in_replaces_the_session_the_browser_already_had(
    people: People, client: TestClient, app_engine: Engine
) -> None:
    with tenant_context(people.b) as session:
        planted = auth.create(session, people.only_b, ip=None, user_agent=None)
    with tenant_context(people.b) as session:
        other_device = auth.create(session, people.both, ip=None, user_agent=None)
    client.cookies.set(auth.COOKIE, planted)

    assert sign_in(client, email_of(people.both)).status_code == 200

    with app_engine.connect() as conn:
        remaining = set(
            conn.scalars(
                text("SELECT id_hash FROM sessions WHERE id_hash = ANY(:h)"),
                {"h": [auth.hash_token(planted), auth.hash_token(other_device)]},
            )
        )
    assert remaining == {auth.hash_token(other_device)}


def test_failures_from_other_addresses_do_not_lock_out_a_correct_sign_in(
    people: People, app: FastAPI
) -> None:
    email = email_of(people.only_a)
    attacker = new_client(app, "198.51.100.7")
    assert [sign_in(attacker, email, "wrong-password!").status_code for _ in range(11)][-1] == 429
    assert sign_in(new_client(app, "203.0.113.9"), email).status_code == 200


def test_an_address_over_its_limit_does_not_charge_other_emails(
    people: People, app: FastAPI
) -> None:
    attacker = new_client(app, "198.51.100.8")
    for _ in range(51):
        sign_in(attacker, fresh_email(), "wrong-password!")
    refused = [
        sign_in(attacker, email_of(people.only_a), "wrong-password!").status_code for _ in range(20)
    ]
    assert refused == [429] * 20
    assert sign_in(new_client(app, "203.0.113.10"), email_of(people.only_a)).status_code == 200


def test_another_v6_64_in_the_same_48_can_still_sign_in(people: People, app: FastAPI) -> None:
    # The address limit is per /48, the per-account one per /64: one /64 using up its attempts on
    # an account leaves the rest of its /48 free to sign in to it.
    email = email_of(people.only_a)
    network = f"2001:db8:{secrets.randbelow(65535) + 1:x}"
    first = new_client(app, f"{network}:1::1")
    assert [sign_in(first, email, "wrong-password!").status_code for _ in range(11)][-1] == 429
    assert sign_in(new_client(app, f"{network}:2::1"), email).status_code == 200


def test_many_failures_on_one_email_ask_for_a_challenge(people: People, app: FastAPI) -> None:
    email = email_of(people.only_a)
    for n in range(20):
        sign_in(new_client(app, f"198.51.100.{n + 20}"), email, "wrong-password!")
    blocked = sign_in(new_client(app, "203.0.113.11"), email)
    assert (blocked.status_code, blocked.json()) == (429, {"code": "challenge_required"})
    solved = new_client(app, "203.0.113.11").post(
        "/api/session", json={"email": email, "password": PASSWORD, "turnstile_token": "t"}
    )
    assert solved.status_code == 200  # ZIF_TURNSTILE_DISABLED in tests: verify() passes


def test_a_refused_challenge_keeps_out_even_the_right_password(
    people: People, app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    email = email_of(people.only_a)
    for _ in range(20):
        sign_in(new_client(app), email, "wrong-password!")
    monkeypatch.setattr(turnstile, "verify", lambda token, ip, action: False)

    refused = new_client(app).post(
        "/api/session", json={"email": email, "password": PASSWORD, "turnstile_token": "t"}
    )

    assert (refused.status_code, refused.json()) == (429, {"code": "challenge_required"})


def test_a_token_is_only_checked_once_failures_reach_the_challenge(
    people: People, app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Below the threshold a token is never sent to Cloudflare, which would spend it.
    calls: list[tuple[str | None, str | None, str]] = []

    def spy(token: str | None, ip: str | None, *, action: str) -> bool:
        calls.append((token, ip, action))
        return True

    monkeypatch.setattr(turnstile, "verify", spy)
    email = email_of(people.only_a)
    for _ in range(auth.FAILURES_BEFORE_CHALLENGE):
        wrong = new_client(app).post(
            "/api/session",
            json={"email": email, "password": "wrong-password!", "turnstile_token": "t"},
        )
        assert wrong.status_code == 401
    assert calls == []

    address = fresh_address()
    solved = new_client(app, address).post(
        "/api/session", json={"email": email, "password": PASSWORD, "turnstile_token": "t"}
    )

    assert solved.status_code == 200
    assert calls == [("t", address, "sign_in")]


def test_attempts_from_one_address_are_limited_across_emails(
    people: People, client: TestClient
) -> None:
    # Successful sign-ins count as attempts too.
    successes = [sign_in(client, email_of(people.only_a)).status_code for _ in range(5)]
    failures = [sign_in(client, f"{uuid.uuid4()}@example.com").status_code for _ in range(46)]

    assert successes + failures == [200] * 5 + [401] * 45 + [429]


def test_a_malformed_request_gets_a_code_not_a_description(client: TestClient) -> None:
    for body in ({"email": "ana@studioana.nl"}, {"email": "not-an-email", "password": PASSWORD}):
        response = client.post("/api/session", json=body)
        assert (response.status_code, response.json()) == (422, {"code": "invalid_request"})


def test_an_overlong_password_is_refused_before_any_hashing(
    people: People, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    checked: list[str] = []

    def spy(stored: str, password: str) -> bool:
        checked.append(stored)
        return False

    monkeypatch.setattr(passwords, "_verify_hash", spy)

    response = sign_in(client, email_of(people.only_a), "x" * 257)

    assert (response.status_code, response.json(), checked) == (
        422,
        {"code": "invalid_request"},
        [],
    )


@pytest.mark.parametrize(
    ("email", "usable"),
    [
        ("a\x00@example.com", False),
        ("x<a@evil.example>", False),
        ("a@localhost", False),
        ("a" * 250 + "@x.nl", False),  # 255 characters
        ("{unique}" + "a" * 217 + "@x.nl", True),  # 254 characters
        ("{unique}@café.example", True),  # an internationalised domain
    ],
)
def test_emails_are_accepted_or_refused_by_their_shape(
    client: TestClient, email: str, usable: bool
) -> None:
    # Accepted addresses are looked up, so each run needs its own: the per-email limit remembers.
    response = sign_in(client, email.replace("{unique}", uuid.uuid4().hex))

    # A usable email is looked up (and not found); an unusable one never gets that far.
    assert response.status_code == (401 if usable else 422)


def test_every_answer_keeps_the_page_address_to_itself(client: TestClient) -> None:
    responses = [
        client.get("/api/healthz"),
        sign_in(client, f"{uuid.uuid4()}@example.com"),
        client.post("/api/session", content="x", headers={"content-type": "text/plain"}),
        client.get("/api/probe/boom"),
    ]

    assert [r.status_code for r in responses] == [200, 401, 415, 500]
    assert all(r.headers.get("referrer-policy") == "no-referrer" for r in responses)


@pytest.mark.parametrize(
    "statement",
    [
        "DELETE FROM memberships WHERE user_id = :u",
        "UPDATE memberships SET role = 'removed', removed_at = now() WHERE user_id = :u",
    ],
    ids=["deleted", "ended"],
)
def test_a_session_whose_membership_just_went_is_refused_not_an_error(
    people: People, migrate_engine: Engine, statement: str
) -> None:
    # The membership is removed after the cookie was checked but before the answer is built. A
    # deletion comes only from an operator: the app role has no DELETE on memberships (ZB-10).
    deleting = statement.startswith("DELETE")
    if deleting:
        with migrate_tenant_context(migrate_engine, people.a) as conn:
            conn.execute(text(statement), {"u": people.only_a})
    with tenant_context(people.a) as session:
        if not deleting:
            session.execute(text(statement), {"u": people.only_a})
        with pytest.raises(ApiError) as error:
            auth.describe(session, people.only_a)
    assert (error.value.status_code, error.value.code) == (401, "unauthenticated")


def test_a_rush_of_sign_ins_is_turned_away_without_stalling_the_api(
    people: People, app: FastAPI, app_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = passwords._verify_hash
    hashing = threading.Semaphore(0)
    release = threading.Event()
    held: list[bool] = []
    waits: list[bool] = []
    slots = passwords._slots
    take = slots.acquire

    # Holds its slot until the test lets go, so the rush and the reader below find the house full
    # however slowly the machine runs. False: it gave up waiting, so the reader or the rush took
    # that long.
    def hold(stored: str, password: str) -> bool:
        hashing.release()
        held.append(release.wait(timeout=30))
        release.set()  # one that gave up lets the rest through: a stall fails in 30s, not 48 x 30s
        return real(stored, password)

    # "At once" is the property, so the real slots record whether anyone asked to wait.
    def acquire(blocking: bool = True, timeout: float | None = None) -> bool:
        waits.append(blocking)
        return take(blocking, timeout)

    monkeypatch.setattr(passwords, "_verify_hash", hold)
    monkeypatch.setattr(slots, "acquire", acquire)
    with tenant_context(people.a) as session:
        token = auth.create(session, people.only_a, ip=None, user_agent=None)
    statuses: list[int] = []
    lock = threading.Lock()
    start = threading.Barrier(48)
    turned_away = threading.Event()

    # One client for everything, so every request shares the same event loop and thread pool,
    # as they do in one server process. Behind a trusted proxy, each from its own address: one
    # address's rush is turned away earlier, by the limiter's per-address cap (ZIF-264).
    proxy = fresh_address()
    monkeypatch.setenv("ZIF_TRUSTED_PROXIES", proxy)
    try:
        with new_client(create_app(), proxy) as shared:
            SessionLocal.configure(bind=app_engine)  # the lifespan bound its own engine

            def attempt() -> None:
                start.wait()
                response = shared.post(
                    "/api/session",
                    json={"email": f"{uuid.uuid4()}@example.com", "password": PASSWORD},
                    headers={"x-forwarded-for": fresh_address()},
                )
                with lock:
                    statuses.append(response.status_code)
                    if len(statuses) == 44:
                        turned_away.set()

            threads = [threading.Thread(target=attempt) for _ in range(48)]
            for thread in threads:
                thread.start()
            assert all(hashing.acquire(timeout=30) for _ in range(4))  # four hold the four slots
            # A header, not the client's cookie jar, which the sign-ins would rotate away.
            reader = shared.get("/api/session", headers={"cookie": f"{auth.COOKIE}={token}"})
            assert turned_away.wait(timeout=30)  # the other 44 have answered, however late
            release.set()
            for thread in threads:
                thread.join()
    finally:
        SessionLocal.configure(bind=app_engine)  # the lifespan unbound it on the way out

    # Answered while all four hashes were still running: none of them gave up waiting for it.
    assert reader.status_code == 200 and held == [True] * 4
    assert (statuses.count(503), statuses.count(401)) == (44, 4)
    assert waits == [False] * 48 and slots._value == 4  # nobody waited, and every slot came back


def test_a_flood_from_one_address_holds_two_connections_and_leaves_others_alone(
    people: People, app: FastAPI, app_engine: Engine
) -> None:
    flooder = fresh_address()
    gate = limits.ip_key("sign_in", flooder, v6_prefix=limits.AUTH_V6_PREFIX)
    limits.hit({gate: 50}, auth.SIGN_IN_WINDOW)  # the row, so the holder below can lock it
    answers: list[Response] = []

    def attempt() -> None:
        answers.append(sign_in(new_client(app, flooder), fresh_email(), "wrong-password!"))

    with app_engine.begin() as holder:
        holder.execute(text("SELECT FROM rate_limits WHERE key = :k FOR UPDATE"), {"k": gate})
        threads = [threading.Thread(target=attempt) for _ in range(6)]
        for thread in threads:
            thread.start()
        wait_until_blocked(app_engine, 2)
        for _ in range(100):  # the other four are answered without waiting for the lock
            if len(answers) == 4:
                break
            time.sleep(0.05)
        with app_engine.connect() as conn:
            blocked = conn.scalar(
                text(
                    "SELECT count(DISTINCT l.pid) FROM pg_locks l "
                    "JOIN pg_stat_activity a ON a.pid = l.pid "
                    "WHERE NOT l.granted AND a.datname = current_database()"
                )
            )
        assert blocked == 2
        assert [(a.status_code, a.json()) for a in answers] == [(429, {"code": "rate_limited"})] * 4
        # Another address signs in while the flood still holds its two.
        assert sign_in(new_client(app, fresh_address()), email_of(people.only_a)).status_code == 200
    for thread in threads:
        thread.join(timeout=10)

    assert [a.status_code for a in answers[4:]] == [401, 401]
    assert limits._in_flight == {}


def test_the_decoy_hash_costs_what_a_real_one_does() -> None:
    assert passwords.DUMMY.split("$")[3] == passwords.hash_password("anything").split("$")[3]
