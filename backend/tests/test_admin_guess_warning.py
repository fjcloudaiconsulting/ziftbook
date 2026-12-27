"""ZIF-315: the warning about guesses at an admin's password counts them over every route together,
as the challenge does: business, account and admin sign-in, and accepting an invite."""

import threading
import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy import Engine, event, text

from app import auth, limits, passwords
from tests.conftest import (
    PASSWORD,
    People,
    add_password,
    email_of,
    failing,
    new_client,
    signed_in,
)
from tests.test_account_email import APP_URL
from tests.test_admin_sessions import (  # noqa: F401
    CHALLENGE,
    WRONG,
    admin_sign_in,
    an_admin,
    answer,
    app,
    business_sign_in,
    every_kind,
    failure_lines,
)
from tests.test_invites_api import mint

BUSINESS, ACCOUNT, ADMIN = "/api/session", "/api/account/session", "/api/admin/session"
ACCEPT = "/api/invites/accept"
ROUTES = (BUSINESS, ACCOUNT, ADMIN, ACCEPT)
Guess = Callable[[str, str], tuple[int, str | None]]


@pytest.fixture
def guess(app: FastAPI, people: People, monkeypatch: pytest.MonkeyPatch) -> Guess:  # noqa: F811
    """A wrong password for an email on one of ROUTES, from an address of its own, past any
    challenge (ZIF_TURNSTILE_DISABLED in tests: verify() passes)."""
    monkeypatch.setenv("ZIF_APP_URL", APP_URL)  # mint finds the link by it
    links: dict[str, str] = {}

    def wrong(route: str, email: str) -> tuple[int, str | None]:
        body = {"email": email, "password": "wrong-password-123", "turnstile_token": "t"}
        if route == ACCEPT:
            if email not in links:
                owner = signed_in(app, people.a, people.both)
                created = owner.post("/api/invites", json={"email": email})
                links[email] = mint(monkeypatch, people.a, uuid.UUID(created.json()["id"]))
            body["token"] = links[email]
        return answer(new_client(app).post(route, json=body))

    return wrong


def warning(user_id: uuid.UUID) -> tuple[str, str, str]:
    return ("WARNING", "admin sign-in failures", f"user:{user_id}")


# fence: failures spread over the four routes warn once, on the one that starts the challenge,
# whichever route it is. Kills a count per route (no line), a route that drops the result (accepting
# an invite did), and a line for every failure past the threshold.
@pytest.mark.parametrize("last", ROUTES)
def test_guesses_spread_over_every_route_warn_once_when_the_challenge_starts(
    app: FastAPI,  # noqa: F811
    an_admin: uuid.UUID,  # noqa: F811
    guess: Guess,
    log_lines: Callable[[], list[dict[str, Any]]],
    last: str,
) -> None:
    email = email_of(an_admin)
    others = [route for route in ROUTES if route != last]
    for n in range(auth.FAILURES_BEFORE_CHALLENGE - 1):
        assert guess(others[n % len(others)], email) == WRONG
    assert failure_lines(log_lines()) == []

    assert guess(last, email) == WRONG

    assert failure_lines(log_lines()) == [warning(an_admin)]
    for sign_in in (business_sign_in, admin_sign_in):
        assert answer(sign_in(new_client(app), email)) == CHALLENGE
    for route in ROUTES:
        assert guess(route, email) == WRONG
    assert failure_lines(log_lines()) == [warning(an_admin)]


# fence: failures landing at once, one on each route, warn exactly once. The barriers make them
# charge together, and let none go on before all four have. Kills a total read after the charge (all
# four read 13: no line), a count per route (no line), and >= for == (three lines).
def test_failures_landing_at_once_on_every_route_warn_once(
    an_admin: uuid.UUID,  # noqa: F811
    guess: Guess,
    log_lines: Callable[[], list[dict[str, Any]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    email = email_of(an_admin)
    assert guess(ACCEPT, email) == WRONG  # the invite and its link exist before the race
    for _ in range(auth.FAILURES_BEFORE_CHALLENGE - 3):
        assert guess(BUSINESS, email) == WRONG
    barrier = threading.Barrier(len(ROUTES), timeout=20)
    charge = limits.charge
    counts: list[int] = []

    def together(key: str, window: timedelta) -> int:
        barrier.wait()
        hits = charge(key, window)
        counts.append(hits)
        barrier.wait()
        return hits

    monkeypatch.setattr(limits, "charge", together)
    answers: list[tuple[int, str | None]] = []
    threads = [
        threading.Thread(target=lambda route=route: answers.append(guess(route, email)))
        for route in ROUTES
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert answers == [WRONG] * len(ROUTES)
    assert sorted(counts) == [10, 11, 12, 13]
    assert failure_lines(log_lines()) == [warning(an_admin)]


# fence: the warning comes when, and only when, the challenge does, whenever the failures came.
# Each step is minutes gone by, then failures on a route. Kills a separate count for the warning
# beside one per route for the challenge: their windows start apart, so the first case challenges
# with nothing logged and the second warns with no challenge.
@pytest.mark.parametrize(
    "steps",
    [
        [(0, ADMIN, 1), (14, BUSINESS, 5), (2, BUSINESS, 6)],
        [(0, ADMIN, 1), (5, BUSINESS, 1), (11, BUSINESS, 5), (5, BUSINESS, 6)],
    ],
)
def test_the_warning_and_the_challenge_share_one_window(
    app: FastAPI,  # noqa: F811
    an_admin: uuid.UUID,  # noqa: F811
    guess: Guess,
    app_engine: Engine,
    log_lines: Callable[[], list[dict[str, Any]]],
    steps: list[tuple[int, str, int]],
) -> None:
    email = email_of(an_admin)
    for minutes, route, failures in steps:
        pass_time(app_engine, email, timedelta(minutes=minutes))
        for _ in range(failures):
            assert guess(route, email) == WRONG

    challenged = answer(business_sign_in(new_client(app), email)) == CHALLENGE
    assert failure_lines(log_lines()) == ([warning(an_admin)] if challenged else [])


# guard: a window that has passed warns again when the next one reaches the threshold.
def test_the_next_window_warns_again(
    an_admin: uuid.UUID,  # noqa: F811
    guess: Guess,
    app_engine: Engine,
    log_lines: Callable[[], list[dict[str, Any]]],
) -> None:
    email = email_of(an_admin)
    for expected in (1, 2):
        for n in range(auth.FAILURES_BEFORE_CHALLENGE):
            assert guess(ROUTES[n % 2], email) == WRONG
        assert failure_lines(log_lines()) == [warning(an_admin)] * expected
        pass_time(app_engine, email, auth.SIGN_IN_WINDOW + timedelta(seconds=1))


def pass_time(app_engine: Engine, email: str, gone: timedelta) -> None:
    """Move every failure count of email back by gone, whatever action it is kept under."""
    digest = limits.email_key("", email).rpartition(":")[2]
    with app_engine.begin() as conn:
        conn.execute(
            text("UPDATE rate_limits SET window_start = window_start - :gone WHERE key LIKE :k"),
            {"gone": gone, "k": f"%:email:{digest}"},
        )


# fence: the failure that reaches the threshold runs the same statements and logs one line for every
# kind of email, on admin sign-in and on accepting an invite too (business sign-in has its own fence
# in test_admin_sessions). Kills a lookup or a line for an admin's email only. Accepting checks a
# password only for an existing account outside the business; its lookup already says there is one.
@pytest.mark.parametrize(
    ("route", "kinds"),
    [
        (ADMIN, ("admin", "admin_in_a_business", "member", "no_business", "unknown")),
        (ACCEPT, ("admin", "no_business")),
    ],
)
def test_reaching_the_threshold_does_the_same_work_on_the_other_routes(
    every_kind: dict[str, str],  # noqa: F811
    guess: Guess,
    app_engine: Engine,
    log_lines: Callable[[], list[dict[str, Any]]],
    route: str,
    kinds: tuple[str, ...],
) -> None:
    statements: list[str] = []

    def executed(conn: object, cursor: object, statement: str, *args: object) -> None:
        statements.append(statement)

    work: dict[str, list[str]] = {}
    lines: dict[str, list[tuple[str, str]]] = {}
    for kind in kinds:
        for _ in range(auth.FAILURES_BEFORE_CHALLENGE - 1):
            assert guess(route, every_kind[kind]) == WRONG
        before = len(log_lines())
        statements.clear()
        event.listen(app_engine, "before_cursor_execute", executed)
        try:
            assert guess(route, every_kind[kind]) == WRONG
        finally:
            event.remove(app_engine, "before_cursor_execute", executed)
        work[kind] = list(statements)
        lines[kind] = [(level, msg) for level, msg, _ in failure_lines(log_lines()[before:])]

    assert work == dict.fromkeys(kinds, work["admin"])
    warned, told = ("WARNING", "admin sign-in failures"), ("INFO", "sign-in failures")
    # Admin sign-in warns whoever's email it is, so it needs no lookup.
    assert lines == {
        kind: [warned if route == ADMIN or kind.startswith("admin") else told] for kind in kinds
    }


# fence: the count is spent once it is charged, so the line comes before anything else that can
# fail. Kills the audit event written first: no failure after this one would warn in this window.
@pytest.mark.parametrize("route", [BUSINESS, ACCEPT])
def test_a_failed_audit_event_does_not_lose_the_warning(
    an_admin: uuid.UUID,  # noqa: F811
    guess: Guess,
    log_lines: Callable[[], list[dict[str, Any]]],
    monkeypatch: pytest.MonkeyPatch,
    route: str,
) -> None:
    email = email_of(an_admin)
    for _ in range(auth.FAILURES_BEFORE_CHALLENGE - 1):
        assert guess(route, email) == WRONG
    failing(monkeypatch, auth, "record")

    assert guess(route, email)[0] == 500

    assert failure_lines(log_lines()) == [warning(an_admin)]


# fence: an admin who resets their password while a guess at it is being checked is still an admin.
# Kills asking with the hash read before the check, which is no longer the stored one.
@pytest.mark.parametrize("route", [BUSINESS, ACCEPT])
def test_a_password_reset_during_the_check_does_not_hide_an_admin(
    migrate_engine: Engine,
    an_admin: uuid.UUID,  # noqa: F811
    guess: Guess,
    log_lines: Callable[[], list[dict[str, Any]]],
    monkeypatch: pytest.MonkeyPatch,
    route: str,
) -> None:
    email = email_of(an_admin)
    for _ in range(auth.FAILURES_BEFORE_CHALLENGE - 1):
        assert guess(route, email) == WRONG

    def reset_meanwhile(stored: str | None, password: str) -> bool:
        with migrate_engine.begin() as conn:
            conn.execute(
                text("DELETE FROM password_credentials WHERE user_id = :u"), {"u": an_admin}
            )
        add_password(migrate_engine, an_admin, PASSWORD + "-new")
        return False

    monkeypatch.setattr(passwords, "verify", reset_meanwhile)

    assert guess(route, email) == WRONG

    assert failure_lines(log_lines()) == [warning(an_admin)]
