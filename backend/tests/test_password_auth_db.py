"""The database side of password sign-in, sign-up and reset: tables the app role can't touch, and
SECURITY DEFINER functions that are its only way in."""

import hashlib
import secrets
import threading
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import pytest
from psycopg.errors import InsufficientPrivilege
from sqlalchemy import Engine, text
from sqlalchemy.exc import ProgrammingError

from app import auth, passwords
from app.db import tenant_context
from tests.conftest import (
    EXPIRE,
    People,
    add_user,
    delete_memberships,
    delete_payment_accounts,
    delete_services,
    engine_as_worker,
    fresh_email,
    issue_link,
    migrate_tenant_context,
    wait_until_blocked,
)


@dataclass(frozen=True)
class Created:
    outcome: str
    tenant_id: uuid.UUID
    user_id: uuid.UUID


HASH = "$argon2id$v=19$m=19456,t=2,p=1$c2FsdHNhbHQ$aGFzaGhhc2hoYXNoaGFzaA"
NEW_HASH = "$argon2id$v=19$m=19456,t=2,p=1$bmV3c2FsdA$bmV3aGFzaG5ld2hhc2g"

VIOLATIONS = text("""
SELECT p.proname FROM pg_proc p
WHERE p.pronamespace = 'public'::regnamespace AND p.prosecdef
  AND (NOT coalesce('search_path=pg_catalog, public, pg_temp' = ANY (p.proconfig), false)
       OR has_function_privilege('public', p.oid, 'EXECUTE'))
ORDER BY 1
""")


def issue(app_engine: Engine, purpose: str, email: str, locale: str = "en") -> bytes | None:
    """A request plus its email job: a pending row (the app role's), then a minted token (the
    worker role's, the only one that mints, ZB-08). None if not minted."""
    token = secrets.token_bytes(32)
    with app_engine.begin() as conn:
        token_id = conn.scalar(
            text("SELECT start_email_token(:p, :e, :l)"), {"p": purpose, "e": email, "l": locale}
        )
    with engine_as_worker(app_engine.url) as worker, worker.begin() as conn:
        minted = conn.execute(
            text("SELECT * FROM mint_email_token(:id, :h)"), {"id": token_id, "h": digest(token)}
        ).first()
    return token if minted else None


def digest(token: bytes) -> bytes:
    return hashlib.sha256(token).digest()


def email_of(user_id: uuid.UUID) -> str:
    return f"{user_id}@example.com"


@pytest.fixture
def created(migrate_engine: Engine, bound: None) -> Iterator[list[Created]]:
    """Accounts complete_sign_up creates in a test; removed afterwards by id."""
    accounts: list[Created] = []
    yield accounts
    with migrate_engine.begin() as conn:
        ids = {"users": [a.user_id for a in accounts], "tenants": [a.tenant_id for a in accounts]}
        delete_memberships(conn, ids["tenants"])  # the app role has no DELETE on them (ZB-10)
        conn.execute(text("DELETE FROM password_credentials WHERE user_id = ANY(:users)"), ids)
        conn.execute(text("DELETE FROM users WHERE id = ANY(:users)"), ids)
        delete_services(conn, ids["tenants"])
        delete_payment_accounts(conn, ids["tenants"])
        conn.execute(text("DELETE FROM tenants WHERE id = ANY(:tenants)"), ids)


@pytest.mark.parametrize("table", ["password_credentials", "email_tokens"])
@pytest.mark.parametrize(
    "statement", ["SELECT * FROM {}", "INSERT INTO {} DEFAULT VALUES", "DELETE FROM {}"]
)
def test_the_app_role_cannot_touch_credentials_or_tokens(
    app_engine: Engine, table: str, statement: str
) -> None:
    with pytest.raises(ProgrammingError) as error, app_engine.begin() as conn:
        conn.execute(text(statement.format(table)))
    assert isinstance(error.value.orig, InsufficientPrivilege)


def test_the_app_role_cannot_create_objects_in_the_public_schema(app_engine: Engine) -> None:
    # Pinned search paths only help while nobody but ziftbook_migrate can add functions there.
    with app_engine.connect() as conn:
        assert conn.scalar(text("SELECT has_schema_privilege('public', 'CREATE')")) is False


def test_definer_functions_pin_their_search_path_and_are_not_public(
    migrate_engine: Engine,
) -> None:
    with migrate_engine.connect() as conn:
        assert list(conn.scalars(VIOLATIONS)) == []


def test_the_definer_check_catches_unsafe_functions(migrate_engine: Engine) -> None:
    # Created and rolled back in one transaction, so a killed run leaves nothing behind.
    with migrate_engine.connect() as conn, conn.begin() as transaction:
        conn.execute(
            text("""
            CREATE FUNCTION broken_no_path() RETURNS int LANGUAGE sql SECURITY DEFINER
              AS 'SELECT 1';
            REVOKE EXECUTE ON FUNCTION broken_no_path() FROM PUBLIC;
            -- Without pg_temp last, a caller's temp table shadows the real one.
            CREATE FUNCTION broken_temp_first() RETURNS int LANGUAGE sql SECURITY DEFINER
              SET search_path = public AS 'SELECT 1';
            REVOKE EXECUTE ON FUNCTION broken_temp_first() FROM PUBLIC;
            CREATE FUNCTION broken_public() RETURNS int LANGUAGE sql SECURITY DEFINER
              SET search_path = pg_catalog, public, pg_temp AS 'SELECT 1';
            -- Not executable by PUBLIC by default since 0048 (ZB-10): granted, as a migration can.
            GRANT EXECUTE ON FUNCTION broken_public() TO PUBLIC;
            """)
        )
        found = list(conn.scalars(VIOLATIONS))
        transaction.rollback()
    assert found == ["broken_no_path", "broken_public", "broken_temp_first"]


def test_sign_in_lookup_finds_the_oldest_membership_without_a_tenant(
    people: People, app_engine: Engine, migrate_engine: Engine
) -> None:
    # The b membership has the older id, but the a row (owner) is written first: neither row order,
    # tenant order nor role order gives b.
    user_id = add_user(migrate_engine)
    older, newer = uuid.uuid7(), uuid.uuid7()
    for membership_id, tenant_id, role in ((newer, people.a, "owner"), (older, people.b, "worker")):
        # As the migrate role: the app role inserts no membership (ZB-10).
        with migrate_tenant_context(migrate_engine, tenant_id) as conn:
            conn.execute(
                text(
                    "INSERT INTO memberships (id, tenant_id, user_id, role) VALUES (:i, :t, :u, :r)"
                ),
                {"i": membership_id, "t": tenant_id, "u": user_id, "r": role},
            )
    try:
        with app_engine.connect() as conn:
            row = conn.execute(
                text("SELECT * FROM account_by_email(:e)"), {"e": email_of(user_id)}
            ).one()
            unknown = conn.execute(
                text("SELECT * FROM account_by_email('nobody@example.com')")
            ).all()
        assert (row.user_id, row.password_hash, row.tenant_id) == (user_id, None, people.b)
        assert unknown == []
    finally:
        # As the migrate role: the app role has no DELETE on memberships (ZB-10).
        for tenant_id in (people.a, people.b):
            with migrate_tenant_context(migrate_engine, tenant_id) as conn:
                conn.execute(text("DELETE FROM memberships WHERE user_id = :u"), {"u": user_id})
        with migrate_engine.begin() as conn:
            conn.execute(text("DELETE FROM users WHERE id = :u"), {"u": user_id})


def test_sign_in_lookup_leaves_the_callers_settings_as_they_were(people: People) -> None:
    with tenant_context(people.b) as session:
        session.execute(text("SELECT * FROM account_by_email(:e)"), {"e": email_of(people.both)})
        assert session.scalar(text("SELECT current_setting('app.tenant_id')")) == str(people.b)
        assert session.scalar(text("SELECT current_setting('app.sign_in', true)")) != "on"


def test_data_migrations_still_see_one_tenants_memberships(
    people: People, migrate_engine: Engine
) -> None:
    with migrate_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(people.a)})
        tenants = set(conn.scalars(text("SELECT tenant_id FROM memberships")))
    assert tenants == {people.a}


def test_the_app_role_gains_nothing_by_setting_sign_in(people: People) -> None:
    with tenant_context(people.a) as session:
        session.execute(text("SELECT set_config('app.sign_in', 'on', true)"))
        tenants = set(session.scalars(text("SELECT tenant_id FROM memberships")))
    assert tenants == {people.a}


def complete_sign_up(
    engine: Engine, token: bytes, email: str, country: str = "PT", currency: str = "BRL"
) -> Created:
    with engine.begin() as conn:
        row = conn.execute(
            text("SELECT * FROM complete_sign_up(:h, :p, :n, :c, :cur, :name)"),
            {
                "h": digest(token),
                "p": HASH,
                "n": f"Studio {email}",
                "c": country,
                "cur": currency,
                "name": "Ana Silva",
            },
        ).one()
    return Created(*row)


def test_completing_sign_up_creates_the_business_once(
    app_engine: Engine, migrate_engine: Engine, created: list[Created]
) -> None:
    email = f"{uuid.uuid4()}@example.com"
    token = issue(app_engine, "sign_up", email, "pt")
    assert token is not None

    account = complete_sign_up(app_engine, token, email)
    created.append(account)
    assert account.outcome == "created"
    assert complete_sign_up(app_engine, token, email).outcome == "invalid_token"

    with migrate_engine.connect() as conn:
        user = conn.execute(
            text("""
            SELECT u.email, u.locale, c.hash, t.name FROM users u
            JOIN password_credentials c ON c.user_id = u.id, tenants t
            WHERE u.id = :u AND t.id = :t
            """),
            {"u": account.user_id, "t": account.tenant_id},
        ).one()
    with tenant_context(account.tenant_id) as session:
        membership = session.execute(text("SELECT user_id, role FROM memberships")).one()
        settings_rows = session.scalar(text("SELECT count(*) FROM settings"))
    assert tuple(user) == (email, "pt", HASH, f"Studio {email}")
    assert tuple(membership) == (account.user_id, "owner")
    with migrate_engine.connect() as conn:
        business = conn.execute(
            text("SELECT country, currency FROM tenants WHERE id = :t"), {"t": account.tenant_id}
        ).one()
    # complete_sign_up writes the country and currency it is given (not the column defaults
    # NL/EUR); it never touches settings.
    assert (business.country, business.currency) == ("PT", "BRL")
    assert settings_rows == 0


def test_an_expired_sign_up_link_creates_nothing(
    app_engine: Engine, migrate_engine: Engine
) -> None:
    email = f"{uuid.uuid4()}@example.com"
    token = issue(app_engine, "sign_up", email)
    assert token is not None
    with migrate_engine.begin() as conn:
        conn.execute(text(EXPIRE), {"h": digest(token)})

    assert complete_sign_up(app_engine, token, email).outcome == "invalid_token"


def test_completing_sign_up_for_an_email_registered_since_changes_nothing(
    people: People, app_engine: Engine, migrate_engine: Engine
) -> None:
    # The link went out while the email was free; an account with it appeared before it was used.
    email = f"{uuid.uuid4()}@example.com"
    token = issue(app_engine, "sign_up", email)
    assert token is not None
    user_id = add_user(migrate_engine, email)
    with migrate_engine.connect() as conn:
        tenants_before = conn.scalar(text("SELECT count(*) FROM tenants"))

    try:
        assert complete_sign_up(app_engine, token, email).outcome == "already_registered"
        with migrate_engine.connect() as conn:
            assert conn.scalar(text("SELECT count(*) FROM tenants")) == tenants_before
            assert (
                conn.scalar(
                    text("SELECT count(*) FROM password_credentials WHERE user_id = :u"),
                    {"u": user_id},
                )
                == 0
            )
    finally:
        with migrate_engine.begin() as conn:
            conn.execute(text("DELETE FROM users WHERE id = :u"), {"u": user_id})


def test_two_links_for_one_email_completed_together_create_one_account(
    app_engine: Engine, migrate_engine: Engine, created: list[Created]
) -> None:
    email = f"{uuid.uuid4()}@example.com"
    first, second = issue(app_engine, "sign_up", email), issue(app_engine, "sign_up", email)
    assert first is not None and second is not None
    outcomes: dict[str, Created] = {}

    def complete_second() -> None:
        outcomes["second"] = complete_sign_up(app_engine, second, email)

    with app_engine.begin() as conn:
        outcomes["first"] = Created(
            *conn.execute(
                text("SELECT * FROM complete_sign_up(:h, :p, :n, :c, :cur, :name)"),
                {
                    "h": digest(first),
                    "p": HASH,
                    "n": f"Studio {email}",
                    "c": "NL",
                    "cur": "EUR",
                    "name": "Ana Silva",
                },
            ).one()
        )
        # The second completion must be waiting on the first's uncommitted user row. The helper is
        # what proves it (ZIF-309): replacing the ON CONFLICT insert in create_business_owner with
        # check-then-insert goes red only with it. As a bare return, the second can arrive after
        # the commit and see the user.
        thread = threading.Thread(target=complete_second)
        thread.start()
        wait_until_blocked(migrate_engine, 1)
    thread.join(timeout=10)
    created.append(outcomes["first"])

    assert (outcomes["first"].outcome, outcomes["second"].outcome) == (
        "created",
        "already_registered",
    )
    with migrate_engine.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM users WHERE email = :e"), {"e": email}) == 1


def test_completing_sign_up_leaves_the_callers_tenant_as_it_was(
    people: People, app_engine: Engine, created: list[Created]
) -> None:
    email = f"{uuid.uuid4()}@example.com"
    token = issue(app_engine, "sign_up", email)
    assert token is not None

    with tenant_context(people.a) as session:
        row = session.execute(
            text("SELECT * FROM complete_sign_up(:h, :p, :n, :c, :cur, :name)"),
            {
                "h": digest(token),
                "p": HASH,
                "n": f"Studio {email}",
                "c": "NL",
                "cur": "EUR",
                "name": "Ana Silva",
            },
        ).one()
        assert session.scalar(text("SELECT current_setting('app.tenant_id')")) == str(people.a)
    created.append(Created(*row))


def test_a_token_only_works_for_its_own_purpose(people: People, app_engine: Engine) -> None:
    reset = issue(app_engine, "password_reset", email_of(people.only_a))
    sign_up = issue(app_engine, "sign_up", f"{uuid.uuid4()}@example.com")
    assert reset is not None and sign_up is not None

    assert complete_sign_up(app_engine, reset, "x@example.com").outcome == "invalid_token"
    with app_engine.begin() as conn:
        assert (
            conn.scalar(
                text("SELECT complete_password_reset(:h, :p)"),
                {"h": digest(sign_up), "p": NEW_HASH},
            )
            is False
        )


def test_two_reset_links_used_at_the_same_moment_do_not_deadlock(
    people: People, app_engine: Engine, migrate_engine: Engine
) -> None:
    links = [issue(app_engine, "password_reset", email_of(people.only_b)) for _ in range(2)]
    assert None not in links
    with migrate_engine.begin() as conn:
        conn.execute(
            text("INSERT INTO password_credentials VALUES (:u, :h)"),
            {"u": people.only_b, "h": HASH},
        )
    results: list[object] = []

    def use(link: bytes) -> None:
        try:
            with app_engine.begin() as conn:
                results.append(
                    conn.scalar(
                        text("SELECT complete_password_reset(:h, :p)"),
                        {"h": digest(link), "p": NEW_HASH},
                    )
                )
        except Exception as error:  # a deadlock lands here
            results.append(error)

    # Hold the password row so both completions take their own link, then queue on the row: once
    # it's released, each also tries to delete the other's still-locked link. The outcome decides
    # this one (ZIF-309): dropping SKIP LOCKED from reset_password deadlocks and goes red with the
    # helper and with the helper as a bare return.
    with migrate_engine.begin() as gate:
        gate.execute(
            text("SELECT FROM password_credentials WHERE user_id = :u FOR UPDATE"),
            {"u": people.only_b},
        )
        threads = [threading.Thread(target=use, args=(link,)) for link in links]
        for thread in threads:
            thread.start()
        wait_until_blocked(migrate_engine, 2)
    for thread in threads:
        thread.join(timeout=10)

    assert results == [True, True]


@pytest.mark.parametrize("function", ["reset_password", "complete_password_reset"])
def test_a_password_reset_ends_every_session_and_every_other_reset_link(
    people: People, app_engine: Engine, migrate_engine: Engine, function: str
) -> None:
    sessions = {}
    for tenant_id, user_id in (
        (people.a, people.both),
        (people.b, people.both),
        (people.a, people.only_a),
    ):
        with tenant_context(tenant_id) as session:
            sessions[(tenant_id, user_id)] = auth.create(session, user_id, ip=None, user_agent=None)
    used = issue(app_engine, "password_reset", email_of(people.both))
    other = issue(app_engine, "password_reset", email_of(people.both))
    assert used is not None and other is not None
    with migrate_engine.begin() as conn:  # an existing password: the reset has to replace it
        conn.execute(
            text("INSERT INTO password_credentials VALUES (:u, :h)"), {"u": people.both, "h": HASH}
        )

    with app_engine.begin() as conn:
        done = conn.scalar(text(f"SELECT {function}(:h, :p)"), {"h": digest(used), "p": NEW_HASH})
        again = conn.scalar(text(f"SELECT {function}(:h, :p)"), {"h": digest(other), "p": HASH})

    # reset_password says whose password changed; the older name, kept for running apps, only
    # whether one did.
    expected = (people.both, None) if function == "reset_password" else (True, False)
    assert (done, again) == expected
    with migrate_engine.begin() as conn:
        assert (
            conn.scalar(
                text("SELECT hash FROM password_credentials WHERE user_id = :u"), {"u": people.both}
            )
            == NEW_HASH
        )
        remaining = set(
            conn.scalars(
                text("SELECT user_id FROM sessions WHERE user_id = ANY(:u)"),
                {"u": [people.both, people.only_a]},
            )
        )
        assert remaining == {people.only_a}


def test_starting_a_request_purges_expired_ones(app_engine: Engine, migrate_engine: Engine) -> None:
    expired = f"{uuid.uuid4()}@example.com"
    with migrate_engine.begin() as conn:
        conn.execute(
            text("""
            INSERT INTO email_tokens (purpose, email, locale, expires_at)
            VALUES ('sign_up', :e, 'en', now() - interval '1 second')
            """),
            {"e": expired},
        )

    issue(app_engine, "sign_up", f"{uuid.uuid4()}@example.com")

    with migrate_engine.connect() as conn:
        assert (
            conn.scalar(text("SELECT count(*) FROM email_tokens WHERE email = :e"), {"e": expired})
            == 0
        )


def test_minting_sets_the_lifetime_and_skips_resets_for_unknown_emails(
    people: People, app_engine: Engine, migrate_engine: Engine
) -> None:
    lifetimes = {}
    for purpose, email in (
        ("sign_up", f"{uuid.uuid4()}@example.com"),
        ("password_reset", email_of(people.only_a)),
    ):
        token = issue(app_engine, purpose, email)
        assert token is not None
        with migrate_engine.connect() as conn:
            lifetimes[purpose] = conn.scalar(
                text("SELECT expires_at - now() FROM email_tokens WHERE token_hash = :h"),
                {"h": digest(token)},
            )
    assert timedelta(hours=23, minutes=59) < lifetimes["sign_up"] <= timedelta(hours=24)
    assert timedelta(minutes=14) < lifetimes["password_reset"] <= timedelta(minutes=15)

    unknown = f"{uuid.uuid4()}@example.com"
    assert issue(app_engine, "password_reset", unknown) is None
    with migrate_engine.connect() as conn:
        assert (
            conn.scalar(text("SELECT count(*) FROM email_tokens WHERE email = :e"), {"e": unknown})
            == 0
        )


def test_minting_again_replaces_the_link_and_expired_requests_are_not_minted(
    app_engine: Engine, worker_engine: Engine, migrate_engine: Engine
) -> None:
    H1, H2, H3 = (secrets.token_bytes(32) for _ in range(3))
    email = f"{uuid.uuid4()}@example.com"
    with app_engine.begin() as conn:
        token_id = conn.scalar(text("SELECT start_email_token('sign_up', :e, 'en')"), {"e": email})
    with worker_engine.begin() as conn:  # only the worker mints (ZB-08)
        first = conn.execute(
            text("SELECT * FROM mint_email_token(:id, :h)"), {"id": token_id, "h": H1}
        ).one()
        conn.execute(text("SELECT * FROM mint_email_token(:id, :h)"), {"id": token_id, "h": H2})
    with app_engine.begin() as conn:
        live_old = conn.scalar(text("SELECT email_token_live(:h, 'sign_up')"), {"h": H1})
        live_new = conn.scalar(text("SELECT email_token_live(:h, 'sign_up')"), {"h": H2})
        stale_id = conn.scalar(text("SELECT start_email_token('sign_up', :e, 'en')"), {"e": email})
    assert (first.registered, live_old, live_new) == (False, False, True)

    with migrate_engine.begin() as conn:
        conn.execute(
            text("UPDATE email_tokens SET expires_at = now() - interval '1 second' WHERE id = :id"),
            {"id": stale_id},
        )
    with worker_engine.begin() as conn:
        assert (
            conn.execute(
                text("SELECT * FROM mint_email_token(:id, :h)"), {"id": stale_id, "h": H3}
            ).all()
            == []
        )


def test_minting_a_sign_up_for_a_registered_email_says_so_and_keeps_no_link(
    people: People, app_engine: Engine, worker_engine: Engine, migrate_engine: Engine
) -> None:
    H4 = secrets.token_bytes(32)
    with app_engine.begin() as conn:
        token_id = conn.scalar(
            text("SELECT start_email_token('sign_up', :e, 'en')"), {"e": email_of(people.both)}
        )
    with worker_engine.begin() as conn:  # only the worker mints (ZB-08)
        minted = conn.execute(
            text("SELECT * FROM mint_email_token(:id, :h)"), {"id": token_id, "h": H4}
        ).one()
    # both chose Dutch: their own language wins over the request's.
    assert (minted.registered, minted.locale) == (True, "nl")
    with migrate_engine.connect() as conn:
        assert (
            conn.scalar(text("SELECT count(*) FROM email_tokens WHERE id = :id"), {"id": token_id})
            == 0
        )


def test_a_link_is_live_only_unexpired_and_for_its_purpose(
    people: People, app_engine: Engine, migrate_engine: Engine
) -> None:
    token = issue(app_engine, "password_reset", email_of(people.only_a))
    assert token is not None
    H9 = secrets.token_bytes(32)
    with app_engine.connect() as conn:
        checks = [
            conn.scalar(text("SELECT email_token_live(:h, :p)"), {"h": h, "p": p})
            for h, p in (
                (digest(token), "password_reset"),
                (digest(token), "sign_up"),
                (H9, "password_reset"),
            )
        ]
    with migrate_engine.begin() as conn:
        conn.execute(
            text(EXPIRE),
            {"h": digest(token)},
        )
    with app_engine.connect() as conn:
        expired = conn.scalar(
            text("SELECT email_token_live(:h, 'password_reset')"), {"h": digest(token)}
        )
    assert (checks, expired) == ([True, False, False], False)


def test_completing_a_reset_for_a_vanished_account_writes_nothing(
    app_engine: Engine, migrate_engine: Engine
) -> None:
    token = secrets.token_bytes(32)
    with migrate_engine.begin() as conn:
        conn.execute(
            text("""
            INSERT INTO email_tokens (purpose, email, locale, token_hash, expires_at)
            VALUES ('password_reset', 'gone@example.com', 'en', :h, now() + interval '15 minutes')
            """),
            {"h": digest(token)},
        )
    with app_engine.begin() as conn:
        assert (
            conn.scalar(
                text("SELECT complete_password_reset(:h, :p)"), {"h": digest(token), "p": NEW_HASH}
            )
            is False
        )


# ZB-31 FENCE. Wrong impl: PUBLIC keeps TEMPORARY on the database. A temporary table would stand in
# for a real one of the same name and outlive its request on a pooled connection. The definer
# functions pin pg_temp last either way (test_definer_functions_pin_their_search_path...).
def test_the_app_role_cannot_create_a_temporary_table(app_engine: Engine) -> None:
    with app_engine.connect() as conn, pytest.raises(ProgrammingError) as error:
        conn.execute(text("CREATE TEMP TABLE x (y int)"))
    assert isinstance(error.value.orig, InsufficientPrivilege)


# Every policy that opens a table to ziftbook_migrate while a flag is on: `current_setting('app.x')`
# other than app.tenant_id. The app role can set any of these flags itself, so a definer owned by
# ziftbook_migrate that reads such a table must set-and-restore or clear its flag (CONTRIBUTING).
FLAGGED_TABLES = text(r"""
SELECT DISTINCT c.relname,
       substring(pg_get_expr(p.polqual, p.polrelid) from 'current_setting\(''(app\.[a-z_]+)''')
FROM pg_policy p JOIN pg_class c ON c.oid = p.polrelid
WHERE pg_get_expr(p.polqual, p.polrelid) ~ 'current_setting\(''app\.'
  AND pg_get_expr(p.polqual, p.polrelid) !~ 'app\.tenant_id'
ORDER BY 1
""")
# Definers owned by ziftbook_migrate that mention the table but never its flag. The body from
# pg_get_functiondef, never prosrc: a SQL-standard body (BEGIN ATOMIC) leaves prosrc empty.
FLAG_UNHANDLED = text(r"""
SELECT p.proname FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE p.prosecdef AND pg_get_userbyid(p.proowner) = 'ziftbook_migrate' AND n.nspname = 'public'
  AND p.prokind IN ('f', 'p')
  AND pg_get_functiondef(p.oid) ~ ('\m' || :table || '\M')
  AND pg_get_functiondef(p.oid) !~ replace(:flag, '.', '\.')
ORDER BY 1
""")
# The flags in force, pinned: a new one is a deliberate change here, with its allow-list.
FLAGS: dict[tuple[str, str], set[str]] = {
    ("audit_events", "app.audit_review"): set(),
    # ZIF-235 (0073, 0074). sweep_audit_events, the one definer that reads audit_events, sets the
    # flag and restores the caller's value, so it names it and is not listed; that it clears or
    # sets the flag before its first read is test_retention_db's T14.
    ("audit_events", "app.retention_sweep"): set(),
    ("memberships", "app.sign_in"): {
        # Inserts this business's membership; its ON CONFLICT arbiter is (v.tenant_id, user_id), so
        # only that business's row can conflict, and the UPDATE stays under tenant_isolation (0045).
        "accept_invite",
        # Shared by signup and admin creation: inserts the first membership; reads none.
        "create_business_owner",
    },
    ("payment_accounts", "app.stripe_webhook"): {
        # Asks only whether the caller's own business (app.tenant_id) holds an account, by its own
        # tenant predicate, and returns no row of it (ZIF-102, 0066). Behaviour pinned by
        # test_business_currency's ..._with_the_webhook_flag_on_sees_only_the_caller_s_account.
        "change_currency",
    },
}


# ZIF-146 FENCE (security B4 "while there", code review N-5). Wrong impl: a new definer that selects
# from a flag-gated table without touching its flag, so a caller who set the flag reads every
# business's rows: members (app.sign_in), audit events (app.audit_review, app.retention_sweep),
# payment accounts (app.stripe_webhook).
def test_every_definer_reading_a_flag_gated_table_handles_its_flag(migrate_engine: Engine) -> None:
    with migrate_engine.connect() as conn:
        flags = {tuple(row) for row in conn.execute(FLAGGED_TABLES)}
        assert flags == set(FLAGS), "A policy gated on a caller-settable flag changed: pin it here."
        for (table, flag), allowed in FLAGS.items():
            found = set(conn.scalars(FLAG_UNHANDLED, {"table": table, "flag": flag}))
            assert found == allowed, (table, flag)


# The positive control, in both body forms: a quoted body (prosrc holds it) and a SQL-standard one
# (BEGIN ATOMIC: prosrc is empty and the body is in prosqlbody, so the check reads
# pg_get_functiondef; ZIF-235's review reproduced the gap).
LEAKY_BODIES = {
    "quoted": "AS 'SELECT count(*) FROM {table}'",
    "begin atomic": "BEGIN ATOMIC SELECT count(*) FROM {table}; END",
}


@pytest.mark.parametrize("form", sorted(LEAKY_BODIES))
@pytest.mark.parametrize(("table", "flag"), sorted(FLAGS))
def test_the_flag_check_catches_a_definer_that_forgets_it(
    migrate_engine: Engine, table: str, flag: str, form: str
) -> None:
    with migrate_engine.connect() as conn, conn.begin() as transaction:
        conn.execute(
            text(f"""
            CREATE FUNCTION leaky_reader() RETURNS bigint LANGUAGE sql SECURITY DEFINER
              SET search_path = pg_catalog, public, pg_temp
              {LEAKY_BODIES[form].format(table=table)};
            """)
        )
        found = set(conn.scalars(FLAG_UNHANDLED, {"table": table, "flag": flag}))
        transaction.rollback()
    assert found == FLAGS[(table, flag)] | {"leaky_reader"}


def complete_account(
    app_engine: Engine, token: str, name: str = "Cora", phone: str | None = None
) -> Any:
    with app_engine.begin() as conn:
        return conn.execute(
            text("SELECT * FROM complete_account_sign_up(:h, :p, :n, :ph)"),
            {
                "h": auth.hash_token(token),
                "p": passwords.hash_password("account-pw-1"),
                "n": name,
                "ph": phone,
            },
        ).one()


# ZIF-146 FENCE (security N2). Wrong impl: complete_account_sign_up without its purpose filter: a
# business sign-up link would create a business-less account, and the reverse.
def test_each_sign_up_link_completes_only_its_own_kind(
    app_engine: Engine, migrate_engine: Engine
) -> None:
    business = issue_link(app_engine, "sign_up", fresh_email())
    account = issue_link(app_engine, "account_sign_up", fresh_email())
    assert business is not None and account is not None

    assert complete_account(app_engine, business).outcome == "invalid_token"
    with app_engine.begin() as conn:
        wrong = conn.execute(
            text("SELECT * FROM complete_sign_up(:h, :p, 'Shop', 'NL', 'EUR', 'Cora')"),
            {"h": auth.hash_token(account), "p": passwords.hash_password("account-pw-1")},
        ).one()
    assert wrong.outcome == "invalid_token"


def test_an_account_sign_up_creates_a_person_with_no_business(
    app_engine: Engine, migrate_engine: Engine
) -> None:
    email = fresh_email()
    token = issue_link(app_engine, "account_sign_up", email)
    assert token is not None

    created = complete_account(app_engine, token, "Cora Client", "+31612345678")

    assert created.outcome == "created"
    with migrate_engine.connect() as conn:
        row = conn.execute(
            text("SELECT email, name, phone FROM users WHERE id = :u"), {"u": created.user_id}
        ).one()
    with migrate_engine.begin() as conn:
        # Every business at once: the sign_in policy, as account_by_email reads it.
        conn.execute(text("SELECT set_config('app.sign_in', 'on', true)"))
        conn.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(uuid.UUID(int=0))}
        )
        memberships = conn.scalar(
            text("SELECT count(*) FROM memberships WHERE user_id = :u"), {"u": created.user_id}
        )
    assert tuple(row) == (email, "Cora Client", "+31612345678")
    assert memberships == 0
    assert complete_account(app_engine, token).outcome == "invalid_token"  # used up


# ZIF-146 FENCE (security N2). Wrong impl: writing the password before the account insert: an
# address that gained an account since the link would get a new password on someone's account.
def test_an_account_sign_up_for_an_address_that_gained_an_account_touches_nothing(
    app_engine: Engine, migrate_engine: Engine
) -> None:
    email = fresh_email()
    token = issue_link(app_engine, "account_sign_up", email)
    assert token is not None
    existing = add_user(migrate_engine, email, name="Already Here")

    assert complete_account(app_engine, token).outcome == "already_registered"
    with migrate_engine.connect() as conn:
        assert (
            conn.scalar(
                text("SELECT count(*) FROM password_credentials WHERE user_id = :u"),
                {"u": existing},
            )
            == 0
        )
