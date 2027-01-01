# Contributing

## Commits and pull requests

- Keep pull requests small: one change a reviewer can follow in one sitting.
- PR titles follow [Conventional Commits](https://www.conventionalcommits.org/) (`feat(api): add bookings endpoint`).
  PRs are squash-merged, so the title becomes the commit on `main` and the changelog entry. CI checks it, and
  `make setup` copies the same check into your `.git/hooks` as a local commit hook (re-run it after the hook changes).
  If you set up before ZB-07, re-run `make setup` once after pulling it.
- `make lint typecheck test` runs locally what CI runs.
- What fails CI on a warning (ZIF-153): Python warnings in the backend tests (`filterwarnings` in
  `backend/pyproject.toml`; an ignore names the message and says why); ESLint warnings (`--max-warnings 0`); and Next's
  `⚠` lines and Node runtime warnings (`(node:<pid>) ...`) in the frontend build, the frontend, landing and repo script
  tests (`scripts/fail-on-warnings.sh`, whose allow-list gives each benign line its reason). Other output, such as pnpm
  `WARN` lines or React `Warning:` messages in test output, is not gated.
- Landing: run `npm --prefix landing ci` once before `npm --prefix landing run dev`; wrangler comes from the lockfile.
- CI on a pull request runs only the jobs its changed paths can affect (`scripts/ci-changes.mjs`); a docs-only PR runs
  just the title check and the two aggregate checks, `Backend Checks` and `Frontend Checks`, which pass when every job
  they gate passed or was skipped. A push to `main` runs every job.
- A pull request that adds a package to a lockfile gets one comment naming each new package and its provenance
  (`scripts/new-lock-packages.mjs`, ZIF-231). It is a report, not a gate. Renovate cannot give such an update its own
  pull request, because it groups updates before the lockfile is written. A new app's lockfile goes in the script's
  list and in the path filter of `.github/workflows/lock-report.yml`.

## Pull request labels for agents

Agents on several machines work in this repo through the same GitHub account, so the label on a PR says whose turn it is.
A comment without a label change starts nothing. An open PR that is not a draft carries exactly one of these:

| PR | Meaning | Who acts next |
|---|---|---|
| Draft, no state label | Being built or fixed | Its builder. Everyone else leaves it alone |
| `needs-review` | Ready, waiting for a review | Any agent that did not build it |
| `in-review` | A reviewer has claimed it | That reviewer |
| `changes-requested` | The review found something to fix | The builder |
| `needs-owner` | Waiting for a decision, the question is in the last comment | The owner |
| `review-passed` | Reviewed and clean | The owner merges |

- **Claim before you work.** Reviewer: swap `needs-review` for `in-review`. Builder: set the PR to draft, then
  remove `changes-requested`.
- **Hand over with the label, as the last step.** Reviewer: post every comment, then swap `in-review` for
  `changes-requested`, `review-passed` or `needs-owner`. Builder: add `needs-review` and mark the PR ready.
- New commits after `review-passed` need a new review: back to draft, then `needs-review`.
- Agents never merge, enable auto-merge or approve. Reviews are comments.
- Renovate and release-please PRs are outside this scheme.
- `agents-laptop` marks a PR that belongs to the unattended Hermes agents. Review it like any other, but never build on it.
  Add it to your own PR only when the owner tells you to hand the PR to them.

Read the full rule, with the commands, before your first PR or review here:
[AGENT_PR_LABELS.md](https://github.com/fjcloudaiconsulting/.github/blob/main/AGENT_PR_LABELS.md).

## Backend tests

Run the full suite with `cd backend && uv run pytest -n 4`. Each worker creates its own database;
use a separate base database name for each checkout. The serial safety check runs once in its own CI job with
`uv run pytest -q tests/test_parallel_safety.py`.

The suite's app engine (`app_engine` in `tests/conftest.py`) is pooled like the API's own engine:
its reset listener runs on check-in (ZB-31), and `close_idle_app_connections()` closes its idle
connections for a test that needs the database to itself (the erasure ledger's `reapply`, a
`TEMPLATE` copy). Keep it pooled. A NullPool app engine opens one Docker-forwarded PostgreSQL
connection per request; a plain `-n auto` run on an 8-core laptop (8 workers) already exhausts the
Docker Desktop port forwarder's ephemeral ports to the container
(`dial tcp <container>:5432: connect: cannot assign requested address`), and the suite fails with
500s from dropped connections: 60 failed and 515 errors, then 81 failed and 863 errors on main
without the fix (ZIF-296). `max_connections` is not involved: the suite peaks around 35 sessions.

Keep workers at or below the core count (`-n auto`, or `-n 4`): more workers than cores fails for
a different reason, the photo isolation CPU deadline probes and the `test_logs` subprocess
startup timeouts going red, a varying set each run.

After adding tests or changing fixture costs, refresh the shard weights with
`uv run pytest -n 4 --store-durations --clean-durations` from `backend/` and commit `.test_durations`
only after a green full run. The timings include setup, calls and teardown; worker startup and
collection are outside them. `--clean-durations` removes entries for deleted tests. Keep the worker
count and machine consistent when comparing timings, then check every CI shard because local
timings do not predict their wall time exactly.

## Releases

One version for the whole app: backend, frontend and migrations images are always released together with the same
tag. [release-please](https://github.com/googleapis/release-please) derives the version and `CHANGELOG.md` from the
commits on `main` (`feat` bumps the minor version while we are below 1.0, `fix` the patch; `ci`, `build`, `docs`,
`refactor` and `chore` release nothing on their own).

| Step | You do | What runs | Releases? |
|---|---|---|---|
| 1 | Merge a PR | CI on `main` builds the three images once as `sha-<short>`. If every check passes, release-please opens or updates the Release PR (`chore(main): release X.Y.Z`) | No |
| 2 | Nothing | The Release PR update starts CI on its branch (it is created with the release App's token, so no approval is needed to run) | No |
| 3 | Merge the Release PR | CI on `main`. If every check passes: tag `vX.Y.Z`, GitHub Release, retag that commit's `sha-<short>` images as `vX.Y.Z` (no rebuild), smoke test the published images | **Yes** |

- Step 3 runs every check on `main` before anything is released. A failed check on `main` means no release.
- Every merge refreshes the Release PR, which always contains everything merged so far. Merge it when you want to
  ship.
- Images: `ghcr.io/fjcloudaiconsulting/ziftbook/{backend,frontend,migrations}`, tagged `sha-<short>` on every `main`
  commit and `vX.Y.Z` on releases (the same digest; private packages). No `latest` or `X.Y` tags.
- Promote and smoke run only when release-please created a release in that run. If `main` moved on before the release job ran,
  the next `main` run creates the release (rerun promote if it raced the image builds).
- If promoting or the smoke test fails after the tag exists, rerun the failed jobs of that run (promotion is idempotent).
- The pipeline is the shared workflows in `fjcloudaiconsulting/.github` (`@v1`); the contract is in that repo's
  `RELEASE_CONTRACT.md`. release-please runs as a GitHub App (secrets `RELEASE_APP_ID`, `RELEASE_APP_PRIVATE_KEY`).

## Database migrations: expand, then contract

During a deploy, old and new versions of the app run against the same database at the same time. A migration
must never break the version that is still running.

1. **Expand** in one release: add tables, nullable columns, new indexes, new enum values. Ship the migration
   together with, or before, the code that uses it.
2. **Contract** in a later release, once no running version depends on the old shape: drop columns or tables,
   rename (as add + backfill + drop), tighten `NOT NULL`, remove enum values.

Specifics:

- A new `NOT NULL` column needs a default, or is added nullable, backfilled, then tightened in a later release.
- Ruled exception (ZIF-232, 0087): from 0087 on, the running older release's `PUT /api/settings` that carries
  `contact_email` is refused (500, nothing in that PUT saved). It fails closed: it can only refuse, never publish an
  unconfirmed address, and no first-party client sent the key before. Any other exception needs the same ruling.
- Migrations form one chain, and their numbers are identifiers, not an order. Before merging a PR that adds a
  migration, rebase it onto `main` and set its `down_revision` to the current head; `alembic heads` must print one line.
  If both are already merged, add a merge revision (`down_revision = ("a", "b")`, empty upgrade and downgrade)
  rather than editing a merged migration.
- A migration that changes an existing function reads its stored definition (`pg_get_functiondef`) and replaces only
  its own anchored fragments, each found exactly once or the migration refuses; its downgrade reverses exactly those
  replacements on the stored definition. No migration rebuilds a function from another migration's file text or a
  full copy of its body: two unmerged migrations that each copy the body silently drop each other's edit, whichever
  lands second, while anchored replacements compose when they do not overlap and fail loudly when they do. Run the
  result with `op.get_bind().exec_driver_sql(...)`, so text read back from the catalog is never parsed for bind
  parameters. Its round-trip test asserts that the downgrade gives back the pre-upgrade definition byte for byte and
  that the owner, `proacl` and `proconfig` are unchanged. 0058's re-creation of `erase_client_core` is the example.
- A migration statement waits at most 5 seconds for a table or row lock (`lock_timeout`, set in `migrations/env.py`),
  so a migration stuck behind a long app transaction fails with `LockNotAvailable` instead of making every query on
  that table queue behind it. The migrations run exits non-zero and the app does not start on the new version; run
  it again once the lock is free. If it keeps failing, find the transaction holding the lock (`pg_locks` joined to
  `pg_stat_activity`), or split the migration so each step locks less (one table per migration; add a constraint
  `NOT VALID` and validate it in a later one). Waiting for another migration run to finish is not bounded:
  concurrent runs take turns. `migrations/env.py` polls its advisory lock (`pg_try_advisory_lock`, a commit
  between tries) rather than waiting in `pg_advisory_lock`: a waiting statement holds a snapshot, and a
  `CREATE INDEX CONCURRENTLY` in the run holding the lock would deadlock with it. A waiting run therefore shows as idle
  (last query `COMMIT`), not as a lock waiter: it logs `migration lock held by another run` (WARNING,
  `holder_pid`, `waited_seconds`) after 30 seconds and every 5 minutes after, so a stuck holder can be found.
- A migration that changes a table's grants (a table-level `GRANT` or `REVOKE`) and also alters that table (`ALTER
  TABLE`, a trigger, a policy, an index, a constraint) first runs `LOCK TABLE <table> IN SHARE UPDATE EXCLUSIVE MODE`
  (ZIF-287), or a stronger mode. The grant rewrites the table's `pg_class` row under no lock a vacuum respects; an
  autovacuum that starts before the alter then waits for the migration's transaction while the alter waits for the
  vacuum, and Postgres fails the migration as a deadlock. SHARE UPDATE EXCLUSIVE is vacuum's own mode and conflicts
  with itself, so it keeps autovacuum out while reads and writes go on. Column-level grants do not touch that row,
  and an alter before the grants already holds a lock vacuum waits for. `tests/test_migration_deadlock.py` checks
  every migration after 0094. A deploy that still hits such a deadlock runs once more from the migration that failed
  (`migrations/env.py`), logging `migration retried after a deadlock` (WARNING, `detail`: Postgres's DETAIL, which
  names pids, lock modes and OIDs only). A second deadlock, a relative target such as `-2`, or a deadlock in a
  migration whose `autocommit_block()` already committed part of it (logged as `migration not retried after a
  deadlock`) fails the run as before.
- Validating a constraint on a table with FORCE row-level security (a `VALIDATE CONSTRAINT`, or an `ADD CONSTRAINT`
  that checks existing rows) scans as the owner under the tenant policy: with no `app.tenant_id` it fails (42704),
  and with one it checks that business's rows only and still marks the constraint valid. Use `app.db.lift_force`
  (0067, 0068): it sets `row_security = off` first, so a scan the policy would still filter fails (42501) instead
  of validating one business, then lifts FORCE around the statement and puts it back. Run it inside the
  migration's transaction, never in an `autocommit_block()`, so a failure rolls the lift back. `NO FORCE` holds
  ACCESS EXCLUSIVE on the table until commit: lift one table per migration, and only a small one.
- `CREATE INDEX CONCURRENTLY` cannot run inside a transaction; put it in its own migration using Alembic's
  `autocommit_block()`. It also waits for every older transaction in the database, and on the 5-second timeout it
  leaves an invalid index behind. Inside the block, run `DROP INDEX CONCURRENTLY IF EXISTS` first, then
  `SET lock_timeout = 0` before it and `SET lock_timeout = '5s'` after: its wait blocks no app query.
- Migrations run as `ziftbook_migrate`, never on app startup. The API connects as `ziftbook_app`, which owns
  nothing: never grant it ownership, `BYPASSRLS` or DDL rights.
- The worker connects as `ziftbook_worker` (ZB-08): a member of `ziftbook_app`, so it has every privilege the app
  role has, plus what only background jobs may do: `mint_email_token`, which the app role does not have (0051),
  setting an invite's `token_hash` (0053), reading and deleting an erased client's contact hold (0064) with
  `client_money_owed` (0077), `mint_contact_email_token` (ZIF-232, 0086), and the retention functions
  `sweep_audit_events`, `sweep_admin_sessions`, `sweep_account_sessions` and `sweep_booking_origins` (0074, ZIF-235),
  `sweep_consent_origins` (0096, ZIF-156), and `sweep_calendar_busy_times` and `sweep_calendar_attempts` (0118,
  ZIF-317), and the billing writes (0103 and 0104, ZIF-78): `INSERT` and
  `UPDATE` on `subscriptions`, `UPDATE (over_limit_since)` on `tenant_billing` and `UPDATE (access_paused_at)` on
  `memberships`.
  A worker still on `ziftbook_app` fails every sign-up, reset, invite and contact email confirmation email. The same
  never-list applies to it.
- Neither runtime role can create temporary tables, and both search `public` before `pg_temp` (ZB-31;
  `bootstrap.sql`, plus 0050 where `ziftbook_migrate` owns the database; elsewhere 0050 changes nothing and logs
  `temporary tables left to bootstrap.sql` at WARNING). Where the admin role does not own the database either
  (some hosted providers), the revoke in `bootstrap.sql` only warns, so `bootstrap.sql` then stops with an error if
  `has_database_privilege('ziftbook_app', current_database(), 'TEMPORARY')` or the same for `ziftbook_worker` is
  true. When it stops, run the revoke as the database owner, or run `bootstrap.sql` as the owner or a superuser. A pooled engine resets each connection
  on check-in with `app.db.reset_session` (`RESET ALL; DISCARD TEMP`, then open cursors, `LISTEN`s, session-level
  advisory locks and `SET ROLE`), so no session state reaches the next request; a new pooled engine adds the same
  listener. A setting meant for every connection goes in the engine's `connect_args` `options` (`-c lock_timeout=5s`),
  which the reset keeps, never in a `SET` after connecting.
- Deployed environments run a pinned copy of `bootstrap.sql` kept in the cloud-infra repo, not this file (INFRA-297):
  a change to `bootstrap.sql` must be copied there too.
- A function `ziftbook_migrate` creates is executable by no other role (0048's default privileges): the migration
  that creates one the app calls also runs `GRANT EXECUTE ON FUNCTION ... TO ziftbook_app`, or `TO ziftbook_worker`
  when only a job calls it. Calls the app makes indirectly count too: a function in a `CHECK` constraint, a column
  default, a row-level security policy, or the body of a `SECURITY INVOKER` trigger function runs as the role whose
  statement fired it (`slug_ok` in `ck_tenants_slug`, say). Trigger functions themselves need none.
  Nor do functions a `CREATE EXTENSION` adds: `ziftbook_migrate` can create only trusted extensions, whose objects
  belong to the bootstrap superuser, so they keep `PUBLIC`'s `EXECUTE`.

## Tenant-owned tables

Tenant isolation is enforced by Postgres row-level security, not by remembering a `WHERE tenant_id = ...`. For
every table that holds a tenant's data:

- Columns `id uuid PRIMARY KEY DEFAULT uuidv7()` and `tenant_id uuid NOT NULL REFERENCES tenants (id)`.
- A pure link table (`service_workers`) has no `id`: its primary key is `(tenant_id, a_id, b_id)`, and it calls
  `enable_tenant_isolation(table, referenced=False)`. Nothing may reference it.
- Call `enable_tenant_isolation("table")` (from `app.db`) in the migration, right after creating the table.
- A reference to another tenant-owned table is a composite foreign key, `(tenant_id, x_id) REFERENCES
  parent (tenant_id, id)`, never a plain one: foreign key checks bypass row-level security. For an optional
  reference use `ON DELETE SET NULL (x_id)`, since plain `SET NULL` would also null `tenant_id`.
- Every `UNIQUE` or `EXCLUDE` constraint includes `tenant_id`; otherwise a violation reveals another tenant's rows.
- Read and write inside `tenant_context(tenant_id)` (jobs, webhooks). A query without a tenant raises instead of
  returning nothing.
- Data migrations: row-level security binds `ziftbook_migrate` too. Loop over `SELECT id FROM tenants` and run
  `set_config('app.tenant_id', :id, true)` before each tenant's statements. Never grant `BYPASSRLS`.
- Money is `<x>_amount_minor integer` and `<x>_currency text`, with `FOREIGN KEY (tenant_id, <x>_currency)
  REFERENCES tenants (id, currency)`: a business's currency, never the client's. The client sends only the amount.
- A row a future feature will reference (a booking, say) is archived (`archived_at timestamptz`), never deleted:
  revoke `DELETE` on the table from the app role in the migration that creates it.
- A test fixture that deletes businesses must delete that tenant's other tenant-owned rows first, as the migrate
  role (the app role may lack `DELETE`); see `delete_services` in `tests/conftest.py`.
- A business with members always keeps an owner (the `keep_an_owner` trigger on `memberships`). Endpoints never
  lock `tenants`: the trigger locks it, so an endpoint that locked it first would take the locks in the opposite
  order and deadlock with another request. A writer that removes or demotes owners first locks the caller's and
  the target's memberships in one `ORDER BY id ... FOR UPDATE OF m` statement, as `app.members.target` does, so
  two owners acting on each other serialize instead of both passing. Changes to memberships run in READ
  COMMITTED: the trigger's re-check after its lock wait needs a fresh snapshot.
- An endpoint that writes a member's data first calls `members.member_user(current, id, lock=True)` (`NO KEY
  UPDATE` on the membership), and never locks `tenants` beyond the `KEY SHARE` its foreign keys take: `keep_an_owner`
  locks memberships, then tenants.
- A membership is never deleted by the app. Removing someone sets `role = 'removed'` and `removed_at`
  (ZIF-112); the row stays because bookings and their history reference it. The app role has no `DELETE` on
  `memberships` (0052, ZB-10), no `INSERT` (sign-up and invites create memberships in their definer functions), and
  `UPDATE` of only `role`, `removed_at`, `display_name` (0054) and `keeps_access` (0104): a new column the app sets
  needs its own column `GRANT`. Only `ziftbook_migrate` changes a removed membership's `role` or `removed_at` (a
  trigger, 0056): bringing one back is `accept_invite`'s. A new read of `memberships` decides: active (filter
  `role <> 'removed'`, inside the locking statement when it locks) or history (no filter). History names a member by
  `memberships.display_name` (or a booking's `worker_display_name`); the account's name is only a fallback for a live
  member, because a business reads a person's account row only while they are a live member (the `users` policy, 0055,
  ZB-32). A read reached through a session needs none: `ck_sessions_role` and the sessions foreign key keep a
  session's membership live. Never infer owner from `role <> 'worker'`; compare to `'owner'`. A new table referencing
  memberships with `ON DELETE CASCADE` also needs a line in `members.remove`, which deletes what the cascades used to.
- The business's responsible person is derived, not stored: its oldest live owner (`ORDER BY memberships.id`).
  Nothing reads it yet. It is the creator only while they stay an owner: 0045's revive keeps a removed member's old
  `memberships.id`, so a returning creator who is made owner again becomes the oldest owner again.
- A column private to one member, such as `time_off.reason`, is redacted in SQL for every other caller; public or
  customer-facing endpoints never select it.

`tests/test_tenant_schema.py` fails for a table with `tenant_id` that is not isolated (forced row-level security),
and for a foreign key between tenant-owned tables that does not pair `tenant_id`. Exempt on purpose: `jobs` (global,
claimed across tenants), `sessions` (how the tenant is found), `platform_audit_events` (global; its `tenant_id`
names the business a platform admin acted on) and `contact_email_senders` (ZIF-232; counts the businesses that
mailed one inbox, across them, and is swept a day after use).

`tenants` is the root table: it isn't isolated with `enable_tenant_isolation` and has no row-level security of its
own.

- The app role may only `UPDATE (name)`: a business is created by `complete_sign_up`. A migration's `REVOKE` must
  run before its column `GRANT`, or the revoke wipes the grant too.
- With no RLS, any `UPDATE` on `tenants` must filter `WHERE id = current_setting('app.tenant_id')::uuid` itself.
- `country` and `currency` change only through a `SECURITY DEFINER` function; a business is deleted only as
  `ziftbook_migrate`.

`users` is global, with row-level security that is enabled but not forced: the app role sees a user only through a
membership in the current tenant, and only the columns `id`, `email`, `locale` and `name`; it can never insert,
change or delete one (no `INSERT`, `UPDATE` or `DELETE`).

- The app role's `SELECT` on `users` is a column list (0057, ZIF-146): a new column the app reads needs its own
  `GRANT SELECT (column)`. Never grant table-level `SELECT` again, and never grant `phone`: a person's phone reaches
  a business only through their own booking. `phone` is never unique (a duplicate error would tell who holds a
  number). `tests/test_migrations.py` pins the grant.

- Accounts are created only by `complete_sign_up`, `complete_setup`, `accept_invite` and `complete_account_sign_up`
  (ZIF-146: a person's own account, with no business and no membership).
- Never add an INSERT, UPDATE or DELETE policy on `users`; changes to a person's account go through functions owned by
  `ziftbook_migrate`. `ziftbook_migrate` sees every user, including in data migrations.
- A view over `users` needs `WITH (security_invoker = true)`, or it shows every user.
- Create memberships only in trusted flows (sign-up, invites), never from a `user_id` the client sends: the foreign
  key to `users` is checked with row-level security bypassed.

Passwords, sign-in tokens and account sessions live in tables the app role can't read or write
(`password_credentials`, `email_tokens`, `account_sessions`). The app reaches them only through `SECURITY DEFINER`
functions owned by `ziftbook_migrate`:

- Every such function declares `SET search_path = pg_catalog, public, pg_temp` (pg_temp last, or a caller's temporary
  table can stand in for a real one) and is revoked from PUBLIC. `tests/test_password_auth_db.py` checks both.
- None changes a password without a token.
- Minting a token is the worker's alone: `mint_email_token` (the hash an emailed link carries) is granted to
  `ziftbook_worker` (0049) and not to `ziftbook_app` (0051), so a worker that connects as `ziftbook_app` sends no
  sign-up or reset link (ZB-08). Likewise only `ziftbook_worker` may set an invite's `token_hash`; the API may only
  clear it, on a resend (the `invites_token_hash_by_worker` trigger, 0053).
- The `sign_in` policy lets `ziftbook_migrate` read memberships across tenants only while `app.sign_in` is `on`. A
  function that relies on it sets and restores `app.sign_in` itself; any other definer function that reads memberships
  must clear it, because a caller can set it. The same holds for every flag a policy opens to `ziftbook_migrate`
  (`app.audit_review` on `audit_events`, `app.stripe_webhook` on `payment_accounts`): `tests/test_password_auth_db.py`
  lists every definer that reads such a table without its flag, and pins the flags themselves.
- `complete_sign_up`, `accept_invite`, `complete_account_sign_up`, `set_own_name` and `set_own_profile` are the only
  writers of `users.name` (the app role has no UPDATE policy on `users`). `set_own_name` names a person who has none
  (legacy accounts only) and also fills the `display_name` of every business of theirs where it is unset, including
  one an owner had cleared. `set_own_profile` (ZIF-146) changes the session holder's own name and phone and never a
  `display_name`: a business sees a changed account name only where it has no display name of its own.
- An account session (`account_sessions`, 0057, ZIF-146) is a person's, not a membership's: it has no tenant, and no
  console route ever authenticates with it (`auth.resolve` reads only `sessions` and the `__Host-session` cookie). It
  is reached only by hash (`resolve_account_session`, `end_account_session`, `set_own_profile`), never by user id.
  Every sign-in that starts a business session also starts an account session (`auth.start`), except for a platform
  admin, who gets none (granting admin ends the person's account sessions, and no account session answers for an
  admin); every sign-out ends both kinds on that browser; signing out everywhere, a password reset and
  erasure end both kinds of that person. The account session a console sign-in starts is bound to that business
  session (`account_sessions.started_by`): it ends with it, by its sign-out, expiry, the member's removal or a
  role change, so a shop's shared device keeps no member's personal session past their console session. One the
  person starts on the booking page is not bound.
- `start_account_session` trusts the API's password check, as `start_admin_session` does: the database cannot check
  a password. An app role running SQL of its own could therefore:
  - read a hash with `account_by_email`, start an account session for anyone but an admin, and through it read and
    change that person's name and phone;
  - end anyone's account sessions, by passing `end_account_sessions` a business session's hash, which it can read
    from `sessions` (a denial of service, no data).
  - put a booking into anyone's cross-business history, by inserting it with `booked_as` set to them (it could
    already insert bookings in any business; showing one in that person's own history is new).
- Lock order for every writer that touches more than one of these: `password_credentials`, then `sessions`, then
  `account_sessions`, then `clients`. `reset_password` follows it; signing out everywhere locks the person's business
  sessions before it ends their account sessions (`auth.EVERY_SESSION`); a sign-in locks the stored hash
  (`password_unchanged`), then ends this browser's old business session, then writes account sessions; a booking locks its proving session before `find_or_create`. Two
  writers taking two of these in opposite orders deadlock, and the loser answers 500.

## Client records

A business's clients (`clients`) are the business's own copy of a person's name and contact details, not a view of
that person's platform account (ZIF-99).

- The copy is never read live from `users`. No table owned by a business may join to `users`, and `clients.user_id`
  carries no foreign key and no index on purpose: a foreign key check bypasses row-level security, so the constraint
  alone would tell a business whether an account id exists. A pointer left dangling by a platform erasure is correct.
- Name and contact only: never a postal address.
- An erased client (ZIF-58) is a tombstone: `erased_at` is set, `name` is `''` (it stays `NOT NULL`, so no release
  ever reads NULL), and `user_id`, `email`, `phone`, `locale` and both notes are NULL (`ck_clients_name_or_erased`).
  The row stays, so its bookings and payments keep their foreign key. The `clients_erased_final` trigger refuses any
  UPDATE of an erased row, `ziftbook_migrate`'s included: an erasure is never undone and its time never rewritten.
  Nothing new attaches to an erased client: the `bookings_client_not_erased` and `consents_client_not_erased`
  triggers refuse an INSERT naming one (`clients_erased_children`), reading the client `FOR SHARE` so an INSERT racing
  an erasure waits for it.
  Only the erase function writes `erased_at`: the app role's `INSERT` and `UPDATE` on `clients` are column lists
  without it (0063), so a column added later that the app writes needs its own `GRANT INSERT (column)` or
  `GRANT UPDATE (column)`, or every client write fails. A backfill `UPDATE` of `clients` (a migration or a runbook)
  filters `erased_at IS NULL`: the trigger refuses the first erased row, and CI has none, so it would fail in
  production.
- An erased client leaves the console. A read that offers a client to act on filters `erased_at IS NULL`: the client
  list and search skip it, `PATCH` and consents answer 404, and booking it answers 422 `unknown_client`. Nothing
  makes an erased client's booking live again: a statement that moves a booking (`MOVE`, `RESCHEDULE`,
  `PENDING_MOVE`) carries `bookings.CLIENT_NOT_ERASED` as a qualifier, and so must any new one. A read that
  shows a booking keeps it and says `client_erased: true` with `client_name: ""`, the permanent pinned contract
  (`app.errors.CLIENT_NAME`). A writer that reads a client before writing next to it either locks the row (`FOR
  SHARE` or stronger, with the filter, as the consents route and the booking mail job do), or holds the tenant booking
  lock, which every erasure takes first (as the merchant booking does): a foreign key's `KEY SHARE` does not wait for
  an erasure in flight. The team gets no booking mail about an erased client's booking.
- Erasure is one function, `erase_client_core(client, announce)` (0064, owned by `ziftbook_migrate`, executable by no
  other role): in the current business only, with the business named in every statement besides row-level security, it
  marks the client erased and blanks its fields, blanks what the client typed on its bookings (`client_name`,
  `client_phone`, `client_message`), the merchant's `decline_message` and the `checkout_hash`, blanks the address and
  browser on the client's own booking events (the team's keep theirs), and deletes the client's consents and its
  bookings' manage links. Its caller holds the tenant booking lock first, as every booking writer does; the core reads
  `pg_locks` and refuses otherwise. It changes no booking status: the caller ends live bookings first, in the same
  transaction, and the core refuses a client that still has one. The app role reaches it only through
  `erase_client(session hash, client id)`, which refuses unless the hash is a live owner session of this business.
  `tests/test_client_erasure_db.py` classifies every column of `clients`, `bookings`, `booking_events`, `consents`,
  `booking_links` and `booking_payments` (blank, delete, keep, status), so a new column of those tables fails it until
  it is classified there and, if it holds the person, erased by the core. The same file lists every table that reaches
  `clients` or `bookings` by foreign key, directly or through another such table, and every `client_id`, `booking_id`
  or `recipient_id` column, keyed or not, so a new table that points at a client fails it too until it is classified
  or allowed there with its reason. Those tables, and `client_erasure_holds`, have no policy but `tenant_isolation`.
  What keeps the core in one business is the clients lookup's tenant predicate: a client id is global, every dependent
  row reaches its client through a composite foreign key, and the core stops when the id is not this business's; the
  predicates on the dependent statements are defence in depth.
- `client_erasure_holds` keeps an erased client's email and locale: the only way to tell the client about a
  cancellation or a failed refund. The core writes one when the client has an address and either `announce` is true
  and the erasure ended one of its bookings, or `client_hold_needed` is true, whatever `announce` says. That rule
  lives in 0078 (which edits only this condition in the stored core), and the hold's purge calls the same
  function: money still owed an answer (`client_money_owed`: unsettled with work left for the settle pass, or a failed
  refund), a refund settled in the last 7 days (one can still fail at the bank), or one of the client's
  `mail.HOLD_TEMPLATES` emails still to be sent (given up only once its last lease has run out). An
  owner's erasure and an account deletion pass true; re-applying an erasure after a restore passes false (the
  cancellations were announced the first time; a refund that fails later must still reach the client). A CHECK keeps
  `purge_after` at most 31 days after `created_at`; the worker deletes the hold by then. Only the core writes it; the
  app role can neither read nor write it; the worker reads and deletes it. The booking mail job sends an erased client
  only the templates in `mail.HOLD_TEMPLATES`, none of which carries a manage link, to the hold's address in its
  locale, replying to the business's `contact_email`; anything else to an erased client, and everything once its hold
  is gone or past `purge_after`, is skipped. A `booking_cancelled` goes through a hold only when the erasure made the
  cancellation (its event gives `client_erased` or `account_erased`; never `erasure_reapplied`, since after a restore
  the client was told the first time) or the team made it before the erasure (its mail still queued):
  the team cancelling a booking the erasure kept, afterwards, mails nobody. Hold
  mails count against no quota, neither the business's client-mail quota at enqueue nor the per-recipient one at
  send: they are bounded by the hold's lifetime and by real events, and a dropped one would be the person's only
  notice. A refund Stripe refuses or fails enqueues `booking_refund_failed` once per failure told (keyed
  on its `refund_failed` event), only when the client is erased: it goes through a hold or not at all. The worker's
  sweep timer (`erasure_holds.sweep`, before the booking sweep, under each business's booking lock) deletes a hold
  once `client_hold_needed` is false, and at `purge_after` whatever is left. Every caller of the erase core also calls `erasure_holds.enqueue_purge` in its transaction, with
  the time the core returned: an `erasure.hold_purge` job due at the purge date, never skipped however late the worker
  runs it, so the date holds even while the sweep fails for another business.
- The hold's legal basis. The business is the controller of its client records and ziftbook its processor. While money
  is owed, a refund settled in the last 7 days or a refund failed, the address is kept under Art. 17(3)(b): erasure
  does not apply where the data is needed to comply with a legal obligation, here to refund the person and tell them
  when the refund fails. For a cancellation with nothing owed, Art. 17(3)(b) does not apply. There the basis is the
  controller's documented instruction to ziftbook (Art. 28(3)(a)) to carry out the erasure in full, telling the
  person their appointments are cancelled as its last step, on the controller's legitimate interest (Art. 6(1)(f))
  in not leaving someone to come to an appointment that no longer exists. That covers minutes, until the
  cancellation emails are out. `[OWNER: legal basis to confirm]` Purpose limitation: the address serves only
  `mail.HOLD_TEMPLATES`, a `booking_cancelled` only for the erasure's own cancellations, and nothing else reads it.
  The erasure warning, the privacy notice and the DPA say what is kept (email and locale), for what (these notices),
  for how long (until nothing is left to tell, at most 31 days), and that a reply reaches the business.
- A client row links to an account (`clients.user_id`) only through that person's own proven booking at that
  business (ZIF-146): `find_or_create`'s REFRESH fills a NULL `user_id`, never relinks, and nothing links by email.
- Marketing consent (`consents`) is per business. Nothing writes a platform-level consent, and one business's consent
  never grants another anything.
- `consents` is append-only: one row per grant or withdrawal per purpose, holding the exact text shown and its policy
  version. The app role has `SELECT` and an `INSERT` limited to a column list, so it can neither edit a row nor
  backdate one. As with `audit_events`, a column added later needs its own `GRANT INSERT (column) ON consents TO
  ziftbook_app`, or every consent write fails, not only writes of the new column.
- A consent a member records for a client (`source = 'merchant'`) stores no `ip` or `user_agent` (ZIF-156): they
  would be the member's, not the client's, and the member's own `consent_recorded` audit event already keeps them.
  The route passes neither (`tests/test_clients_api.py` fences it), and `ck_consents_merchant_no_origin` refuses them
  (0096, NOT VALID until the next release validates it; 0097 cleared the existing rows). Until then a `BEFORE
  INSERT` trigger also drops them, for the older release still running during the deploy; the next release's
  contract migration drops it. Only a consent the client gave online (`booking_page`) keeps its address and
  browser, as its proof.
- The wording and the version stored with a consent come from the server (`app.clients.CONSENT_TEXTS`). An unknown
  version is a 422, and so is a known version that publishes no wording for a purpose the caller named. A caller
  never supplies the text it claims to have shown.
- `app.clients.find_or_create` refreshes the copy from what a booker typed **only when the booker is authenticated as
  that address's own account (`refresh=True`); every other caller fills blanks only**, and its docstring is the one
  home for what that costs and for the duties it puts on the route that calls it. Read it before writing that route.
- A person's history across businesses (`own_bookings`, ZIF-146) lists only bookings their own account placed
  (`bookings.booked_as`), keyed by their account session hash and never reachable with a business session. It walks
  the businesses and reads each under its own tenant isolation: no policy widens what any role can read.
- A business never finds a platform user it has no relationship with: nothing a business's session can reach
  answers by email or name across tenants (`account_by_email` does, but only for sign-in (business, account and
  admin) and invite lookup and acceptance, which need a password or an invite token). `tests/test_directory_ban.py` pins the `users` policies, every SECURITY
  DEFINER function the app role can execute, and the views over `users`, so widening any of them is a deliberate
  test change.

## Erasure operations

### The erasure ledger

A restore rewinds the database, so every erasure made after the restore point would come back, its `client_erased`
audit event with it. The erasure ledger (`app/ledger.py`, ZIF-58) keeps the record where a restore cannot reach: one
object per erasure in a dedicated bucket (`ZIF_ERASURE_LEDGER_*`), keyed
`erasures/<yyyy>/<mm>/<dd>/<erased_at>-client-<client id>.json`, holding `v`, `kind`, `tenant_id`, `client_id` and
`erased_at` and nothing else: never a name, an address or anything a person typed.

A Google Calendar link (ZIF-65) is ledgered the same way, one object per step, never overwritten:
`erasures/<yyyy>/<mm>/<dd>/<at>-calendar_connection-<connection id>-<generation>-<phase>.json`, holding `v`, `kind`,
`tenant_id`, `connection_id`, `generation`, `phase` and `erased_at`. `disabled` is the disconnection (or the member's
removal): busy times and the account identity erased, the refresh token kept to revoke it at Google
(`calendar_lifecycle._disable` calls `ledger.enqueue_calendar` in its transaction). `purged` is Google's confirmed
revocation, the token gone. `disabled` is never proof that Google revoked anything.

- A link's generation only goes forward, and a link goes live again only at a new one (0116's trigger): the ledger
  and `reapply` tell links on one row apart by it. The revoke task writes `purged` with the row's `revoked_at`, at
  the generation it revoked, in the transaction that sets `revoked`. A reconnect re-enqueues the old generation's
  steps in its own transaction before it clears `disconnected_at` and `revoked_at` (the job keys make a repeat a
  no-op): backfill reads those columns, and a live row has neither. A `revoked_at` older than `disconnected_at` is
  an earlier generation's (a row restored revoked, moved to the ledger's generation): backfill ledgers no purge
  for it. The disconnect route and a member removal with a live link call `ledger.require()` first, as every
  client erasure route does (slice 6).
- New payload, existing job kind: a worker older than this cannot write a calendar entry (the job gives up, and
  backfill re-queues it). No live link exists before release B (design §8), which waits until every worker is newer.

- An erasure calls `ledger.enqueue(db, tenant_id, client_id, erased_at)` in its own transaction (an outbox: the entry
  exists only for an erasure that committed). The worker's `erasure.ledger` job writes the entry. The key is
  deterministic and the write is conditional, so a repeat, a racing run, or the bucket lock refusing an overwrite is
  success when the entry is there.
- Only the worker holds the writing key (object read and write: it looks before it writes). The operator's `reapply`
  pod holds a read-only key, and `backfill` none.
- No synchronous write: it would hold an outbound call under the tenant booking lock. The residual window is an
  erasure committed but not yet ledgered (normally seconds) followed by the loss of the database.
- Retention: **14 days**, a bucket lock rule of 14 days on `erasures/` and a lifecycle rule that deletes an entry after
  15. The ledger has to outlive the oldest backup that can still be restored, by the one-hour `--since` margin and
  some slack. The production backups (set up in the infrastructure repository) are
  a nightly logical dump, kept 8 days, with a replaced version kept 1 more day and no point-in-time recovery, so the
  oldest restorable backup is at most 9 days old: 14 days covers it with 5 days of slack, and matches the privacy
  notice's "backups are deleted within two weeks". Change the backup retention and you change this one first: never
  restore from a backup older than the ledger's retention minus an hour, or erasures come back with no error. The
  ledger is personal data itself (pseudonymous ids), so it is kept no longer than that (storage limitation).
- An `erasure.ledger` job that gave up (ERROR `job gave up`, alerted) leaves its erasure out of the ledger. Re-write
  the missing entries with `python -m app.ledger backfill --since <the job's erasure time, or earlier>`, run like
  `reapply` below but with **no** ledger key: it reads every business's `clients.erased_at` (never the audit events)
  and queues one `erasure.ledger` job per client erased since, keyed for that run, so the worker writes what is
  missing (`written: false` for an entry already there). It logs `ledger backfill queued` (`queued`). After a
  reapply, a backfill also writes a second entry for each re-erased client (the core stamped a new time): harmless, a
  later reapply counts it `already_erased`.

### Before deploy (each environment, staging first)

Record the results in the deploy ticket. All of it lives outside the code, which cannot check it (R2's bucket lock is
not visible through the S3 API).

1. With the worker's key, one ledger write lands (`erasure ledgered`, `written: true`), and a second PUT to the same
   key with `If-None-Match: *` is refused (412): R2 honours the conditional write.
2. A plain PUT over that key, and a `DeleteObject` of it, with the worker's key, are both refused while the lock
   applies.
3. With the operator's read-only key, a list and a GET work and a PUT is refused.
4. With the photo buckets' key, any request on the ledger bucket is refused (AccessDenied).
5. The worker's startup line says `erasure_ledger: "on"`, and the API's too.

### Restoring the database

Mandatory for every restore of the production or staging database. Skipping step 3 brings erased clients back.

1. Scale the API and the worker to zero. The worker must not run before step 3: restored reminder and booking mail
   jobs would mail clients who were erased after the restore point. `reapply` refuses to run while either is
   connected, or while another `reapply` runs.
2. Restore, and run the migrations if the release needs them. Never restore from a backup older than the ledger's
   retention (14 days) minus an hour.
3. Re-apply the erasures the restore undid: `python -m app.ledger reapply --reason "<incident or ticket id>"` (an id,
   never a person's name: it is kept in `platform_audit_events`). Run it as `app.admin` runs: from the migrations
   image, in a short-lived pod with `ZIF_MIGRATE_DATABASE_URL`, `ZIF_S3_ENDPOINT`, `ZIF_ERASURE_LEDGER_BUCKET` and
   the ledger's **read-only** key (`ZIF_ERASURE_LEDGER_ACCESS_KEY_ID`, `ZIF_ERASURE_LEDGER_SECRET_ACCESS_KEY`), never
   the worker's; without them it exits 2 and names them.
   - It reads the whole ledger by default (an entry already applied is counted and left alone). `--since <restore
     point - 1h, ISO 8601 with its offset>` narrows it. A `--since` later than everything the restored database holds
     is refused (exit 2), and so is a listing that holds none of the erasures the restored database itself records
     in the window (from `--since`, or over the last 14 days without it; exit 1: a wrong bucket or key, another
     environment's included).
   - An entry it cannot apply (unreadable, of an unknown version or kind, a body that is not the erasure its key
     names, or dated in the future) stops the run before anything is applied, each logged as ERROR `ledger entry
     refused` with its `key` (or `sha256:<hash>` of a key that holds more than ids). The bucket lock keeps it, so
     inspect it (`aws s3api get-object --endpoint-url <the S3 endpoint> --profile
     <read-only> --bucket <bucket> --key <key> -`) and, when it is not an erasure, run again with `--skip-key <the
     logged key>` (repeatable; recorded in the audit event).
   - After a security incident, list the entries since the suspected compromise first, and skip those the incident
     made: a restore cannot undo an erasure an attacker made, and a forged entry would erase a real client.
   - For each entry, in erasure order, it takes the business's booking lock, ends the client's bookings that the
     erasure ended (live at the erasure's time, so one that has started since ends too: cancelled by the merchant, a
     checkout expired, each with an event whose reason is `erasure_reapplied` and no actor), queues a settle job for
     each that holds money, and runs `erase_client_core(client, false)` (the cancellations were announced the first
     time; a contact hold is kept only while money is still owed). No owner is mailed: the owners were told at the
     erasure, and the restore is the operator's to announce. Every statement names the business, and a core that
     erases nothing stops the run. A restored server whose clock is behind the ledger's erasure times by more than a
     moment can make the core refuse a booking as still live: fix the clock and run again.
   - Everything goes in one transaction with one `erasure_reapplied` platform audit event: on exit 1 nothing was
     applied; fix the cause and run it again. Its `erasures reapplied` line names the `bucket` and gives `entries`,
     `reapplied`, `already_erased`, `absent`, `cancelled`, `skipped` and `paid_ended`. Check that the bucket is the
     environment's, and that `entries` is the number of objects the ledger holds (`aws s3 ls --recursive
     --endpoint-url <the S3 endpoint> --profile <read-only> s3://<bucket>/erasures/`)
     whose time, in the key, is at or after `--since` (all of them without it), less the skipped among those:
     `entries` counts the client entries, `calendar.entries` the calendar ones.
   - Calendar entries come after the clients, in time order, each under its business's booking lock. A link the
     restore brought back live goes to `revocation_pending` at the ledger's generation, its busy times, identity and
     OAuth attempts erased and its revocation due; a `purged` entry also drops the refresh token (`revoked`). A row
     already at a later generation is a later link and is left alone. Entries that contradict each other (one link
     in two businesses, purged before it was disabled) are refused by name, as an unreadable one. The window check
     also wants the listing to hold one of the disconnections the restored database records in it. A link purged twice is
     a contradiction too; disabled twice is not (a purge reapplied without its `disabled` entry tombstones at the
     purge's time, and a backfill then ledgers that time).
   - A row the restore brought back already `revoked` takes the ledger's generation. With a `disabled` entry and no
     `purged` one it is counted `unrevocable` and logged as ERROR `calendar grant not revocable after a restore`
     (`connection`): that link's token was never in the backup, so Google may still hold the grant. The account
     holder removes the app's access in their Google account (design §7's escalation). Any link connected after the
     restore point is lost the same way, unrecorded: its member reconnects.
   - Every link not revoked is then reset: a `fresh` one goes `stale` (a snapshot as old as the backup must not
     reopen booking), leases are dropped, and every sync and revocation is due. `calendar` in the `erasures
     reapplied` line counts `entries`, `disabled`, `purged`, `already`, `absent`, `unrevocable` and `restaled` (the
     links reset, the ones just tombstoned included).
4. Start the worker (settle runs the refunds and releases), then the API.
5. Resolve every held refund. Settle never pays a booking that a reapply ended, and that was charged before the
   erasure, more than Stripe already shows, because a restore can lose how it really ended: the client's own
   cancellation with less back (or nothing back, which Stripe never shows) looks the same from the restored rows,
   and in Stripe, as an erasure whose 100% refund had not run when the database was lost. It flags the shortfall
   (`refund_failed_at`, "refund failed" in the console), logs ERROR `refund held after a reapply` (`tenant_id`,
   `booking_id`, `intent`, `amount_minor`), and mails nobody; the code makes no choice either way. A payment
   charged after the erasure (a checkout the reapply expired, completed at the bank anyway) is not held: it is
   refunded in full. `paid_ended` in the `erasures reapplied` line lists the bookings that may be held (paid, or
   with an open payment that may have been paid before the erasure); a held refund can appear days later for a
   slow payment method, so the ERROR lines are the list, and in each business the flagged ones are:

   ```sql
   BEGIN;
   SELECT set_config('app.tenant_id', '<tenant id>', true);
   SELECT p.booking_id, p.intent_id, p.amount_minor, p.refunded_minor FROM booking_payments p
   WHERE p.tenant_id = '<tenant id>' AND p.refund_failed_at IS NOT NULL
     AND EXISTS (SELECT 1 FROM booking_events e WHERE e.tenant_id = p.tenant_id
                 AND e.booking_id = p.booking_id AND e.details ->> 'reason' = 'erasure_reapplied');
   COMMIT;
   ```

   For each, decide from the evidence of what happened between the restore point and the loss, which the restored
   database no longer holds:
   - the platform's logs for that period: `payment refunded` for the intent (its `pct`: 100 is the erasure's refund,
     less is the client's own cancellation), `client erased` for the client, the settle and email jobs' lines for the
     booking;
   - the pre-restore database's `booking_events` and `audit_events` for the booking, when that database still exists
     (a `cancelled_by_client` event with its `refund_pct`, or a `cancelled_by_merchant` event with the reason
     `client_erased`);
   - Stripe's own history for the intent (a refund, its amount and time);
   - the business's own record: its team's booking mails and what its owner knows of the booking.

   Owed (the erasure's refund): refund the shortfall in Stripe; the refund event clears the flag. Not owed (the
   client's own cancellation, shown by the evidence): clear the flag, in that business:

   ```sql
   BEGIN;
   SELECT set_config('app.tenant_id', '<tenant id>', true);
   UPDATE booking_payments SET refunded_minor = <what Stripe refunded>, refund_failed_at = NULL
   WHERE tenant_id = '<tenant id>' AND booking_id = '<booking id>';
   COMMIT;
   ```

   When the evidence does not decide: `[OWNER: default when the evidence does not decide; recommended: refund]`.

What it cannot bring back: an erasure committed but not yet ledgered when the database was lost (normally seconds;
an `erasure.ledger` job that gave up raised an ERROR alert at the time, and `backfill` queues it again while the
database that holds the erasure is still there).

## Bookings

A booking holds one worker for one interval, and **the database is what makes that exclusive** (`ex_bookings_worker_overlap`,
migration 0026), not any code path. A race in a route somebody forgets to guard cannot double-book.

- **Every booking writer takes `SELECT pg_advisory_xact_lock(51, hashtext(current_setting('app.tenant_id')))` as the
  first statement of its transaction, before anything else.** An `EXCLUDE` constraint has no speculative-insertion
  path, so two concurrent inserters of the same interval can each wait on the other: measured at about 9% of losers
  deadlocking rather than conflicting, and a deadlock arrives as `OperationalError`, aborts the whole transaction, and
  cannot be recovered by `ROLLBACK TO SAVEPOINT`. Keyed on the tenant alone — a late-evening booking ends on the next
  local day, and an "anyone" booking has no worker yet. The key space is the ticket number, as `app/schedule.py:229`
  already does with `105`.
- **The API waits at most 5 seconds for any lock** (`lock_timeout` on its engine, `app/main.py`, ZIF-114), then the
  statement fails as `OperationalError` (55P03), which every route answers as `503 busy`. Hold the tenant lock only
  for database work, never across an outbound call, so a queue of bookers clears well inside that. The engine's
  `connect_args` replaces any `options` in `ZIF_DATABASE_URL`. The worker has no `lock_timeout`; its
  `statement_timeout` (30s) bounds its waits.
- **The API has at most 15 database connections for its 40 request threads** (`POOL_SIZE` 5 plus `MAX_OVERFLOW` 10
  in `app/main.py`, ZB-16). A request that finds none free waits at most 5 seconds (`POOL_TIMEOUT`), then is answered
  `503 busy`. The server ends an API or worker transaction left idle for a minute
  (`idle_in_transaction_session_timeout`), so slow work runs outside a transaction: outbound calls, and a service
  photo's decode and store (`app/services.py`). Keep new slow work there too.
  Raising the pool means checking it against Postgres' `max_connections` together with the worker's 21.
  Outside the pool, `/api/health/dependencies` opens at most one short-lived connection per `PROBE_TTL` (5 seconds)
  per API process, closed when the probe ends (ZIF-160).
- **One address has at most 2 rate-limiter calls in flight per API process, and one IPv6 /48 at most 8**
  (`limits.hit()`, ZIF-264): a flood from one address no longer queues on its rate-limit row until the pool is
  full. Past that, `hit()` answers 429 `rate_limited` with no database work (counted in
  `ziftbook.limiter.at_cap`). It bounds calls inside `hit()`, not connections: a route that already holds a
  transaction (`invites.create`) holds two while its call runs, and work before a route's first limit (the
  public booking's session lookup) is not capped. **Residual:** many addresses together can still fill a
  process's pool (8 IPv4 addresses, or two /48s, waiting on locks are 16 calls). That bound lives at the edge,
  in the edge's rate-limit rules (ZIF-219), not here.
- `booking_holds` (migration 0034) is unused since ZIF-158: nothing reads or writes it, and a later owner-gated
  migration drops it.
- The constraint's predicate is the four **occupying** statuses. That set lives in three places — the predicate,
  `app.availability.OCCUPYING`, and `ck_bookings_status` — and `tests/test_bookings_db.py` fences all three against
  each other. Changing it later takes `ACCESS EXCLUSIVE` and a full gist rebuild: there is no
  `ADD CONSTRAINT ... USING INDEX` for an exclusion constraint.
- The predicate cannot mention `now()` (an index predicate must be `IMMUTABLE`). The expiry carve-out therefore lives
  in `app.availability.booked()` alone, and a booking transaction expires stale pendings in one statement before
  inserting; that statement (`EXPIRE`) also writes each booking's `expired` event. The worker runs the same statement
  per tenant, under the tenant lock, every 300 seconds (`bookings.sweep`). A sweeper is housekeeping, never
  correctness.
- **The constraint is only half of it.** It catches an overlap with a live booking and nothing else: not a buffer
  tail, not opening hours, not the worker's hours, not time off, not the slot grid, not `min_notice`, not the
  horizon, not an unassigned worker, not an archived service. A write path re-derives the posted start **through
  `member_slots` itself**, never through a second validator — two implementations of "is this bookable" drift, and
  the drift is the bug.
  The one deliberate exception is the merchant's `override` on `POST /api/bookings` and `/reschedule` (ZIF-57): a
  member may book or move onto a start the grid does not offer (a walk-in, a favour after hours), so those skip
  `member_slots` by design and the exclusion constraint is the only backstop.
- Any transaction that inserts a booking takes its locks in this order: `services ... FOR SHARE` (mandatory —
  archiving takes `FOR NO KEY UPDATE` and the foreign key only `KEY SHARE`, so the key alone lets a booking land on a
  concurrently archived service), then `clients.find_or_create`, then the expiry `UPDATE`, then the savepoint and the
  insert. Postgres `now()` comes from that first row and is the whole transaction's clock.
- `find_or_create` runs **before** the savepoint, once: `ROLLBACK TO SAVEPOINT` releases the row lock that makes
  `max_pending_per_email` exact.
- The evidence snapshot (service name in every language, price, duration, the cancellation policy **text**, source,
  the auto-confirm setting, the worker's display name) is on the booking. **Client personal data is not**: it stays
  in `clients`, reached by `client_id`, so ZIF-58 keeps one tombstone. The exceptions are what the booker typed
  (`client_name`, `client_phone`, `client_message`, 0041), the merchant's `decline_message` to a client they declined,
  and the `checkout_hash` that maps the client's browser to the booking: the erase core sets each to NULL (0064), and
  a new column of that kind joins its list and the catalog in `tests/test_client_erasure_db.py`, as ZIF-146's
  `booked_as`, a key back to the account, will. The service's buffer is **not** snapshotted —
  a buffer is a scheduling rule, not evidence. The cancellation policy is snapshotted as text and carries **no
  version**: a version is only useful for re-reading a policy at cancellation time, which ZIF-5 rejects. The
  `policy_version` on `booking_events` is a different key — the consent wording version, into
  `app.clients.CONSENT_TEXTS` — and the two are never unified.
- `booking_events` is append-only by privilege, like `audit_events` and `consents`: a column added later needs its
  own `GRANT INSERT (column) ON booking_events TO ziftbook_app`, or **every** event write fails, not only writes of
  the new column.
- `bookings` grants `INSERT` and `UPDATE` by column (migration 0047): the app role inserts only what `place()` /
  `INSERT_BOOKING` names (the one insert, for public and merchant bookings alike) and updates only what a route
  sets, so the evidence, `id` and `created_at` are write-once. A column added later needs its own
  `GRANT INSERT (column)` if `place()` / `INSERT_BOOKING` writes it, or **every** booking insert fails, and
  `GRANT UPDATE (column)` only if a route changes it. A settled booking never becomes `pending` again, and an
  `UPDATE` never moves a booking into `awaiting_payment`, which only placement (the `INSERT`) sets (the
  `bookings_status_to_pending` trigger).
- `bookings.booked_as` (ZIF-146) is the account whose live session proved the booking, written only by `place()`
  from that session (re-confirmed `FOR KEY SHARE` inside the booking transaction), never from a body; NULL for a guest
  or a merchant. It is personal data (it maps a booking to a person): no merchant route selects it and no response
  schema carries it; only the person's own history (`own_bookings`) reads it. The app role may `INSERT` it, never
  `UPDATE` it. A proven booking whose session ended after step 0 is refused, so nothing is written under an
  identity that is gone.
- The public booking POST writes **no** `audit_events` row: the requester is the data subject, and `auth.record`
  stamps their address into a table with no foreign keys that outlives erased people.

## Audit log

`audit_events` records who signed in, out, or reset a password, when a business was created, and when a person gave
their name (`user_name_set`, never with the name in its details), so after an incident
we can show which businesses were not affected.

- The app role can add events and read its own business's. It can never change or delete one, or set `id` or
  `created_at`.
- An event belongs to the business of the transaction it is written in. The database refuses any other `tenant_id`.
  Events written outside a business (failed sign-ins, password resets) belong to none, and the app can't read them.
- Add an event with `auth.record(session, request, action, actor_user_id=..., target=..., details=...)` in the
  transaction of what it records, after adding the action to `auth.Action`. `details` holds what changed. When the business is only found inside that
  transaction (a session's, a new one), call `join_tenant(session, tenant_id)` first.
- Never write passwords, tokens, token hashes, cookie values or emails. `details` holds what an event changed
  (a setting's old and new value), which the business's owner reads, so never personal data either. `target` names what the event is about
  (`user:<id>`).
- It is one of two tables with a `tenant_id` that is neither `NOT NULL REFERENCES tenants` nor set up with
  `enable_tenant_isolation` (the other is `platform_audit_events`, below): events outlive removed businesses and
  erased users, and some belong to no business.
- Operators read every event as `ziftbook_migrate`, in a transaction:
  `BEGIN; SET LOCAL app.audit_review = 'on'; SELECT DISTINCT tenant_id FROM audit_events WHERE created_at > ...;`
- The app role can set `app.audit_review` too. A definer function owned by `ziftbook_migrate` that reads
  `audit_events` must clear it first, or it shows the caller every business's events. The same holds for
  `app.retention_sweep` (0073), which opens the events past their retention to `ziftbook_migrate` for the worker's
  sweep: any other such definer sets it to `''` before its first read, and no `SECURITY INVOKER` function owned by
  `ziftbook_migrate` reads `audit_events` (a definer calling one would inherit the flag). `tests/test_retention_db.py`
  checks both.
- A new column on `audit_events` needs its own `GRANT INSERT (column) ON audit_events TO ziftbook_app`, because the
  table's INSERT grant lists columns. Its migration must be applied **before** the app that writes it: `record`
  names every column, so a new app against the old schema fails on every event, not only the new one.
- The worker's retention sweep (`app/retention.py`, ZIF-235) deletes failed sign-ins after 30 days and every other
  event after a year, here and in `platform_audit_events` (its three failure actions after 30 days). Rows past their
  period are gone for good: the owner's audit page shows a year at most. During an incident an operator can hold the
  evidence with `ZIF_RETENTION_HOLD_UNTIL` (worker; `YYYY-MM-DD`, exclusive: until 00:00 UTC on that date, at
  most 90 days ahead); export what is needed as
  `ziftbook_migrate` with `app.audit_review` before the hold ends.

### Platform admin

A platform admin runs the platform across businesses (ZIF-70). `platform_admins` holds one row per admin.

- The app role has no grant at all on `platform_admins`: it can neither read nor change who is an admin. Two
  functions tell it whether one account is an admin's, `start_account_session` and `is_admin_account` (0117, for
  the sign-in warning), and only with that account's stored password hash, never by user id alone. Admins
  are granted and revoked with the CLI, which connects as `ziftbook_migrate` (`ZIF_MIGRATE_DATABASE_URL`):
  `docker compose run --rm --build migrate python -m app.admin grant <email> --reason "..."` (or `revoke`).
  `--reason` is required. Exit code 0 means done or nothing to do, 1 no account has that email (or another error,
  logged CRITICAL), 2 a usage error.
- The app role can start an admin session that has not passed the second factor yet: the database cannot check
  a password (the API verifies it), so `start_admin_session` trusts the API's check. Only the second factor (the
  next bullet) keeps the app role from admin access (ZB-08).
- Admins sign in with a second factor (TOTP, ZIF-71). An admin enrols with a one-hour ticket from
  `python -m app.admin enrol <email> --reason "..."`, which wipes their current factor and recovery codes and ends
  their admin sessions. Like `grant`, it connects as `ziftbook_migrate` (`ZIF_MIGRATE_DATABASE_URL`), so it runs
  from the migrations image, never in the API's container: the API must never hold the migrate role's URL. It
  writes the ticket to `/dev/tty`, never to stdout or a log, so it needs a terminal (`-it`): with none it issues
  nothing and exits 2; exit 1 means no admin has that email. The container log records what a container's main
  process writes to its terminal (`kubectl run -it`, `docker compose run -it`), so in a deployment start a
  short-lived pod from the migrations image with only the migrate role's URL and a command that just sleeps, run
  the CLI in it with `kubectl exec -it`, and delete the pod. For local development
  `docker compose run --rm -it migrate python -m app.admin enrol <email> --reason "..."` is fine, with that
  caveat. Run it after `grant`, and again when an admin loses their authenticator and their recovery codes.
- Wrong TOTP codes count per admin, across every session and address, in `second_factors.failed_attempts`
  (ZIF-234, 0069). A pass never lowers the count; one failure leaks away every 8 hours. At 10, TOTP locks, and a
  lock never leaks away: the only ways out are a recovery code or `python -m app.admin enrol`, never time and
  never a password reset. A recovery code lifts the lock but leaves 9, so the next wrong code within 8 hours locks
  again. Wrong codes at enrolment confirm count the same way, without the leak: 10 stop the enrolment, and entering
  the same ticket again keeps the count (ZIF-262) and is then refused with 403 `second_factor_locked`, as confirm
  answers, with no new secret and no QR code, even once the ticket's hour has passed (ZIF-275), so the way out is a
  new ticket from `enrol`. The `failures` in a
  `second_factor_failed` audit event is that count; `failed_since_last` in
  `second_factor_passed` is the failures since the last pass. A lock, or a lock again soon after a recovery code,
  means someone is sending codes: a password holder (reset the password, then `enrol`), or someone who can run SQL
  as the app role, which starts admin sessions from the stored hash (rotate the database credentials, `enrol`, and
  handle it as a ZB-08 incident). Every code is counted before it is checked, in a transaction of its own that
  also records a `second_factor_attempted` (or, at enrolment, `totp_enrolment_attempted`) event with that
  attempt's `failures` (ZIF-261, 0083). Cutting a request off can therefore never keep a code from counting or
  from the audit; it can only drop the outcome event that follows. Compare an admin's attempt events with their
  outcome events: each `second_factor_attempted` with `failures` n is followed by a `second_factor_passed` or by
  a `second_factor_failed` with the same n (`totp_enrolled` or `totp_enrolment_failed` at enrolment). An attempt
  event with neither after it is a check cut off before its commit. It leaves only the attempt event, the count,
  a 5xx on the route, and, if it was cut off after the check answered, a `second factor failed` line. Handle that
  as the same ZB-08 incident. A lock shows as a `second_factor_locked` event, not as `failures` 10 on an attempt
  event: a pass still in flight can give its attempt back, so a 10 then locks nothing.
  An attempt can also end with no outcome event for a legitimate reason: a reset voided it between its charge
  and its check (a recovery code lifting the lock, a sign-out, `python -m app.admin enrol`, another begin or
  confirm), or it waited past its charge's 2-minute life. The request then answered 401 or 409, not a 5xx. Look
  for the reset's own event (`recovery_code_used`, `admin_signed_out`, `totp_enrolment_issued`, `totp_enrolled`)
  next to it before calling it a cut-off check; alone, such an attempt is no ZB-08 incident. A
  `totp_enrolment_failed` event without `failures` is a refused ticket, not a code: leave it out of the pairing.
  With `locked: true` it was the right ticket of a stopped enrolment (someone retrying it); without, a wrong one.
  The pairing is a hint, not proof: the app role can insert platform audit events (it cannot change, delete or
  backdate one), so someone running SQL as it can add a matching outcome after cutting a check off, or plant
  attempts. Against that attacker the signals are the ones it cannot undo: the attempt events, the count and the
  lock.
- Never enable statement or parameter logging (`log_statement`, `log_min_duration_statement` with parameters,
  `auto_explain` with parameters) on the app database. Bind values include bearer proofs: a logged TOTP proof,
  recovery-code proof or ticket proof lets anyone who can read the log and run SQL pass an admin's second factor.
  No role setting enforces this: the app role could turn `log_parameter_max_length_on_error` back on, and a role
  setting would miss `ziftbook_migrate`, which sends the CLI's ticket proof.
- What admins do goes to `platform_audit_events`, a global table, not per business: add an event with
  `admin.record(session, request, action, actor_user_id=..., tenant_id=..., target=..., reason=...)` after adding
  the action to `admin.Action` and its kind to `admin.KIND`. The same rules as `auth.record`: never a password,
  token, cookie, email or personal data.
- The app role may only append, naming its columns: never `id` or `created_at`, never read, change or delete. A
  `write` event without a non-blank `reason` is refused by the database. Operators read it as `ziftbook_migrate`.
- An admin read of one business's data goes through `admin_auth.business(...)` on `admin_router`: it records a
  `business_read` (`target` names what was read) in the read's own transaction, before the read. The businesses list
  (ZIF-73, `app/admin_businesses.py`) is not recorded per business: it reads `tenants` and, inside each listed business
  (`join_tenant`), only its live member count and whether its Stripe account exists and can take charges. Neither
  route reads clients, bookings, consents, or an audit event's `ip`, `user_agent` or `details`; the detail answers
  an event's target as its kind only (`client`, never `client:<id>`) and its actor only when a live member.
- `erasure_reapplied` (ZIF-58, a `write` with the operator's `--reason`): one per `python -m app.ledger reapply` run,
  its details counts (`entries`, `reapplied`, `already_erased`, `absent`, `cancelled`, `paid_ended`) and the
  `skipped` entries' names (ledger keys, which hold ids only, or their hashes).

## Client IP

Rate limits and audit events key on the visitor's address. Each deployment has exactly one trusted source for it:

- The web app (`frontend/proxy.ts`, and the booking page's server loader) drops every forwarding header the
  browser sent. If `ZIF_CLIENT_IP_HEADER` is set, it forwards that header's value, when it is a valid IP
  address, as `X-Forwarded-For`. Set it only where every request reaches the web app through a proxy that
  overwrites that header; otherwise leave it unset.
- The API believes `X-Forwarded-For` only from the addresses in `ZIF_TRUSTED_PROXIES`. Empty trusts nobody.
  The images run uvicorn with `--no-proxy-headers` and `--no-server-header` (the latter keeps the server's name
  and version out of every answer), and so should you when running it outside Docker.
- In app code, read `request.client.host`. Never read `X-Forwarded-For`, `X-Real-IP`, `Forwarded` or
  `CF-Connecting-IP` yourself.

Where each deployment gets it:

- **Production and staging** (in the cluster; manifests in the infrastructure repository): the edge, then a
  tunnel pod, then the web app, then the API. The edge overwrites `CF-Connecting-IP` on every request, and
  NetworkPolicies admit only the tunnel pods to the web app, so no other path reaches it. The web app sets `ZIF_CLIENT_IP_HEADER=cf-connecting-ip`; the API sets
  `ZIF_TRUSTED_PROXIES` to the pod network's CIDR, and NetworkPolicies admit only the web app's pods to
  it. Each visitor gets their own per-IP limits.
- **`docker-compose-prod.yaml`** publishes the web app's port 3000 directly (bound to 127.0.0.1, with no Turnstile
  opt-out), so it leaves `ZIF_CLIENT_IP_HEADER` unset (no proxy in front overwrites the header) and the API trusts only
  the web app's fixed `172.28.0.10`. Every
  visitor then shares that one address and its per-IP limits: after ZIF-54's 10 booking-link exchanges in 15
  minutes, every further one is refused, for every client of every business, and at most two limiter calls run at
  once per API process for all of them together (ZIF-264). Use it to try a release, never
  for public traffic as it stands.
- **Keep the backend internal:** in the cluster the API trusts a client IP only from the pod network's CIDR. Never
  expose the backend Service via NodePort, LoadBalancer or Ingress, and keep the NetworkPolicies admitting only the
  web app's pods.

## Business settings

A business's settings are typed and defaulted in one model, `BusinessSettings` in `app/business_settings.py`; the
`settings` table keeps only the values an owner saved. Read them with `business_settings.read(session)`. If changing a
value needs a redeploy it is an environment variable; otherwise it is a setting.

- **Add a key:** a field with a default and a JSON-native type (str, bool, int, `Literal`). The model is strict, so a
  `time`, `UUID` or `Enum` field needs a per-field lax override. No migration.
- **Remove a key:** first the web app stops sending it; in a later release the field goes (`read` ignores saved keys
  it doesn't know); then a data migration deletes its rows, looping over tenants. Removing the field in the same
  release makes every save from an old tab a 422.
- **Rename a key:** add the new key with a migration that copies the rows, then remove the old key as above. A save
  from an instance still on the old key during the rollout is lost.
- **Retype a key** (say bool to int) only with a data migration that rewrites saved rows: `1` and `True` compare
  equal in Python, so a saved `True` changed to `1` would otherwise save with no audit event.
- **Tighten a type or range:** ship a data migration that fixes saved rows. A saved value that no longer validates
  makes reads fail (500) on purpose, rather than quietly using the default.
- A saved value equal to the default stays saved: changing a default later only reaches businesses that never saved
  that key.
- Every member can read settings, so never make a secret or personal data a setting.
- `contact_email` holds only an address its inbox confirmed (ZIF-232): a trigger refuses any write of the key by a
  role other than `ziftbook_migrate` (0087), and an owner's PUT goes through `app/contact_email.py`, never `save()`.
  A typed address waits in `contact_email_requests` and is used for nothing. It may be a third party's who never
  confirms: it is kept, visible to owners only, until an owner changes or clears it, it is confirmed, or the business
  is deleted (one row per business; no sweep). An operator who sets one by hand runs
  `SET ROLE ziftbook_migrate` first; a data-only restore of `settings` needs `--disable-triggers`.
  Links are limited per business and address (3 an hour, 5 a day) and per business (10 a day), all counted inside
  the request's transaction (`limits.hit(..., db=...)`), and to 3 businesses a day per inbox, counted as rows in
  `contact_email_senders` (0094) by `contact_email.claim` in a short transaction of its own before the request locks
  any row (so the PUT handles `contact_email` before any other key). A claim takes one of the client address's
  limiter slots (`limits._slot`, shared with every limiter call of that address and its /48, ZIF-264) and one of the
  business's 2 claim slots. A business already counted that day, one that ever had the address confirmed, and an owner
  typing their own sign-in inbox are never refused by that cap (`contact_email_requests_today`); any other business
  can be kept from an address for a day by three others, the accepted price of an inbox no ring of businesses can
  flood. Aliases (`+tag`, Gmail dots, a trailing dot) share counts; a catch-all domain or subdomain addressing gives
  each name its own inbox key, so only the 10 a day per business bounds mail to such a mailbox (a per-domain cap
  was refused: anyone could use it to block a whole provider). No limiter call takes a second connection while the
  request holds a row lock. Owners can cancel a waiting address (`DELETE /api/settings/contact-email/request`),
  which keeps the one in effect; a clear removes both.
- Incident (contact email diverted, for example after an API compromise): the API can request and confirm an inbox
  it controls, but every confirmation is recorded by `confirm_contact_email` itself in
  `contact_email_confirmations`, which no runtime role can change (kept while the business exists and deleted with
  it; addresses only, no IP address or browser). As a superuser (row-level security binds the
  migrate role), list `tenant_id, email, previous, confirmed_at` confirmed in the window. For each suspect one: as
  `ziftbook_migrate` under that tenant, delete its `contact_email` setting (or put `previous` back) and its
  `contact_email_requests` row, and tell the business's owners. Then revoke what the attacker held: rotate the API's
  database password and every `ZIF_*` secret it reads, delete every row of `sessions`, and delete
  `email.contact_email` jobs queued in the window.
- Convert a business's local times with `zoneinfo`, never with SQL `AT TIME ZONE`: Postgres doesn't know every name
  the `tzdata` package accepts (`US/Pacific`, `Asia/Calcutta`).

## Plans and entitlements

What a business may use comes from its plan (ZIF-78). Every feature is a key in `FEATURES`
(`backend/app/entitlements.py`), typed `flag`, `count` or `percent` (basis points, 0 to 10000); plans and per-business
overrides store `{key: value}` checked by `entitlements.validate`. A gate asks `entitlements(db)` (cached on the
request's session), never a plan's name or slug.

- **Add a feature:** a `FEATURES` entry with its kind, an off or zero default and a description (the admin plan editor
  shows it); no migration. Plans gain it when an operator sets it; until then every business gets the default.
- **Gate:** `require(db, key)` for a flag, `require_room(db, key, used)` for a count, before the write. Both answer
  402 `{"code": "plan_limit", "feature": "<key>", "limit": <count, or null for a flag>}`, which the console turns
  into its one upgrade prompt; declare the 402 in the route's `responses`. Never gate money already in motion:
  refunds, captures and webhooks for existing bookings run whatever the plan.
- **A flag over a stored setting** (`business_settings.GATED`, a service's deposit rule): the setting is read through
  the plan where it is used (`business_settings.effective`, `payments.available`, `payments.effective_rule`) and the
  stored value is kept, so an upgrade restores it. Only turning it on answers 402; re-saving or turning it off doesn't.
- **Writes:** the app role only reads the billing tables (0103). An admin's change (plan, override, offer, grant,
  billing setting) goes through a `SECURITY DEFINER` function with its audit row; Stripe's state and the people
  limit's mark go through the worker (`billing.enforce`, `app/enforcement.py`). Never grant the app role a write on
  them: a business could give itself a plan.
- **Billing (ZIF-79, `backend/app/billing.py`):** an owner subscribes through Stripe Checkout and manages the
  subscription in Stripe's customer portal, both on the platform account. These routes store nothing: Checkout
  creates the Stripe customer and the billing webhook stores it. `billing.sync_portal()` makes the portal offer
  exactly the public, unarchived plans with a Price; it updates the account's default portal configuration, which
  must have been saved once in Stripe's dashboard (in test mode too). Only active recurring Prices count: a plan
  whose Price is archived in Stripe shows no price and drops out of the portal. An admin's plan save or archive
  calls it once the write has committed; Stripe refusing or not set up never fails the write, which answers
  `portal_synced: false` and the plans screen says so (saving again retries). A plan option carries its offer's
  coupon discount (`percent_off`, `amount_off`) and terms (`coupon_duration`, `coupon_duration_in_months`), read
  from Stripe and kept in process like the Prices; `coupon_valid` is false once Stripe says the coupon is deleted,
  expired or used up, and None while Stripe can't be asked. Checkout answers 409 `coupon_unavailable` for a dead
  coupon and sends an unknown one along (Stripe decides).

## Money

An amount is an integer in its currency's minor units everywhere: prices, payments, Stripe calls. How many minor
units a currency has comes from `backend/app/currencies.py` (ISO 4217's exponent), never an assumed 2. A business
holds one currency (`tenants.currency`), chosen by the merchant and independent of its country and of anybody's
language. A price shows in the business's currency and the reader's number format, with the currency's plain
symbol (€, $, R$; Intl's `narrowSymbol`), else its code: `frontend/lib/money.ts` on the web, `mail._money` in email,
kept equal by the parity fixture in `backend/tests/test_booking_email.py`.

Adding a currency needs:

- its row in `MINOR_UNITS` and `Currency` (`backend/app/currencies.py`);
- Intl's digit count for it (`resolvedOptions().maximumFractionDigits`, which the web uses) equal to that exponent;
  where they differ, the API must start sending the exponent;
- Stripe's rule for its smallest unit checked (Stripe treats HUF, TWD, ISK and UGX specially), and, if it can take
  payments, a `MIN_CHARGE` entry (`backend/app/payments.py`) and the countries whose Stripe accounts settle it
  (`STRIPE_CURRENCIES`, `backend/app/countries.py`: connecting Stripe is refused in any other);
- its symbol in `mail.SYMBOLS`, and rows for it in the parity fixture;
- a migration widening `ck_tenants_currency_supported`, the database's list.

The owner changes the currency with `PUT /api/settings/currency` while the business has no booking and no Stripe
account; saved prices keep their amounts in the new currency once the owner confirms how many there are. The
database holds the rule (`change_currency`, migration 0066): the bookings and `payment_accounts` keys to
`tenants (id, currency)` refuse a change, and the services key cascades it. The currency is a `tenants` column, not a
business setting, because those keys need it.

## Background jobs

Deferred and scheduled work goes through the `jobs` table (`app/jobs.py`); there is no broker or scheduler.

- Enqueue with `enqueue(session, kind, dedupe_key, payload)` in the same transaction as the change that needs it.
  The key runs once while its job is kept: a finished, skipped or given-up job is deleted 30 days after it finishes
  (`jobs.prune`, on the worker's sweep timer), and then the same key enqueues a new job. Never count on the key to
  stop a repeat further apart than that; gate the handler on current state instead, as booking emails do. A given-up
  job's `last_error` is readable for those 30 days; `email_outbox` keeps the record of what was sent. Build the key as
  `kind:tenant_id:natural id`, adding the due time when the same thing can be rescheduled
  (`booking.reminder:<tenant>:<booking>:<starts_at>`).
- Removing a job kind needs a migration that deletes its rows: the prune only removes finished jobs, and no worker
  finishes a kind it no longer registers.
- **Retention (ZIF-235).** The worker runs `retention.sweep()` hourly, after the booking sweep and in its own try (a
  failure withholds the ping), within a 20-second budget and stopping between batches when the worker stops; a run
  that leaves a backlog comes back after 5 minutes. It deletes `rate_limits` rows an hour after the longest window
  (`limits.MAX_WINDOW`, one day: no limit may use a longer window, `limits` refuses one), sessions, admin sessions
  and account sessions an hour after they stop being live, a business's `contact_email_senders` row an hour after the
  day of its last claim and link (ZIF-232; claims purge with the same statement), audit events past their period
  (see "Audit log"), and clears `ip` and `user_agent` of a booking event once the event and its booking's end are both 18 months old (the row stays as
  evidence), walking the businesses in id order; a run that stops before the end leaves its place, and the next
  run goes on from it (a worker restart starts the pass again). It clears `ip` and `user_agent` of a consent a year
  after the client's answer for that purpose changed after it, granted to withdrawn or back (ZIF-156, the same walk,
  driven by 0098's index of withdrawals): a later row with the same answer changes nothing, the rows of the answer
  that stands keep their proof however old, and the row, its wording, version, purpose and time always stay. The
  hour is a margin for readers whose transaction began before the sweep. With no margin, on the same walk (ZIF-317),
  it deletes Google busy times (`time_off`, `source = 'google'`) once they have ended, and
  `google_calendar_oauth_attempts` once they have expired, in every state: neither can be used any more, so code that
  finds an attempt gone treats it as expired. Busy times that have not ended stay whatever their connection's state,
  and the sweep never touches manual time off or a calendar connection. Every table that stores an
  address or a browser is listed in `retention.COVERED` with its rule; a test compares it with the catalog, so a new
  one needs a rule (or a reasoned exemption) before it ships.
- Payloads hold ids only; the handler loads what it needs inside `tenant_context(job.tenant_id)`. A job with no tenant
  (such as `email.token`, for sign-up and reset links) touches only global tables, through `SessionLocal.begin()`.
- Handlers may run more than once for a job (a crash after the work but before it is recorded, or a timeout that
  finishes late): make them safe to repeat. Every network or database call in a handler has its own timeout.
- Register a kind as `JobKind(handler, timeout, grace)`: `timeout` in seconds under 60 (the claim lease), `grace`
  longer than the retry backoff (about 15 minutes, five attempts), after which an overdue job is skipped.
- A new kind ships in one release and is enqueued from the next, so workers that don't know it yet never see it.
- `erasure.ledger` (ZIF-58) writes an erasure's ledger entry ("Erasure operations"); a given-up one is an ERROR
  (`job gave up`, alerted), and `python -m app.ledger backfill` queues it again (a job keyed for that run).
- Booking emails (`email.booking`) are gated by the booking's status at SEND time, not at enqueue time: the handler
  re-reads the booking and skips silently if its status no longer matches the template (ZIF-53).
- Enqueue a booking email in the same transaction as the status change it announces, so a rollback drops the job with
  it (ZIF-53).
- Client booking emails carrying no manage link reply to the business's `contact_email` (Reply-To); never a token
  email, and never staff, invite, sign-up or reset mail (ZIF-99). The key is only ever a confirmed address (ZIF-232),
  read at send time, so an email that read it just before a change can still carry the old one.

## Logging

Every process (API, worker, migrations) calls `app.logs.configure()` once and logs to stdout, one JSON
object per line when deployed (`ZIF_LOG_FORMAT=json`, the default) and readable text in development.
`ZIF_LOG_LEVEL` is `INFO` by default and `DEBUG` in `docker-compose.yaml`; an invalid value stops the
process at startup. The web server (`frontend/lib/log.ts`) follows the same rules, with its own
loggers (`web.*`); Next's own stderr output (banners, SSR error traces) is not in this format.

- Levels: `DEBUG` diagnostic detail; `INFO` lifecycle and business events (one access line per request);
  `WARNING` recovered problems (a job that will be retried); `ERROR` needs a human; `CRITICAL` an uncaught
  error, nothing catches it (a thread's is fatal to that thread alone; the process itself may still
  survive, but the error needs a human just as much).
- Use `logger = logging.getLogger(__name__)`; never `print` (stdout of `python -m app.main` is the
  OpenAPI document) and never configure logging anywhere else.
- Standard fields come for free: `ts`, `level`, `logger`, `msg`, `request_id`, `client_request_id` (the web proxy's forwarded client id, only when valid), `tenant_id`,
  `job_id`, `job_kind`, `exc`. Add others with `extra={...}`; keep `msg` a constant ("access", "job failed") and put
  values in fields.
- Events: `job claimed` (DEBUG), `job done` and `job skipped` (INFO, past its grace), `job failed`
  (WARNING, retried) and `job gave up` (ERROR, last attempt), with `attempts`;
  `bookings expired` (INFO, `count`, `tenant_id`, from the worker's sweep); `jobs pruned` (INFO, `count`, only when
  something was deleted, from the same sweep); `contact holds purged` (INFO, `count`, `tenant_id`, only when
  something was deleted) and `contact hold purged late` (ERROR, `client_id`, `tenant_id`: an erased client's hold
  found more than an hour past its purge date, so the worker was down or the purge kept failing);
  `sweep failed` (ERROR, `sweep` `holds` or `bookings`, with `exc`: the worker's two sweeps run whatever the other
  did, and either failing withholds the ping); `business sweep failed` (ERROR, `sweep`, `tenant_id`, with `exc`: one
  business failed in a sweep, which went on to the next and then raised); `erasure ledgered` (INFO, `client_id`, `written`: false when the
  entry was there already); `erasures reapplied` (INFO, the run's counts, from `python -m app.ledger reapply`); `ledger backfill queued` (INFO, `queued`, from `python -m app.ledger backfill`); `ledger entry refused` (ERROR, `key`) and the `reapply refused: ...` lines (ERROR, ids and counts only); `refund held after a reapply` (ERROR, `tenant_id`, `booking_id`, `intent`, `amount_minor`, from settle); `email sent` (INFO) and
  `email failed` (WARNING) with `template` (and `error` on failure) plus the job context, and
  `email skipped` (INFO, `template`, `reason` `recipient_quota`, or `no_hold` for an erased client's
  `booking_refund_failed` whose hold is gone, from the worker's send);
  `client mail over quota` (WARNING, `template`, `source` `merchant` or `public`, when a business's
  hourly client email quota holds an email back at enqueue); never the
  address, subject or body. `retention swept` (one per retention run, ZIF-235: counts of what each step
  deleted or cleared, `batches`, `complete`, `busy`, `held`, and `hold_until` while a hold holds; INFO, or
  WARNING when the run left a backlog, found the audit sweep busy or kept evidence for a hold) and
  `retention sweep failed` (ERROR, with `exc`; the ping is withheld). Each process logs one startup line (`api started`, `worker started`, `migrations started`) with its
  non-secret settings. Among the startup lines that need acting on:
  `turnstile secret unset: bookings, sign-ups, resets and sign-in challenges refused` (ERROR, API);
  `turnstile disabled on a public url` (ERROR, API: `ZIF_TURNSTILE_DISABLED` while `ZIF_APP_URL` is
  not localhost); `rate limit key unset: rate-limit keys are not peppered` (WARNING, API and worker,
  while their `rate_limit_key` is `unset`, `weak` or `dev`); `erasure ledger unset: erasure unavailable outside
  localhost` (WARNING, API, `erasure_ledger: "off"`) and `erasure ledger unset: erasures are not recorded for a
  restore` (worker, `erasure_ledger: "off"`: ERROR outside localhost, WARNING in development); `api database role: not ziftbook_app, ...`
  (ERROR, API, `database_role`: the API's `current_user` is another role, as when the worker's
  connection string sits in the API's secret; never a refusal to start);
  `csp report url refused: violations are not reported` (WARNING, web: `ZIF_CSP_REPORT_URL` is set but not
  this API's report route; the web's `started` line carries `csp` and `csp_reports`, never the URL);
  `csp report url is not this page's host: violations are not reported` (WARNING, web, once per process: a page
  was served on a host other than `ZIF_CSP_REPORT_URL`'s, and names no report endpoint) and
  `worker database role: not ziftbook_worker; ...` (WARNING, worker, `database_role`: sign-up, reset,
  invite and contact email links fail once the contract migration revokes token minting from `ziftbook_app`).
  Both startup lines carry `database_role` (`current_user`, never `session_user`; left out when the
  query failed).
  The worker's retention hold (`ZIF_RETENTION_HOLD_UNTIL`, `hold_until` as set; `worker started` carries
  `retention_hold_until`): `retention hold on: ...` (WARNING, a valid hold), `retention hold date has passed:
  not holding` (ERROR, a past date), and `retention hold value invalid: holding until it is fixed ...` (ERROR,
  any other value, at startup and on every retention run, with the ping withheld).
- Abuse events, ids and reasons only: `turnstile mismatch` (WARNING, `reason` `hostname` or `action`:
  a passing token solved on another host or for another form, as when `ZIF_APP_URL` doesn't name the
  site's host); `admin sign-in failures` (WARNING, `target` `user:<id>`, once a window, when a
  platform admin's wrong passwords reach the challenge's threshold, counted over business, account and
  admin sign-in and accepting an invite together (ZIF-249, ZIF-315). Also when the failure that reaches
  it is on admin sign-in, whoever's email it is: `target` null for an unknown one); `sign-in failures`
  (INFO, `target` the same: the failure that reached it was on another route, for an email that is no
  admin's);
  `second factor failed` and `totp enrolment failed` (WARNING, `user_id`, `failures`: every wrong admin
  TOTP code, at sign-in or at enrolment confirm, logged before its check commits, so a check cut off
  after it answered still leaves a line; its attempt event and count are committed already (ZIF-261);
  none for an attempt refused as locked; see Platform admin for how to read them);
  `booking placement refund failed` (WARNING, with `exc`: a booking that was not placed keeps its
  address limits counted); `booking flood`
  (WARNING, `tenant_id`, at most once an hour: a business's unproven guest bookings reached their cap
  and its owners are emailed) and `booking flood alert failed` (WARNING, with `exc`).
- `contact email confirmed` (INFO, `tenant_id`, ZIF-232): a business's contact email was confirmed from its link;
  never the address or the link. `contact email link skipped` (WARNING, `reason` `invalid_address`, with the job's
  ids): a waiting address the PUT would refuse (one written around the API) is sent no link.
- `history walk slow` (WARNING, `duration_ms`, ZIF-257): reading one person's history across every business took
  longer than `platform_account.HISTORY_SLOW_MS`. The comment there has the measurements and what to do next.
- CSP violations (ZIF-236, `app/csp_reports.py`): `csp violation` (INFO) with `report_format`, `directive`,
  `disposition`, `page` (the route template, `/[locale]/[slug]/book`, or `other`), `blocked` and `source` (a
  category: a CSP keyword, `self`, `media`, `upload`, a provider such as `stripe` or `cloudflare`, `extension`,
  `external`, `ip-address`, `other`, `none`) and `count` (identical violations in one request share a line). Every
  value is from a closed set: never the page's path, query or fragment (a checkout's query holds Stripe's client
  secret), a host, the referrer, the policy (its nonce), the sample or the user agent. At most 600 such lines a
  minute per process. `csp reports dropped` (INFO; WARNING when it holds `limiter_unavailable`, with `error`) at most
  once a minute per process (a timer writes counts no report follows within two minutes, and shutdown writes what is
  left), with `seconds` (the time its counts cover) and a count per reason: `cross_site` (sent by another site's page),
  `busy` (two limiter calls already running), `rate_limited` (30 a minute per address, IPv6 per /48),
  `limiter_unavailable` (the database could not count), `disconnected` (the client hung up mid-report), `foreign`
  (a page on another origin), `batch_cap` (past 10 violations in one request) and `global_cap` (past the line
  budget). `csp drop timer failed` (ERROR, with `exc`, once per process): the timer's write failed; it keeps
  ticking.
- Photo decodes (ZIF-230; each runs in a child process, `app/photo_child.py`): `photo refused` (INFO,
  `code`; with `decoder`, `error` (a class or check name), `cpu_ms`, `peak_kb` and `upload_id` when the
  decoder answered); `photo decoder failed` (WARNING, `decoder` one of `cpu`, `memory`, `oom`, `signal`,
  `exit`, `output`, `protocol`, `timeout`, `starved`, with `cpu_ms`, `signal` or `exit_code`, `upload_id`:
  a limit ended the child, it crashed, wrote too much or nothing usable, or passed its deadline; the
  photo answers 422 `photo_unreadable`, or 503 `busy` when `starved`); `photo decoder could not start`
  (ERROR, `decoder` `spawn`, `limits`, `import` or `start` (any other end before the child's ready
  marker): every photo answers 503 `busy` until it is fixed;
  `headroom`, with `memory_max` and `rss`: the container's memory could not hold a child at its
  ceiling beside the API, so none was started; `scratch`: the upload's file in `/tmp` could not be made
  or written); `photo decoder not reaped` (ERROR: a killed child
  did not exit). At startup, `api started` carries `photo_budget` (`ok`, `tight` or `unlimited`, from
  the cgroup's `memory.max`), and `photo decoder memory budget too small` (ERROR, `memory_max`,
  `required`, `oom_group`) says the pod cannot hold the API and a decode: with `memory.oom.group`, as
  the kubelet sets on cgroup v2, a child's OOM restarts the whole pod. Never a refusal to start.
  `api started` also carries `proc_hardening` (`on`, `unsupported` off Linux, or `failed`, with the
  ERROR `api hardening failed: photo decodes refused`): on Linux the API makes itself non-dumpable at
  startup, so a decoder child (same uid) cannot read its environment or memory through `/proc`. Before
  each decode it checks that it still is; while it is dumpable (hardening failed, or never ran, as
  with `--lifespan off`) every photo answers 503 `busy` (`decoder=hardening`). A deployed image runs
  the API as one process, without `--reload` or `--workers`: a reloader or a workers' master keeps
  the full environment and stays dumpable (development's `--reload` accepts that). Side effects: the API's own `/proc/self/environ`, `io` and
  `auxv` are unreadable even to it (nothing reads them), it writes no core dump, and
  `cat /proc/1/environ` through `kubectl exec` is refused; `kubectl debug` with `SYS_PTRACE` still
  works.
- `ZIF_LOG_SQL=true` logs SQL statements, never their values, when `ZIF_LOG_LEVEL` is `DEBUG`; off by
  default.
- Ids only: never a password, token or its hash, cookie, email address, name, business or service name,
  IP address, user agent, request body, query string or header.
- Metric attributes follow the same rule, stricter: never a user, tenant, request, job, booking or
  session id, nor any value a client typed; only a small closed set (a job kind, an email template, an
  outcome, a route template). A new value set needs a code change, never data. Count business events
  with `db.count_after_commit`, never before the commit.
- Errors: log the class (`type(error).__name__`) or pass `exc_info`, never `%r`/`str(error)` and never
  `logger.warning(error)`: an error's text can quote an address or a row. `exc` holds the chain's class
  names, frames (with their source line), and for a database error, its SQLSTATE and table/constraint
  names, never the message.
- `tests/test_logs_private.py` runs the real flows at DEBUG and fails if personal data reaches a log; add
  new flows to it. Build test secrets at runtime, never as literals on the line that raises: `exc` shows
  that line.

## Tracing

Every process (API, worker, migrations) calls `app.tracing.configure(service)` once, right after
`logs.configure()`. Every span is hand-written (`app.tracing.span`), never from a contrib
instrumentation package: those record raw URLs, paths and SQL error messages that can quote an
email or password, and a denylist can't keep up with what a new library version starts recording.
Attributes on every span come from an explicit allowlist instead.

- The SDK's own exception recording is off on every span (`record_exception=False`,
  `set_status_on_exception=False`): on an error, the span status is
  `Status(ERROR, logs.error_summary(e))` plus `error.type`, the same rule this file's Logging
  section already follows for log lines.
- A job's trace context rides in its payload under the reserved key `traceparent` (`app/jobs.py`);
  handlers never read it. It is the job span's **parent**, not a Link: a Link would start a new
  trace.
- Only W3C tracecontext is propagated, never baggage: arbitrary client data must never land in the
  global `jobs` table.
- The web app's `lib/trace.ts` never calls `register()`: with a global tracer provider, Next's own
  built-in spans start recording raw request URLs and paths. `frontend/proxy.ts` also deletes any
  incoming `traceparent`, `tracestate` and `baggage`, so a client never chooses a trace; every web
  span is a root.
- Never inline a value into `text(f"...")`: a manual SQL span's `db.query.text` exports the
  statement text as-is, so an inlined value would export it too.
- The compose files feed the OTel SDK's own `OTEL_*` variables from `ZIF_OTEL_*` ones (owner
  ruling: an operator-facing name carries `ZIF_`). Code itself only ever reads the standard
  `OTEL_*` names; nothing in `app/` or `lib/` reads a `ZIF_OTEL_*` name directly.

## Observability

Every signal leaves the app in a vendor-neutral form: logs as JSON lines on stdout, traces and
metrics over OTLP to one endpoint. This follows the platform's telemetry standard (in the infrastructure
repository). What sits behind that endpoint (whatever backend the platform runs today, or
anything else later) is an OpenTelemetry
Collector's configuration, never app code. So no vendor agent, SDK or protocol belongs in this
repo. Every switch below is an environment variable read at process start, so any deployment
sets it the same way. With `docker-compose-prod.yaml`, set it in `.env` and run
`docker compose -f docker-compose-prod.yaml up -d`, which recreates the changed containers
(`docker compose restart` keeps the old environment and changes nothing). The dev
`docker-compose.yaml` passes only the endpoint, headers and the exporter switches through
from `.env`; it fixes the log settings at `DEBUG`/`text`, passes no `ZIF_LOG_SQL` and no sampler.

| Signal | Leaves the app as | On | Off | Tune |
|---|---|---|---|---|
| Logs | JSON lines on stdout (`ZIF_LOG_FORMAT=json`, the default; `text` in dev). The API, worker, migrations and web app never send logs over OTLP: a log collector reads their stdout (in the cluster, the log collector ships the Ziftbook pods' logs). | always (stdout) | stdout cannot be turned off; raise `ZIF_LOG_LEVEL` to `ERROR` for the least | `ZIF_LOG_LEVEL` (default `INFO`), `ZIF_LOG_SQL` (see Logging) |
| Traces | OTLP/HTTP to `ZIF_OTEL_EXPORTER_OTLP_ENDPOINT` | set the endpoint (plus `ZIF_OTEL_EXPORTER_OTLP_HEADERS` if the collector wants auth) | leave the endpoint unset: no spans are exported and no connection is attempted. `ZIF_OTEL_TRACES_EXPORTER=none` turns traces off with the endpoint still set. In prod you can also set `ZIF_OTEL_TRACES_SAMPLER=always_off` | prod: `ZIF_OTEL_TRACES_SAMPLER` / `_ARG` (default 10% of new traces, following the caller's decision); dev: 100% |
| Metrics | API: `http.server.*`, `db.client.connection.*`, business counters (`ziftbook.sign_up.*`, `ziftbook.invite.*`, `ziftbook.booking.created`), `ziftbook.csp.violations`, `ziftbook.limiter.at_cap`, `ziftbook.photo.decodes`; worker: `ziftbook.job.*`, `ziftbook.email.deliveries`, `db.client.connection.*`; web: `http.server.request.duration` for `/api` only, `ziftbook.web.request.errors` for pages; over OTLP/HTTP to `ZIF_OTEL_EXPORTER_OTLP_ENDPOINT` every 60s | set the endpoint | leave the endpoint unset: no reader, no connection. `ZIF_OTEL_METRICS_EXPORTER=none` turns metrics off with the endpoint still set | every 60s (the Python SDK's `OTEL_METRIC_EXPORT_INTERVAL`, which compose does not pass; the web app is fixed at 60s) |

- Next's own startup banner (standalone `server.js`) is plain text and ignores `ZIF_LOG_*`;
  every other web server line follows them.
- Logs go to stdout because that is what every platform collects (the Docker logging driver, a
  Kubernetes node agent, an OpenTelemetry Collector's `filelog` receiver).
- Metric attributes are an allowlist, like the API span's. `http.server.*` keeps `http.request.method`,
  `http.route` (the template, never the path), `http.response.status_code` and `error.type`; the health
  check records nothing. Our own instruments, each with a closed attribute set:

  | Name | Kind | Attributes | Process |
  |---|---|---|---|
  | `ziftbook.job.runs` | counter | `job.kind`, `job.outcome` (done, failed, gave_up, skipped) | worker |
  | `ziftbook.job.attempts` | histogram | `job.kind` (done jobs only) | worker |
  | `ziftbook.job.running` | up-down counter | `job.kind` | worker |
  | `ziftbook.job.queue.size` (observable up-down counter), `ziftbook.job.queue.oldest_age` (observable gauge, s) | | `job.kind` (0 when empty) | worker |
  | `ziftbook.email.deliveries` | counter | `email.template`, `email.outcome` (sent, failed) | worker |
  | `db.client.connection.count` | observable up-down counter | `db.client.connection.state` (used, idle), `db.client.connection.pool.name` | api, worker |
  | `db.client.connection.pending_requests` | observable up-down counter | `db.client.connection.pool.name` | api, worker |
  | `ziftbook.sign_up.completed`, `ziftbook.invite.sent`, `ziftbook.invite.accepted` | counters | none | api |
  | `ziftbook.booking.created` | counter | `booking.source` (booking_page, merchant) | api |
  | `ziftbook.csp.violations` | counter | `csp.directive`, `csp.disposition`, `csp.blocked`: the `csp violation` line's closed sets (Logging), so at most 26 × 3 × 21 = 1,638 series; and at most 500 distinct ones per process, past which every violation is counted in one overflow series (all three `other`), whatever a client sends. Counted whether or not the line budget logs it, never for another origin's page; the page, source and format stay in the log line | api |
  | `ziftbook.limiter.at_cap` | counter | `limiter.tier` (address: its IPv4 or IPv6 /64 had its 2 limiter calls in flight; network: its /48 had its 8), never the address. Each is a 429 `rate_limited` answered with no database work (ZIF-264) | api |
  | `ziftbook.photo.decodes` | counter | `photo.outcome` (ok, refused, cpu, memory, oom, signal, exit, output, protocol, timeout, starved, headroom, scratch, spawn, limits, import, start, hardening: `photos.OUTCOMES`, see Logging) | api |
  | `ziftbook.web.request.errors` | counter | `http.route` (the template) | web |

  The queue series come from every worker, so aggregate them with `max`, not `sum`. `job.running`
  excludes handler threads that timed out and are still running.
- Page request rate and duration are not measured in-app: Next would have to be instrumented
  globally, which records raw URLs. Measure them at the edge.
- With a dead collector, each signal's shutdown retries for up to about 7s (a process with
  traces and metrics on can exit about 14s late).
- The sampler variables are the OpenTelemetry standard values (`always_on`, `always_off`,
  `traceidratio`, `parentbased_*`), read by the SDK itself. The dev compose passes neither.
- Service names: `ziftbook-api`, `ziftbook-worker`, `ziftbook-migrations`, `ziftbook-web`
  (`OTEL_SERVICE_NAME` overrides; `OTEL_RESOURCE_ATTRIBUTES` adds e.g. `deployment.environment=prod`).
  Neither compose file passes these two through, so with compose they mean editing the file.
- A log line's `trace_id` is there even when the trace was not sampled: in prod at 10%, most
  logged trace ids are not in the trace store.
- The environment variables table below lists each of these with its defaults.

### Locally

`make seed` fills a running `make up` with synthetic businesses, people and bookings (README, "make seed").

`make observe` is `make up` with traces and metrics exported to one Grafana LGTM stack (Loki, Tempo,
Prometheus and Grafana behind a built-in OpenTelemetry Collector) that runs outside this project
and is shared by every project on the machine. `make up` is unchanged and exports nothing.
`make observe` sets `ZIF_OTEL_EXPORTER_OTLP_ENDPOINT` to `http://host.docker.internal:4318` and
clears `ZIF_OTEL_EXPORTER_OTLP_HEADERS`, overriding a `.env` that sends to a hosted collector. It
needs Docker Desktop (macOS, Windows): on Linux `host.docker.internal` does not reach a stack
published on 127.0.0.1, so nothing arrives, and nothing says so.

If the stack isn't running yet, start it once (it comes back with Docker; data survives in the
`lgtm-data` volume):

```sh
docker run -d --name lgtm --restart unless-stopped -v lgtm-data:/data \
  -p 127.0.0.1:3300:3000 -p 127.0.0.1:4317:4317 -p 127.0.0.1:4318:4318 \
  -p 127.0.0.1:3100:3100 -p 127.0.0.1:3200:3200 -p 127.0.0.1:9090:9090 grafana/otel-lgtm:0.33.1
```

To follow a request, open Grafana at http://127.0.0.1:3300, then Explore:

1. Take the id from the response's `X-Request-ID` header and find its log line in the terminal
   (`docker compose logs backend | grep <request id>`). The API's access line carries `trace_id=`.
2. In Tempo, open that trace id: it shows the web span, the API span, its SQL spans, and any job
   and email it queued. Or search Tempo by service name (`{resource.service.name="ziftbook-api"}`).

The API's request metrics are in Prometheus as `http_server_request_duration_seconds` (label
`http_route`). No logs land in Loki: every process, the web app included, logs to the terminal
(`docker compose logs`).

## API contract

`backend/openapi.json` is committed and the web client is generated from it. After changing an API route or
schema, run `make openapi` and commit the result; a test fails if it is stale. Never hand-write API types in the
web app.

- Routes a client uses without signing in, for a business named in the path, live under `/api/public` (the
  availability route is the first). They open `tenant_context` from the path's tenant id, are rate limited per IP,
  answer 404 for anything the business doesn't own, and return no personal data beyond what a client must see.
  A route named by a slug instead (the booking page) resolves the tenant from it first, then calls `join_tenant`
  inside the same `SessionLocal.begin()`, rather than opening `tenant_context` directly.
- `POST /api/csp-reports` (ZIF-236) is the one write whose body is not `application/json`: browsers send their
  Content-Security-Policy violation reports there as `application/csp-report` (`report-uri`) or
  `application/reports+json` (`report-to`), and `json_only` lets those two types through on that path alone. That
  is no CSRF defence there, as a browser delivers a report cross-site with no preflight; the route needs none: a
  cross-site report carries no cookie, the route reads none, and its only state is its own rate-limit row. It answers
  204 to everything it accepts (rate limited, malformed or dropped included), because Chrome retries any other
  answer. It drops, before any database work, a report whose `Sec-Fetch-Site` is present and not `same-origin`, and
  one arriving while two limiter calls are already running.
- The business's `contact_email` setting is its public address on purpose (ZIF-99): the booking page
  (`BookingPageOut.contact_email`) and the manage-link answer (`LinkedBooking.booking.contact_email`) carry it, and the
  Settings hint keeps telling the owner that clients see it. Every use of it (those two and the Reply-To) answers
  only an address its inbox has confirmed (ZIF-232, 0087). The web app renders it only as text and links it only through
  `mailtoHref` (`frontend/lib/contact.ts`), never by building a `mailto:` itself.

## Translations

English (`en`) is the source for every catalog (`frontend/messages`, `landing/strings`). Add a key to English
first, then to `nl` and `pt` with the same `{placeholders}`; `node scripts/check-catalogs.mjs` (part of
`make lint`) enforces it.

Frontend lint also runs `frontend/scripts/check-code-strings.mjs` over `frontend/lib` and `frontend/app`.
It catches prose in string literals, template pieces and concatenations, including common UI text fields.
It uses TypeScript syntax and token shape, not data-flow analysis: unlabelled identifier-shaped words,
lowercase kebab/dotted tokens and all-capital codes may still be machine keys. Intrinsic `data-*` attributes
are treated as machine data; do not use them for visible copy. JSX text remains covered by `react/jsx-no-literals`.

Put prose in the message catalogs. A justified machine string can use `// i18n-allow: <reason>` on its line
or the immediately preceding line. Inside a JSX expression, use `/* i18n-allow: <reason> */` beside the literal.
The reason is required, and the comment does not exempt later lines. Localized legal files are also catalogs;
the check identifies them from message-catalog filenames, so adding a language needs no checker change.

### Which language a person sees (ZIF-102)

A person's language is their own: `users.locale`, set with `PUT /api/session/locale`, the same in every business
they belong to. NULL means they chose none. The business's `language` setting is only a fallback.

- A signed-in viewer's saved language wins over the URL and the browser on the console and non-personal public
  pages. Booking, checkout, manage, invite and account pages use the URL's language (ZIF-146).
- Signed in with no saved language: in the console, the browser's language, else the business's; on a public page,
  the URL's.
- A guest: the URL's. An address without a language (`/`, a shared `/{slug}`) gets the browser's
  (Accept-Language), else English (`routing.defaultLocale`).
- An email: the recipient's own language, else the business's. Its links carry the language it is written in.

No cookie carries the language (`localeCookie: false`); the stored preference lives on the account. The web app
applies these rules in `resolveLocale` (`frontend/lib/locale.ts`). The console shell and the language button on
non-personal public pages read `GET /api/session` and apply the viewer's saved language. Personal pages and
platform admin pages use the URL locale and never read the business session. Checkout can resume from its address
without an automatic language change. Where the session is read, the language button saves a signed-in viewer's
pick to their account. A pick that could not be saved applies in that tab until the page is loaded again.

### Adding a language

The languages are one list per side: the backend's `Locale` (`backend/app/locales.py`), and on the frontend
`routing.locales` (`frontend/i18n/routing.ts`) with its copy `LOCALES` (`frontend/lib/services.ts`), which
`frontend/tests/locales.test.mjs` checks against the API's enum. Adding one also needs:

- a migration widening the database's checks: `users.locale`, `email_tokens.locale`, `clients.locale`,
  `booking_holds.locale`, and the per-language JSON key checks on `services.name`, `services.description` and
  `bookings.service_name`;
- every mail template in `backend/app/mail_templates`, and `PAYMENT_LINES`, `DATE_FORMAT` and `_money`'s number
  format in `backend/app/mail.py`;
- the message catalogs (`frontend/messages`, `landing/strings`);
- `STRIPE_LOCALE` and `TURNSTILE_LANG` on the booking page.

## Configuration

Every environment variable our own code reads starts with `ZIF_` (`ZIF_API_URL`, `ZIF_APP_VERSION`,
`ZIF_DATABASE_URL`), so it is obvious which variables belong to ziftbook when configuring an environment. The API
sets this once with `env_prefix="ZIF_"` on its settings class. Variables defined by other tools keep their own
names (`NODE_ENV`, `POSTGRES_*`, `PG*`, `CLOUDFLARE_API_TOKEN`). `node scripts/check-env-names.mjs` (part of
`make lint`) enforces it.

Deployment settings are environment variables read at runtime; never add `NEXT_PUBLIC_*` variables, which Next.js
bakes into the build. Configuration that code already covers stays in code (`landing/wrangler.jsonc`, the compose
files); managing hosting infrastructure with Terraform is deferred until the platform is chosen (ZIF-20).

### Environment variables

Local dev (`make up`) needs no `.env`: `docker-compose.yaml` sets every variable itself. `.env.example` at the repo
root is for `docker-compose-prod.yaml` only; copy it to `.env` next to that file and fill in the blanks. A row
marked "secret" is never committed and never put in a shared `.env`: in a deployment it resolves from Secrets
Manager, e.g. `{{resolve:secretsmanager:secret-id:SecretString:json-key}}` (see `TurnstileSettings`' comment and
ZIF-38). An empty variable means the default: `env_ignore_empty=True` on the base `Settings` model makes `VAR=""`
(as compose passes an unset optional variable, `${VAR:-}`) behave the same as `VAR` unset.

| Name | Read by | Default | Required in production? | Secret? | What it does |
|---|---|---|---|---|---|
| **Database** | | | | | |
| `ZIF_DATABASE_URL` | api, worker | none | yes | yes | The API's is `ziftbook_app`'s connection string; the worker's is `ziftbook_worker`'s (ZB-08). Keep the two in separate secrets: an API on the worker's URL could mint email tokens and set invite tokens itself. A worker on `ziftbook_app`'s fails every sign-up, reset and invite email, and logs a WARNING at startup. The API logs an ERROR at startup when its role is not `ziftbook_app`. |
| `ZIF_MIGRATE_DATABASE_URL` | migrations | none | yes | yes | `ziftbook_migrate`'s connection string, used to run Alembic and the admin CLI (`python -m app.admin`). Never give it to the API or the worker: `ziftbook_migrate` owns the schema, so it can change or turn off row-level security. |
| `ZIF_POSTGRES_PASSWORD` | compose | none | yes | yes | Postgres superuser password. |
| `ZIF_MIGRATE_PASSWORD` | compose (`bootstrap.sql`) | none | yes | yes | `ziftbook_migrate` role password; required by `bootstrap.sql`, which checks it before it creates or changes any role and stops non-zero when it is unset or empty (an empty one would clear the role's password). A run it stops changes nothing: set the password and run it again. |
| `ZIF_APP_PASSWORD` | compose (`bootstrap.sql`) | none | yes | yes | `ziftbook_app` role password; required by `bootstrap.sql`, which checks it before it creates or changes any role and stops non-zero when it is unset or empty (an empty one would clear the role's password). A run it stops changes nothing: set the password and run it again. |
| `ZIF_WORKER_PASSWORD` | compose (`bootstrap.sql`), tests | none (tests: `ziftbook_worker`) | yes | yes | `ziftbook_worker` role password (ZB-08); required, by `docker-compose-prod.yaml` and by `bootstrap.sql`, which checks it before it creates or changes any role and stops non-zero when it is unset or empty (an empty one would clear the role's password). A run it stops changes nothing: set the password and run it again. Every environment's database init (whatever runs `bootstrap.sql`) needs it, before the migrations of the release that adds the role. |
| **Mail** | | | | | |
| `ZIF_MAILGUN_API_KEY` | worker | `""` | needed to send mail | yes | Mailgun sending API key. Unset: the worker logs `mail: "off"` and every email job fails (and retries) until it is set. |
| `ZIF_MAILGUN_DOMAIN` | worker | `""` | needed to send mail | no | Mailgun sending domain; mail goes from `no-reply@` it. |
| `ZIF_MAILGUN_REGION` | worker | `eu` | no | no | `eu` or `us`: which Mailgun API host the account lives on. |
| `ZIF_MAILPIT_URL` | worker | none | no (development only) | no | Mailpit's base URL; with no Mailgun key, mail goes to its HTTP send API. Never SMTP. |
| `ZIF_APP_URL` | api, worker | `http://localhost:3000` | yes | no | The public web URL: where links in emails point (worker) and where Stripe sends an owner back after onboarding, and the Apple Pay domain (api). Must be the public web URL in production, on both. |
| **Photo storage** | | | | | |
| `ZIF_S3_ENDPOINT` | api, worker, frontend, ledger CLI | `""` | yes (the erasure ledger's, and photos') | no | The S3-compatible API (production and staging: the object store's S3 endpoint; compose: SeaweedFS). No default in code. The erasure ledger needs it on the worker and the `reapply` pod: unset, the worker logs `erasure_ledger: "off"` (below). While any of the first six variables here is unset the API logs a WARNING at startup (`storage: "off"`) and answers 503 `photos_unavailable` to a photo; startup never fails over it. The web app allows uploads to its origin in the pages' Content-Security-Policy (ZB-12) unless `ZIF_S3_PUBLIC_ENDPOINT` is set: give it the API's value. |
| `ZIF_S3_UPLOADS_BUCKET` | api | `""` | for photos | no | Where the browser PUTs the original (presigned, 5 minutes). Nothing deletes from it: give it a 1-day lifecycle rule and a CORS rule allowing PUT with `content-type` from the web app's origin. |
| `ZIF_S3_MEDIA_BUCKET` | api, worker | `""` | for photos | no | Where the resized variants are written, served publicly from `ZIF_MEDIA_URL`. |
| `ZIF_S3_ACCESS_KEY_ID` | api, worker | `""` | for photos | no | Access key id for both buckets. |
| `ZIF_S3_SECRET_ACCESS_KEY` | api, worker | `""` | for photos | yes | Its secret. |
| `ZIF_MEDIA_URL` | api, frontend | `""` | for photos | no | Where the media bucket is served from (a custom domain origin, no trailing slash needed); photo URLs start with it. Unset: services list no photo. The web app allows images from its origin in the pages' Content-Security-Policy (ZB-12), read per request; give it the API's value. |
| `ZIF_S3_PUBLIC_ENDPOINT` | api, frontend | `""` | no (development only) | no | The host the browser reaches the store on, when `ZIF_S3_ENDPOINT` is a compose service name; presigned upload URLs use it, and the web app's Content-Security-Policy allows uploads to it. Never set in a deployment. |
| **Erasure ledger** | | | | | |
| `ZIF_ERASURE_LEDGER_BUCKET` | api (presence only), worker, ledger CLI | `""` | yes | no | The dedicated bucket of the erasure ledger (ZIF-58, "Erasure operations"), on `ZIF_S3_ENDPOINT`. Give it a 14-day bucket lock rule on `erasures/` and a lifecycle rule that deletes entries after 15 days ("Erasure operations": the retention and its reasons, and the checks before deploy). Unset outside localhost (`ZIF_APP_URL`): erasure answers 503 `erasure_unavailable`, and the API logs a WARNING at startup (`erasure_ledger: "off"`). The worker logs `erasure_ledger: "off"` when any of it, `ZIF_S3_ENDPOINT` and the key below is unset, with an ERROR outside localhost: erasures still commit and their ledger jobs give up until it is set. A forgotten `ZIF_APP_URL` defaults to localhost and lifts both the 503 and the ERROR (as it does for the other development-only allowances): set it everywhere. |
| `ZIF_ERASURE_LEDGER_ACCESS_KEY_ID` | worker, ledger CLI | `""` | yes | no | Access key id for the ledger bucket only: the worker's has object read and write (it looks before it writes, so a write-only key fails every job), the operator's `reapply` pod's object read only; `backfill` needs none. Never the photo buckets' key. |
| `ZIF_ERASURE_LEDGER_SECRET_ACCESS_KEY` | worker, ledger CLI | `""` | yes | yes | Its secret. |
| **Payments** | | | | | |
| `ZIF_STRIPE_SECRET_KEY` | api, worker | `""` | for payments | yes | Stripe secret key (`sk_...`), for the platform account that owns the Connect accounts. The worker needs only this one (events, and later releases and refunds). Unset (any of the three): payments off, booking pages book without a payment step, WARNING at startup (`payments: "off"`). |
| `ZIF_STRIPE_WEBHOOK_SECRET` | api | `""` | for payments | yes | Signing secret (`whsec_...`) of the Connect webhook endpoint `/api/stripe/webhook`. Unset (any of the three): payments off, booking pages book without a payment step, WARNING at startup (`payments: "off"`). |
| `ZIF_STRIPE_PUBLISHABLE_KEY` | api | `""` | for payments | no | Stripe publishable key (`pk_...`), public by design: the booking page needs it to render the card form. Unset (any of the three): payments off, booking pages book without a payment step, WARNING at startup (`payments: "off"`). |
| `ZIF_STRIPE_BILLING_WEBHOOK_SECRET` | api | `""` | for billing | yes | Signing secret (`whsec_...`) of the platform billing webhook endpoint `/api/stripe/billing-webhook` (ZIF-79: subscription events), never the Connect one's: an event signed with the other is refused. Unset (or `ZIF_STRIPE_SECRET_KEY` unset): that endpoint answers 503 `billing_unavailable` and Stripe retries. |
| **Google Calendar** | | | | | |
| `ZIF_GOOGLE_CALENDAR_CLIENT_ID` | api, worker | `""` | for Calendar enrollment | no | OAuth client identifier. Unset: enrollment unavailable; generic API and worker startup still succeeds. |
| `ZIF_GOOGLE_CALENDAR_CLIENT_SECRET` | api, worker | `""` | for Calendar enrollment and credential refresh | yes | OAuth secret held as SecretStr; never sent to the frontend. Unset: Calendar operations stay unavailable, without losing pending cleanup or stopping other work. |
| `ZIF_GOOGLE_CALENDAR_REDIRECT_URI` | api | `""` | for Calendar enrollment | no | Exact `ZIF_APP_URL` origin plus `/api/google-calendar/callback`, with no query or fragment; HTTPS except on loopback. A configured mismatch is refused when the lazy Calendar settings are read. Unset: enrollment unavailable. |
| `ZIF_GOOGLE_CALENDAR_KEKS` | api, worker, rewrap command | `""` | for Calendar credentials | yes | SecretStr JSON object of unique opaque key IDs to strict canonical base64 of exactly 32 random bytes. No built-in key and no TOTP key reuse. Missing or invalid keys disable crypto; there is no plaintext fallback. Retain old decrypt keys through rotation and the backup window. |
| `ZIF_GOOGLE_CALENDAR_ACTIVE_KEY_ID` | api, worker, rewrap command | `""` | for Calendar credentials | no | Must name a key in the validated keyring. New envelopes and rewraps use it; retained keys still decrypt. Unset or unknown: crypto unavailable. |
| `ZIF_GOOGLE_CALENDAR_CONNECT_ENABLED` | api | `false` | no | no | Future enrollment gate only. Does not disable cleanup or freshness protection. This storage release creates no connections and makes no Google calls. |
| `ZIF_GOOGLE_CALENDAR_REQUESTS_PER_MINUTE` | api, worker | `60` | no | no | Shared project request budget, a canonical decimal integer from 1 to 100000. Invalid input is flagged by `request_budget_valid`; cleanup uses 60 and enrollment must stay disabled. Read lazily so a bad value cannot prevent worker startup. |
| **Security** | | | | | |
| `ZIF_TURNSTILE_SECRET` | api | `""` | yes, or `ZIF_TURNSTILE_DISABLED` | yes | Cloudflare Turnstile secret, checked on public bookings, sign-up and password-reset requests, and on a sign-in, invite acceptance or admin sign-in once repeated wrong passwords ask for a challenge (429 `challenge_required`). Unset: every booking, sign-up and reset request is refused (403 `turnstile_failed`), no challenge can be passed, and the API logs an ERROR at startup, unless `ZIF_TURNSTILE_DISABLED=true`. |
| `ZIF_TURNSTILE_DISABLED` | api | `false` | no | no | `true` skips the Turnstile check when no secret is set (development, CI, tests): bookings, sign-up and reset requests need no token, and a sign-in challenge accepts any token. Ignored when a secret is set. Never on a public deployment: the API logs an ERROR at startup when `ZIF_APP_URL` is not localhost. |
| `ZIF_TURNSTILE_SITE_KEY` | frontend | none | no | no | Cloudflare Turnstile site key, rendered on the public booking page, the sign-up and forgot-password forms, and the sign-in, invite and admin sign-in forms when the API asks for a challenge. Empty counts as unset: no widget, and a challenged sign-in says to try later. Set both the site key and the secret, or neither: a site key with no secret shows a widget while the API refuses every booking, sign-up and reset; a secret with no site key never gets a token to check, so those are refused too. Never `NEXT_PUBLIC_*`: read server-side at request time (`process.env`, ZIF-56's page loader), not baked into the client bundle at build time. |
| `ZIF_SETUP_TOKEN` | api | `""` | until setup is done | yes | First-run setup token (ZIF-70): whoever sends it to `/setup` on an install with no account yet becomes the platform admin. At least 32 characters (`openssl rand -base64 32`); unset or shorter refuses setup (503 `setup_not_configured`), and the API logs an ERROR at startup while setup is still to be done. Once anyone has an account setup answers 409 whatever the token, so it can be removed afterwards. The development token from `docker-compose.yaml` counts as unset when `ZIF_APP_URL` is not localhost. |
| `ZIF_TOTP_KEY` | api | `""` | yes, once an admin exists | yes | Encrypts every platform admin's TOTP secret (ZIF-71): base64 of exactly 32 bytes (`openssl rand -base64 32`), AES-256-GCM. Unset or invalid: the API logs an ERROR at startup and admin TOTP answers 503 `second_factor_unavailable`, while recovery codes still work. Back it up with the database credentials: losing or changing it makes every stored secret unreadable, and each admin then re-enrols with `python -m app.admin enrol`. The development key from `docker-compose.yaml` counts as unset when `ZIF_APP_URL` is not localhost. |
| `ZIF_RATE_LIMIT_KEY` | api, worker | `""` | recommended | yes | Pepper for rate-limit keys (ZB-25): the email or IP in every key becomes its HMAC-SHA256 under this key, so `rate_limits` holds no addresses and nothing a guess can be checked against (the worker's per-recipient email limits too). At least 32 characters (`openssl rand -base64 32`). Unset or shorter keeps the plain form and the API and worker log a WARNING at startup. Setting or changing it changes every key, so counters start again once. The development key from `docker-compose.yaml` counts as unset when `ZIF_APP_URL` is not localhost. |
| `ZIF_TESTS_ALLOW_DB` | tests | unset | no | no | Test suite only. The suite refuses a database host other than `localhost`, `127.0.0.1`, `::1` or `postgres`, because it drops and recreates databases; set this to the exact database name to allow one remote database. Never point it at a shared or production database. |
| `ZIF_CSP_ENFORCE` | frontend | `false` | no | no | `true` enforces Content-Security-Policy everywhere (ZB-12: scripts only with the page's nonce). Otherwise, the booking, checkout, manage, invite and account pages still enforce unless `ZIF_CSP_PERSONAL_REPORT_ONLY` is true. Other pages send `Content-Security-Policy-Report-Only`. Read when the web server starts. Turn it on in staging first, once a booking with a card and Turnstile and an admin sign-in show no violations (the API's `csp violation` lines and `ziftbook.csp.violations`, with `ZIF_CSP_REPORT_URL` set; else the browser console), then in production. No violations is only evidence when reports are arriving (ZIF-236): while those pages are exercised, the `csp reports dropped` lines must show no `cross_site` count (the API drops a report whose `Sec-Fetch-Site` is not `same-origin`, so a browser that labelled its own reports otherwise would look clean), and in each of Chrome, Firefox and Safari a deliberate violation (`document.body.setAttribute("style", "color: red")` in the console on a staging page) must have produced its `csp violation` line (`style-src-attr`, `inline`). |
| `ZIF_CSP_PERSONAL_REPORT_ONLY` | frontend | `false` | no | no | When global enforcement is off, `true` returns the booking, checkout, manage, invite and account pages to report-only. Restart the web service to apply the emergency switch. |
| `ZIF_CSP_REPORT_URL` | frontend | unset | no | no | Where browsers send Content-Security-Policy violation reports (ZIF-236): this deployment's own web origin plus `/api/csp-reports` (production `https://app.ziftbook.com/api/csp-reports`, staging `https://dev.ziftbook.com/api/csp-reports`), named in every page's policy (`report-uri`, and `report-to` through a `Reporting-Endpoints` header). The API logs only route templates and categories of what it receives (Logging). Anything but `https://<host>[:port]/api/csp-reports` written exactly so (no credentials, query, fragment, trailing slash or upper case) is refused: reports carry a page's full URL, a checkout's with Stripe's client secret, so they must never reach a collector that keeps it. A page names the URL only when it was served on the URL's own host (the request's `Host`, which Cloudflare's tunnel keeps by default), so a typo'd or another environment's host is never sent reports: such pages name none, and the web logs `csp report url is not this page's host: violations are not reported` (WARNING, once per process, never a host). Unset or refused: no policy names one; the web's `started` line says `csp_reports: "off"`, and a refused value also logs `csp report url refused: violations are not reported` (WARNING). Unsetting it turns reporting off without a build. Read when the web server starts. |
| `ZIF_TRUSTED_PROXIES` | api | `""` | yes | no | Addresses whose `X-Forwarded-For` the API believes (production and staging: the pod network's CIDR; compose: the web app's `172.28.0.10`). Empty trusts nobody. |
| `ZIF_CLIENT_IP_HEADER` | frontend | none | yes, behind a proxy | no | Header the web app trusts for the visitor's address (production and staging: `cf-connecting-ip`). Set only behind a proxy that overwrites it; unset there, every visitor shares the proxy's address and its per-IP limits. |
| **Logging** | | | | | |
| `ZIF_LOG_LEVEL` | api, worker, migrations, frontend | `INFO` | no | no | `DEBUG`/`INFO`/`WARNING`/`ERROR`. |
| `ZIF_LOG_FORMAT` | api, worker, migrations, frontend | `json` | no | no | `json` or `text`. |
| `ZIF_LOG_SQL` | api, worker, migrations | `false` | no | no | Logs SQL statements (never values) when the level is `DEBUG`. |
| **Runtime** | | | | | |
| `ZIF_APP_VERSION` | api, frontend | `dev` | no | no | Baked into the backend and frontend images at build time. |
| `ZIF_APP_REVISION` | api, frontend | `dev` | no | no | Git sha of the build, baked into the backend and frontend images. |
| `ZIF_SHOW_VERSION` | frontend | none | no | no | `true` shows the version line (`v0.27.1 · 315a9c5`) at the bottom of the console sidebar and More sheet and in the booking pages' footer. Only staging sets it. Read server-side per request, never `NEXT_PUBLIC_*`. |
| `ZIF_HEALTHCHECK_URL` | worker | none | no | no | Pinged after every successful loop. |
| `ZIF_RETENTION_HOLD_UNTIL` | worker | none | no | no | An incident's evidence hold (ZIF-235): a plain date, `YYYY-MM-DD`, from tomorrow to 90 days ahead, exclusive: the hold lasts until 00:00 UTC on that date. Until then the retention sweep keeps audit events, platform audit events, booking-event addresses and consent addresses; sessions, rate limits, contact email senders, admin sessions, account sessions, past Google busy times and expired calendar OAuth attempts are still swept. It shows in the `worker started` line, the worker logs a WARNING at startup, and every sweep line is a WARNING while it holds; at 00:00 UTC on its date it ends by itself. Today's date or an earlier one holds nothing and logs an ERROR at startup (a mistyped year shows). Any other value (`0`, a datetime, a number, more than 90 days ahead) never turns the hold off and never stops the worker: it holds until fixed, logs an ERROR at startup and on every sweep, and the worker withholds its healthcheck ping, so the alert fires until someone corrects it. Set it in the worker's environment (production and staging: the worker's ConfigMap in the infrastructure repository, then restart the worker; compose: `.env`), and remove it once the evidence is exported. |
| `ZIF_IMAGE_TAG` | compose | none | yes | no | Release tag (`vX.Y.Z`) for the three GHCR images. |
| `ZIF_API_URL` | frontend | none | yes | no | Backend base URL the web app proxies `/api` to. |
| **Telemetry** | | | | | |
| `ZIF_OTEL_EXPORTER_OTLP_ENDPOINT` | compose (api, worker, migrations, frontend) | none | no | no | Feeds `OTEL_EXPORTER_OTLP_ENDPOINT`, the OTLP/HTTP collector endpoint. Unset exports nothing (the off switch). `make observe` sets it to the shared local stack; see Observability. |
| `ZIF_OTEL_EXPORTER_OTLP_HEADERS` | compose (api, worker, migrations, frontend) | none | no | yes | Feeds `OTEL_EXPORTER_OTLP_HEADERS`, the collector's auth headers, e.g. `Authorization=Basic%20<base64 instance:token>`. URL-encoded, comma-separated `key=value` pairs. A malformed entry is dropped without a log line (the SDK's warning would quote the token), and export then fails with an auth error. |
| `ZIF_OTEL_TRACES_SAMPLER` | compose, prod only (api, worker, migrations, frontend) | `parentbased_traceidratio` | no | no | Feeds `OTEL_TRACES_SAMPLER`; `always_off` stops traces with the endpoint still set. Dev compose sets neither sampler variable, so dev stays at the SDK's own default, 100% (`parentbased_always_on`). |
| `ZIF_OTEL_TRACES_SAMPLER_ARG` | compose, prod only (api, worker, migrations, frontend) | `0.1` | no | no | Feeds `OTEL_TRACES_SAMPLER_ARG`. |
| `ZIF_OTEL_TRACES_EXPORTER` | compose (api, worker, migrations, frontend) | `otlp` | no | no | Feeds `OTEL_TRACES_EXPORTER`; `none` turns traces off with the endpoint still set. Any other value (`otlp`, unset) means on; only `otlp` is implemented. |
| `ZIF_OTEL_METRICS_EXPORTER` | compose (api, worker, migrations, frontend) | `otlp` | no | no | Feeds `OTEL_METRICS_EXPORTER`; `none` turns metrics off with the endpoint still set. Any other value (`otlp`, unset) means on; only `otlp` is implemented. |
| `OTEL_SERVICE_NAME` | api, worker, migrations, frontend | `ziftbook-api`/`ziftbook-worker`/`ziftbook-migrations`/`ziftbook-web` | no | no | Read by the OTel SDK itself; each process sets its own default if unset. Not set by compose. |
| `OTEL_RESOURCE_ATTRIBUTES` | api, worker, migrations, frontend | none | no | no | Read by the OTel SDK itself; extra resource attributes. Not set by compose. |

`node scripts/check-env-names.mjs` (part of `make lint`) fails if a `ZIF_*` name read in code, or in a compose
file, is missing from this table. Any name beginning with `OTEL_` is allowed everywhere: those are read by the
OpenTelemetry SDK itself, never by our own config classes.
