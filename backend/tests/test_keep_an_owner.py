"""The keep_an_owner trigger, exercised directly (not through the API): a business with members
always has an owner. app.members.target's caller-plus-target locks are what make the endpoints
themselves race-free; this file is the trigger's own last line of defence."""

import threading

import pytest
from psycopg.errors import CheckViolation, FeatureNotSupported
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.db import tenant_context
from tests.conftest import (
    People,
    add_membership,
    add_user,
    migrate_tenant_context,
    set_role,
    wait_until_blocked,
)


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE memberships SET role = 'worker' WHERE user_id = :u",
        "DELETE FROM memberships WHERE user_id = :u",
        "UPDATE memberships SET role = 'removed', removed_at = now() WHERE user_id = :u",
    ],
)
def test_changing_the_only_owner_is_refused(
    people: People, migrate_engine: Engine, statement: str
) -> None:
    # The app role has no DELETE on memberships (ZB-10): a DELETE comes only from an operator.
    deleting = statement.startswith("DELETE")
    context = (
        migrate_tenant_context(migrate_engine, people.a) if deleting else tenant_context(people.a)
    )
    with pytest.raises(IntegrityError) as error, context as session:
        session.execute(text(statement), {"u": people.both})

    assert isinstance(error.value.orig, CheckViolation)
    assert error.value.orig.sqlstate == "23514"
    assert error.value.orig.diag.constraint_name == "last_owner"
    with tenant_context(people.a) as session:
        role = session.scalar(
            text("SELECT role FROM memberships WHERE user_id = :u"), {"u": people.both}
        )
    assert role == "owner"


def test_two_concurrent_demotions_leave_exactly_one_owner(
    people: People, app_engine: Engine
) -> None:
    set_role(people.a, people.only_a, "owner")
    outcomes: list[object] = []

    def demote_second() -> None:
        try:
            with app_engine.begin() as second:
                second.execute(
                    text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(people.a)}
                )
                second.execute(
                    text("UPDATE memberships SET role = 'worker' WHERE user_id = :u"),
                    {"u": people.only_a},
                )
        except Exception as error:  # the expected outcome lands here, as does any bug
            outcomes.append(error)
        else:
            outcomes.append(None)

    with app_engine.begin() as first:
        first.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(people.a)})
        first.execute(
            text("UPDATE memberships SET role = 'worker' WHERE user_id = :u"), {"u": people.both}
        )
        thread = threading.Thread(target=demote_second)
        thread.start()
        # The helper is the assertion that the second demotion waits on the tenants row (ZIF-309).
        # Dropping that lock from keep_an_owner goes red only with it ("never waited"): as a bare
        # return, the second can run after the commit and fail the last_owner check anyway.
        wait_until_blocked(app_engine, 1)
        # first commits here, on exiting the with-block, releasing the tenants row lock.
    thread.join(timeout=10)
    assert not thread.is_alive(), "the second demotion never finished"

    assert len(outcomes) == 1
    error = outcomes[0]
    assert isinstance(error, IntegrityError)
    assert isinstance(error.orig, CheckViolation)
    assert error.orig.diag.constraint_name == "last_owner"
    with tenant_context(people.a) as session:
        owners = set(session.scalars(text("SELECT user_id FROM memberships WHERE role = 'owner'")))
    assert owners == {people.only_a}


def test_the_function_and_privileges_the_trigger_needs(
    app_engine: Engine, migrate_engine: Engine
) -> None:
    with app_engine.connect() as conn:
        assert (
            conn.scalar(
                text("SELECT has_any_column_privilege('ziftbook_app', 'tenants', 'UPDATE')")
            )
            is True
        )
        assert conn.scalar(text("SHOW default_transaction_isolation")) == "read committed"

    with migrate_engine.connect() as conn:
        row = conn.execute(
            text("""
            SELECT pg_get_userbyid(p.proowner) AS owner, p.prosecdef, p.provolatile, p.proconfig
            FROM pg_proc p
            WHERE p.pronamespace = 'public'::regnamespace AND p.proname = 'keep_an_owner'
            """)
        ).one()
    assert (row.owner, row.prosecdef, row.provolatile) == ("ziftbook_migrate", False, "v")
    assert "search_path=pg_catalog, public, pg_temp" in (row.proconfig or [])


def test_the_trigger_only_watches_an_owner_losing_the_role(
    people: People, app_engine: Engine, migrate_engine: Engine
) -> None:
    # A worker leaving an ownerless business: the trigger doesn't fire (WHEN OLD.role = 'owner').
    # Kills a trigger without the WHEN condition: it would fire unconditionally, see b left with
    # one member and no owner, and wrongly refuse. As the migrate role: the app role has no DELETE
    # on memberships (ZB-10).
    with migrate_tenant_context(migrate_engine, people.b) as conn:
        conn.execute(text("DELETE FROM memberships WHERE user_id = :u"), {"u": people.only_b})

    # An owner demoted while another owner remains.
    set_role(people.a, people.only_a, "owner")
    set_role(people.a, people.both, "worker")

    # Owner to owner, as the business's only owner: the early return means this never takes the
    # tenants lock, so -- unlike a real demotion or removal -- it must not block even while another
    # connection holds that lock. A trigger without the early return would reach the same PERFORM
    # and wait; role = role always passes the no-owner check either way (the row's new value is
    # already visible to it), so only blocking, not the outcome, tells the two apart.
    with app_engine.connect() as holder:
        tx = holder.begin()
        holder.execute(
            text("SELECT FROM tenants WHERE id = :t FOR NO KEY UPDATE"), {"t": str(people.a)}
        )
        try:
            with tenant_context(people.a) as session:
                session.execute(text("SET LOCAL lock_timeout = '500ms'"))
                session.execute(
                    text("UPDATE memberships SET role = role WHERE user_id = :u"),
                    {"u": people.only_a},
                )
                role = session.scalar(
                    text("SELECT role FROM memberships WHERE user_id = :u"), {"u": people.only_a}
                )
        finally:
            tx.rollback()
    assert role == "owner"


def test_tearing_down_a_whole_business_in_one_statement_is_not_a_last_owner_violation(
    migrate_engine: Engine, bound: None
) -> None:
    # As the migrate role: the app role creates no business and deletes no membership (ZB-10).
    with migrate_engine.begin() as conn:
        tenant_id = conn.scalar(text("INSERT INTO tenants (name) VALUES ('teardown') RETURNING id"))
    owner_id, worker_id = add_user(migrate_engine), add_user(migrate_engine)
    add_membership(tenant_id, owner_id, "owner")
    add_membership(tenant_id, worker_id, "worker")

    with migrate_tenant_context(migrate_engine, tenant_id) as conn:
        conn.execute(text("DELETE FROM memberships"))  # both rows, one statement
    with migrate_engine.begin() as conn:
        conn.execute(
            text("DELETE FROM users WHERE id IN (:o, :w)"), {"o": owner_id, "w": worker_id}
        )
        conn.execute(text("DELETE FROM tenants WHERE id = :t"), {"t": tenant_id})


@pytest.mark.parametrize("level", ["REPEATABLE READ", "SERIALIZABLE"])
def test_a_non_read_committed_change_is_refused(
    people: People, app_engine: Engine, level: str
) -> None:
    set_role(people.a, people.only_a, "owner")

    with app_engine.connect() as conn:
        conn.execution_options(isolation_level=level)
        with pytest.raises(DBAPIError) as error, conn.begin():
            conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(people.a)})
            conn.execute(
                text("UPDATE memberships SET role = 'worker' WHERE user_id = :u"),
                {"u": people.both},
            )
    assert isinstance(error.value.orig, FeatureNotSupported)


def test_the_trigger_lock_lets_a_new_membership_through(
    people: People, app_engine: Engine, migrate_engine: Engine
) -> None:
    # FOR NO KEY UPDATE, not FOR UPDATE: a demotion's tenants lock must not block an unrelated new
    # membership in the same business, whose foreign key check only ever needs FOR KEY SHARE.
    set_role(people.a, people.only_a, "owner")  # a second owner, so the demotion below succeeds
    new_user = add_user(migrate_engine)
    try:
        with app_engine.connect() as holder:
            tx = holder.begin()
            holder.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(people.a)}
            )
            holder.execute(
                text("UPDATE memberships SET role = 'worker' WHERE user_id = :u"),
                {"u": people.both},
            )
            try:
                # As the migrate role, as accept_invite does: the app role inserts no membership
                # (ZB-10).
                with migrate_tenant_context(migrate_engine, people.a) as conn:
                    conn.execute(text("SET LOCAL lock_timeout = '500ms'"))
                    conn.execute(
                        text(
                            "INSERT INTO memberships (tenant_id, user_id, role) "
                            "VALUES (:t, :u, 'worker')"
                        ),
                        {"t": people.a, "u": new_user},
                    )
            finally:
                tx.rollback()
    finally:
        with migrate_tenant_context(migrate_engine, people.a) as conn:
            conn.execute(text("DELETE FROM memberships WHERE user_id = :u"), {"u": new_user})
        with migrate_engine.begin() as conn:
            conn.execute(text("DELETE FROM users WHERE id = :u"), {"u": new_user})


# No new test needed here: test_tenant_schema.py's isolation check, the definer check in
# test_password_auth_db.py (keep_an_owner is SECURITY INVOKER, so it never appears there), and
# test_openapi.py's stale-contract and Error-schema tests already cover this migration and its
# trigger; they are unaffected by it and keep passing.
