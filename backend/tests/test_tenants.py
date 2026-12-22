import re
import threading
import uuid
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from psycopg.errors import CheckViolation, InsufficientPrivilege
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError, ProgrammingError

from tests.conftest import People, fresh_email, issue_link, new_client, wait_until_blocked
from tests.test_sign_up import app as _app  # noqa: F401 (fixtures)
from tests.test_sign_up import businesses as _businesses  # noqa: F401
from tests.test_sign_up import complete, created


# As the migrate role, as complete_sign_up creates a business: the app role creates none (ZB-10).
def test_a_new_business_gets_a_uuidv7_id(migrate_engine: Engine) -> None:
    with migrate_engine.connect() as conn:  # rolled back on close
        tenant_id = conn.scalar(text("INSERT INTO tenants (name) VALUES ('Nail bar') RETURNING id"))
    assert tenant_id.version == 7


def test_a_new_business_defaults_to_the_netherlands(migrate_engine: Engine) -> None:
    with migrate_engine.connect() as conn:  # rolled back on close
        business = conn.execute(
            text("INSERT INTO tenants (name) VALUES ('Nail bar') RETURNING country, currency")
        ).one()
    assert (business.country, business.currency) == ("NL", "EUR")


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE tenants SET currency = 'USD' WHERE id = :a",
        "UPDATE tenants SET country = 'BR' WHERE id = :a",
        "DELETE FROM tenants WHERE id = :a",
    ],
)
def test_the_app_role_cannot_rewrite_currency_country_or_delete_a_business(
    people: People, app_engine: Engine, statement: str
) -> None:
    with pytest.raises(ProgrammingError) as error, app_engine.begin() as conn:
        conn.execute(text(statement), {"a": people.a})
    assert isinstance(error.value.orig, InsufficientPrivilege)


def test_the_app_role_can_rename_a_business_and_lock_its_row(
    people: People, app_engine: Engine
) -> None:
    with app_engine.connect() as conn:  # rolled back on close
        renamed = conn.execute(
            text("UPDATE tenants SET name = 'renamed' WHERE id = :a"), {"a": people.a}
        )
        assert renamed.rowcount == 1
        locked = conn.scalar(
            text("SELECT id FROM tenants WHERE id = :a FOR NO KEY UPDATE"), {"a": people.a}
        )
    assert locked == people.a


@pytest.mark.parametrize("country", ["nl", "N", "NLD", "NL\n"])
def test_a_business_country_must_be_two_uppercase_letters(
    migrate_engine: Engine, country: str
) -> None:
    with pytest.raises(IntegrityError) as error, migrate_engine.begin() as conn:
        conn.execute(
            text("INSERT INTO tenants (name, country, currency) VALUES ('x', :c, 'EUR')"),
            {"c": country},
        )
    assert isinstance(error.value.orig, CheckViolation)


@pytest.mark.parametrize("currency", ["eur", "EU", "EURO", "EUR\n"])
def test_a_business_currency_must_be_three_uppercase_letters(
    migrate_engine: Engine, currency: str
) -> None:
    with pytest.raises(IntegrityError) as error, migrate_engine.begin() as conn:
        conn.execute(
            text("INSERT INTO tenants (name, country, currency) VALUES ('x', 'NL', :c)"),
            {"c": currency},
        )
    assert isinstance(error.value.orig, CheckViolation)


# ZIF-56: tenants.slug, derived by the tenants_default_slug trigger. Every name carries a fresh tag,
# so no test depends on what else is in tenants; every outcome is asserted, never raised.

TIMEOUT = text("SET LOCAL statement_timeout = '5s'")


def slug_of(conn: Connection, name: str, slug: str | None = None) -> str:
    """Insert a business; its slug, or the SQLSTATE of the refusal."""
    try:
        with conn.begin_nested():
            found: str = conn.scalar(
                text("INSERT INTO tenants (name, slug) VALUES (:n, :s) RETURNING slug"),
                {"n": name, "s": slug},
            )
            return found
    except DBAPIError as error:
        return str(getattr(error.orig, "sqlstate", error))


def tag() -> str:
    return uuid.uuid4().hex[:8]


def drop_tenants(migrate_engine: Engine, slugs: list[str]) -> None:
    with migrate_engine.begin() as conn:
        conn.execute(text("DELETE FROM tenants WHERE slug = ANY(:s)"), {"s": slugs})


# 1. fence
def test_sign_up_derives_an_ascii_slug_from_the_business_name(
    _app: FastAPI,  # noqa: F811
    app_engine: Engine,
    _businesses: list[dict[str, Any]],  # noqa: F811
) -> None:
    t = tag()
    token = issue_link(app_engine, "sign_up", fresh_email())
    assert token is not None
    response = complete(new_client(_app), token, business=f"Salão da Ana {t}", country="NL")
    assert response.status_code == 201, response.content
    session = created(response, _businesses)
    with app_engine.connect() as conn:
        slug = conn.scalar(
            text("SELECT slug FROM tenants WHERE id = :t"), {"t": session["tenant_id"]}
        )
    assert slug == f"salao-da-ana-{t}"


# 2. fence
def test_two_businesses_with_one_name_get_x_then_x_2(migrate_engine: Engine) -> None:
    t = tag()
    with migrate_engine.connect() as conn:  # rolled back on close
        conn.execute(TIMEOUT)
        outcomes = [slug_of(conn, f"Nail bar {t}") for _ in range(2)]
    assert outcomes == [f"nail-bar-{t}", f"nail-bar-{t}-2"]


# 3. fence
def test_the_derivation_table(migrate_engine: Engine) -> None:
    t = tag()
    long = t + "x" * 52
    with migrate_engine.connect() as conn:  # rolled back on close
        conn.execute(TIMEOUT)
        a, calendar, bang, kanji, letters, aesop, long1, long2 = (
            slug_of(conn, n)
            for n in (
                "a",
                "Calendar",
                "!!!",
                "日本",
                f"Straße Øre Łódź {t}",
                f"Æsop Œuvre Þor Đak {t}",
                long,
                long,
            )
        )
        results = [a, calendar, bang, kanji, letters, aesop, long1, long2]
        valid = [conn.scalar(text("SELECT slug_ok(:s)"), {"s": r}) for r in results]
    assert re.fullmatch(r"a-\d+", a), a
    assert re.fullmatch(r"calendar-\d+", calendar), calendar
    assert re.fullmatch(r"business(-\d+)?", bang), bang
    assert re.fullmatch(r"business(-\d+)?", kanji), kanji
    assert letters == f"strasse-ore-lodz-{t}"
    # Under the DB's default collation, lower() already folds Æ/Œ/Þ/Đ to lowercase (unlike under
    # COLLATE "C"); this catches dropping the *lowercase* æ/œ/þ/đ mapping entries instead.
    assert aesop == f"aesop-oeuvre-thor-dak-{t}"
    assert len(long1) <= 40 and len(long2) <= 40, (long1, long2)
    assert long2 == f"{long1}-2"
    assert valid == [True] * 8


# 3b. fence — review nit: lower() under COLLATE "C" only folds ASCII, so ÆØŁĐŒÞẞ stay uppercase;
# the letter mapping must catch those forms too or they turn into a hyphen, not ae/o/l/d/oe/th/ss.
# Runs as migrate_engine: ziftbook_app has no EXECUTE on free_slug (test 9b covers that directly).
def test_the_derivation_maps_uppercase_special_letters_under_collate_c(
    migrate_engine: Engine,
) -> None:
    t = tag()
    query = text('SELECT free_slug((:n)::text COLLATE "C")')
    with migrate_engine.connect() as conn:  # rolled back on close
        conn.execute(TIMEOUT)
        letters = conn.scalar(query, {"n": f"ÆØŁĐŒÞẞ {t}"})
        # Decomposing an uppercase accented letter (Ã, É) under COLLATE "C" exposes a plain-ASCII
        # uppercase base letter lower() never touched; it must be lowered again after the strip.
        ecole = conn.scalar(query, {"n": f"École {t}"})
        salao = conn.scalar(query, {"n": f"SALÃO {t}"})
    assert letters == f"aeoldoethss-{t}"
    assert ecole == f"ecole-{t}"
    assert salao == f"salao-{t}"


# 4. fence
def test_the_probe_gives_up_after_a_thousand_candidates(migrate_engine: Engine) -> None:
    t = tag()
    with migrate_engine.connect() as conn:  # rolled back on close
        conn.execute(TIMEOUT)
        conn.execute(
            text("""
            INSERT INTO tenants (name, slug)
            SELECT 'x', CASE WHEN n = 1 THEN :b ELSE :b || '-' || n END
            FROM generate_series(1, 1001) n
            """),
            {"b": f"c{t}"},
        )
        outcome = slug_of(conn, f"c{t}")
    assert outcome == "P0001"


def concurrent(migrate_engine: Engine, a_name: str, b_name: str) -> str:
    """A inserts and holds; B inserts and blocks; A commits. B's outcome. As the migrate role, as
    complete_sign_up inserts: the app role creates no business (ZB-10)."""
    results: list[str] = []

    def b() -> None:
        with migrate_engine.begin() as conn:
            conn.execute(TIMEOUT)
            results.append(slug_of(conn, b_name))

    with migrate_engine.connect() as a:
        a.begin()
        a.execute(TIMEOUT)
        slug_of(a, a_name)
        thread = threading.Thread(target=b)
        thread.start()
        try:
            wait_until_blocked(migrate_engine, 1)
        finally:
            a.commit()
            thread.join()
    return results[0] if results else "no outcome"


# 5. fence
def test_two_concurrent_sign_ups_with_one_name_both_succeed(
    migrate_engine: Engine,
) -> None:
    t = tag()
    try:
        outcome = concurrent(migrate_engine, f"Studio Anna {t}", f"Studio Anna {t}")
        assert outcome == f"studio-anna-{t}-2"
    finally:
        drop_tenants(migrate_engine, [f"studio-anna-{t}", f"studio-anna-{t}-2"])


# 6. fence
def test_two_concurrent_sign_ups_meeting_on_one_candidate_both_succeed(
    migrate_engine: Engine,
) -> None:
    t = tag()
    try:
        with migrate_engine.begin() as conn:
            assert slug_of(conn, f"Nail bar {t}") == f"nail-bar-{t}"
        outcome = concurrent(migrate_engine, f"Nail bar {t} 2", f"Nail bar {t}")
        assert outcome == f"nail-bar-{t}-3"
    finally:
        drop_tenants(migrate_engine, [f"nail-bar-{t}", f"nail-bar-{t}-2", f"nail-bar-{t}-3"])


# 7. fence
@pytest.mark.parametrize("slug", ["Upper", "api", "calendar", "a--b", "-ab", "ab-", "ab", "a" * 41])
def test_a_malformed_or_reserved_slug_is_refused(migrate_engine: Engine, slug: str) -> None:
    with migrate_engine.connect() as conn:  # rolled back on close
        conn.execute(TIMEOUT)
        assert slug_of(conn, "Foo", slug) == "23514"


# 7b. fence — review nit: every word in the newest RESERVED list (0030 + 0035), not a sample.
# Kills dropping any single one (e.g. www, admin, login) from that list.
RESERVED = [
    "booking", "forgot-password", "invite", "reset-password", "sign-in", "sign-up",
    "calendar", "clients", "my-hours", "opening-hours", "services", "settings", "team",
    "api", "admin", "www", "app", "static", "assets", "public", "help", "support", "about",
    "pricing", "legal", "privacy", "terms", "login", "logout", "account", "billing",
    "dashboard", "ziftbook", "setup",
]  # fmt: skip


@pytest.mark.parametrize("word", RESERVED)
def test_every_reserved_word_fails_slug_ok(app_engine: Engine, word: str) -> None:
    with app_engine.connect() as conn:
        assert conn.scalar(text("SELECT slug_ok(:s)"), {"s": word}) is False


VERSIONS_DIR = Path(__file__).resolve().parents[1] / "migrations" / "versions"


def newest_reserved_words() -> list[str]:
    # Mirrors scripts/check-reserved-routes.mjs: the highest-numbered migration whose source starts a
    # line with RESERVED = """...""" is the list slug_ok must enforce at head. A migration that adds
    # a word to RESERVED without replacing slug_ok would leave that slug open.
    for path in sorted(VERSIONS_DIR.glob("[0-9][0-9][0-9][0-9]_*.py"), reverse=True):
        source = path.read_text()
        match = re.search(r'^RESERVED = """(.*?)"""', source, re.DOTALL | re.MULTILINE)
        if match:
            return re.findall(r"'([^']+)'", match.group(1))
    raise AssertionError(f"no migration in {VERSIONS_DIR} defines RESERVED")


# 7c. fence — the words are read from the newest migration, so the routes/reserved check is not the
# only thing linking RESERVED to slug_ok: a migration that lists a word without replacing slug_ok fails.
@pytest.mark.parametrize("word", newest_reserved_words())
def test_every_word_in_the_newest_reserved_list_fails_slug_ok(app_engine: Engine, word: str) -> None:
    with app_engine.connect() as conn:
        assert conn.scalar(text("SELECT slug_ok(:s)"), {"s": word}) is False, word


# ZIF-70 PR0 fence: /{locale}/setup is the first-run setup page (0035). Kills a migration that
# leaves 'setup' out or never replaces slug_ok.
def test_setup_is_not_a_valid_slug(migrate_engine: Engine) -> None:
    with migrate_engine.connect() as conn:  # rolled back on close
        conn.execute(TIMEOUT)
        explicit = slug_of(conn, "x", "setup")
        derived = slug_of(conn, "Setup")
    assert explicit == "23514"
    assert re.fullmatch(r"setup-\d+", derived), derived


# 9. fence
def test_the_app_role_cannot_change_a_slug(people: People, app_engine: Engine) -> None:
    with pytest.raises(ProgrammingError) as error, app_engine.begin() as conn:
        conn.execute(text("UPDATE tenants SET slug = 'x-y-z' WHERE id = :a"), {"a": people.a})
    assert isinstance(error.value.orig, InsufficientPrivilege)
    assert error.value.orig.sqlstate == "42501"


# 9b. fence — review nit: free_slug holds the (56, 0) advisory lock; ziftbook_app may only reach
# it through the SECURITY DEFINER trigger, never by calling it directly. slug_ok stays callable
# (ck_tenants_slug's CHECK runs as the inserting role, and the app already calls it directly, e.g.
# test_every_reserved_word_fails_slug_ok above).
def test_the_app_role_cannot_call_free_slug_directly(app_engine: Engine) -> None:
    with pytest.raises(ProgrammingError) as error, app_engine.connect() as conn:
        conn.execute(text("SELECT free_slug('x')"))
    assert isinstance(error.value.orig, InsufficientPrivilege)
    assert error.value.orig.sqlstate == "42501"


# 10. fence
def test_an_explicit_valid_slug_is_kept(migrate_engine: Engine) -> None:
    t = tag()
    with migrate_engine.connect() as conn:  # rolled back on close
        conn.execute(TIMEOUT)
        assert slug_of(conn, f"Foo {t}", slug=f"bar-{t}") == f"bar-{t}"
