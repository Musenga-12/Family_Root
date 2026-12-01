# System Administration

The System Administration console (`#/system-admin`) is where the people who run FamilyRoots manage the whole
platform: accounts, family groups, administrators, the audit log, security monitoring, announcements, settings and
system health. It is separate from **Family Administration** (`#/admin`), where a family's own Admins manage that one
family.

- Code: `backend/app/platform.py` (permissions, authorization, audit log, settings, maintenance mode, owner
  provisioning), `backend/app/routers/sysadmin.py`, `sysadmin_admins.py`, `sysadmin_platform.py`;
  `src/views/sysadmin/`, `src/lib/sysadminApi.js`, `src/lib/PlatformProvider.jsx`.
- Every endpoint: [API.md](API.md) (generated from the code), tag *system administration*.
- Database: migration `0004` (below).

## Two levels of administration

| | Family administration | System administration |
|---|---|---|
| Who | A family's Admins (`User.role == "Admin"`) | The platform owner and appointed System Administrators (`platform_admin` table) |
| Scope | Their own family only | The whole platform |
| Roles | Admin › Custodian › Contributor › Viewer | Owner › Administrator (with chosen permissions) |
| Where | `#/admin` | `#/system-admin` |

They never mix. Being a family Admin gives no platform permission, and a platform permission gives no say inside any
family (an administrator can't read a family's memories, stories, records or messages, or its join code). Family
roles and their rules are unchanged by this module, and tests check they still behave as before.

Every account still belongs to exactly one family (`user.family_id` is required), so a System Administrator is also an
ordinary member of some family. That is by design: it keeps one account table and one sign-in.

## The role hierarchy

**Original owner.** Exactly one (a partial unique index in the database allows no second one). Holds every
permission, always, whatever is stored. Created and handed over **only** by `backend/scripts/provision_owner.py`,
which needs the server's database settings. No API endpoint, email address, registration or web page can make, change,
suspend or remove the owner. The owner's family can't be suspended and the owner's account can't be suspended or
deactivated from the console.

**System Administrators.** Appointed by invitation, with only the permissions they were given. The server enforces:

- Nobody changes their own administrator access (permissions, suspension, revocation) or their own account.
- An administrator can only give permissions they hold; only the owner gives `admins.manage`; only the owner changes an
  administrator who has `admins.manage`. So no administrator can create a peer able to act against them.
- An administrator's account can't be suspended or deactivated, nor their family suspended, while they hold
  administrator access: revoke it first. This keeps the order of operations visible in the audit log.
- When an inviter loses `admins.manage` (or their access), their open invitations stop working.

### Permissions

| Permission | Allows |
|---|---|
| `dashboard.view` | The Overview: statistics and trends |
| `users.view` | Accounts, their family and role, account history; family members' email addresses |
| `users.manage` | Suspend, reactivate and deactivate accounts (needs `users.view` too) |
| `families.view` | Family groups, their administrators and members, how much they hold (never what) |
| `families.manage` | Suspend and reactivate families (needs `families.view` too) |
| `audit.view` | The full audit log |
| `security.view` | Sign-in monitoring, suspicious activity, security events, the top bar's alerts |
| `announcements.manage` | Create, edit, publish, schedule and archive announcements |
| `settings.manage` | Platform settings, including maintenance mode and registration |
| `health.view` | System health |
| `admins.manage` | Invite administrators; change, suspend, reactivate and revoke them (owner-only to give) |

Every request is checked by the server against the database (`require_platform(...)` in `app/platform.py`), so a
change takes effect on the next request. The web app hides what an administrator can't use, but that is only
convenience. Not signed in: 401. Signed in without the right: 403, and the refusal is written to the audit log.

## Setting up the original owner

The owner is an ordinary FamilyRoots account first. **Never** use a sample (`@example.com`) account in production; a
production server refuses them anyway.

### Development

```powershell
cd backend
.venv\Scripts\Activate.ps1
python seed.py                                                  # optional: the sample family
python scripts/provision_owner.py mary@example.com              # preview: shows what would change
python scripts/provision_owner.py mary@example.com --apply      # mary becomes the owner
```

Sign in as that account in the web app: **System Administration** appears in the account menu.

### Production

1. Deploy this release (migration `0004` applied first, see below).
2. In the web app, **Create account** with the owner's real email address and a strong password.
3. Run the script with access to the production database, either from Render (the service → **Shell**) or from your
   computer with the production `DATABASE_URL` set only for that command (as in DEPLOY.md, section 3):

   ```bash
   cd backend   # Render's shell starts here already (rootDir: backend)
   python scripts/provision_owner.py owner@yourdomain.org            # preview
   python scripts/provision_owner.py owner@yourdomain.org --apply
   ```

4. Sign in as the owner, open **System Administration**, and check that **Audit log** shows `Owner provision`.

The script refuses when an owner already exists. To hand ownership over, use `--transfer --apply`: the previous owner
stays an administrator with every permission and can then be revoked by the new owner. Both steps are recorded.

## Inviting an administrator

1. The owner (or an administrator with `admins.manage`) opens **Administrators → Invite an administrator**, enters
   an email address and ticks permissions (only those they may give are enabled).
2. The server stores the invitation with a **hash** of a random 256-bit token, the permissions, and an expiry
   (`admin_invite_days`, 7 by default). The link is emailed when email is configured, and shown once to the inviter in
   any case (it can't be shown again: the token isn't stored).
3. The invited person opens `#/system-admin/accept?token=…`. Signed out, they choose **Log in** or **Create an account**
   with the invited address. Registration with the invitation works even while registration is limited, but it only
   makes an ordinary account (a new family). It never grants anything.
4. Signed in with the invited address, they confirm it (**Email me a confirmation link**, a 24-hour single-use link).
5. They press **Accept**. The server checks, in order: the token exists; it isn't revoked, used or expired; the account's
   email is the invited one; that email is confirmed; they aren't already an administrator; the inviter can still give
   what was offered. It then claims the invitation in one conditional `UPDATE`, so the same link can't be used twice
   even by simultaneous requests, and appoints them with the offered permissions the inviter still holds.
6. Every step is in the audit log, including each refused attempt with its reason (`admin.invite`,
   `admin.invite.accept` success or failure, `admin.invite.revoke`, `email.verified`).

Open invitations can be withdrawn on the same page; the link stops working at once. Accepting needs working email (to
confirm the address). Until email is configured in production, appoint administrators only after setting it up
(DEPLOY.md → Email).

## What each part does

- **Overview:** live counts (accounts by status, families, people in trees, administrators, open invitations), a
  database check, trends per day (new accounts, new families, sign-ins, failed sign-ins, administrative actions) for
  7/30/90 days, and the latest registrations, families, administrator actions, sign-ins and security events. Each
  list is only sent to administrators allowed to see it.
- **Users:** search by name, email or account number; filter by status and registration date; sort; page. An
  account's page shows its family and role there, sign-ins, email confirmation and its history.
  - *Suspend* (reason required): signed out everywhere at once (every token is refused from the next request) and
    can't sign in; nothing is changed or deleted. Separate from a family's own "remove access".
  - *Deactivate* (reason required): suspended, and scheduled to close in 30 days through the same closure as when
    someone closes their own account (profile, messages and settings go; the family keeps its tree, memories and
    stories).
  - *Reactivate* undoes either, including the scheduled closure. Nothing is ever hard-deleted from here.
- **Families:** search, filter, sort, page; a family's page shows its administrators and members, counts of what it
  holds, and its administrative history. *Suspend* (reason required) signs out and blocks every member until
  *Reactivate*; memberships, roles and content stay exactly as they are. The console has **no** access to private
  family content. Opening such content would need its own permission, a stated purpose and its own audit trail, and
  has deliberately not been built.
- **Administrators** and **Permissions:** as above. Permissions also shows who holds what (with `admins.manage`).
- **Audit log:** search; filter by category, action, result, administrator, resource and dates; page; open any entry
  for its details.
- **Security:** sign-ins, failed sign-ins (all and administrators'), refused requests to System Administration,
  *suspicious activity* (accounts or addresses with at least `failed_login_alert` failures in the period), sign-ins
  whose token may still be valid, suspension history, administrator activity, and a filterable event list. The bell in
  the console's top bar shows the last 24 hours.
- **Announcements:** draft → publish (now, or scheduled with a start and/or end time) → archive. Live ones appear to
  every signed-in member as a banner marked *FamilyRoots · …*, separate from the family's notification bell; members
  can hide one on their device.
- **Settings:** platform name; registration (*open*, *invitation only*: join by invitation or family code, no new
  families, or *closed*); maintenance mode and its message; available languages and the default; administrator
  invitation lifetime; the suspicious-activity threshold.
- **System health:** checked on request and every 30 seconds while open: database (latency), schema at the code's
  migration, email delivery state, file storage (local disk is checked for writing; Supabase is reported as
  *not checked* rather than assumed healthy), version, environment, uptime, last successful check, server errors since
  start. No addresses, keys or passwords.

### Maintenance mode

While on, every API request answers `503` with the message, except: signing in and the other `/auth/` routes, `/me`,
`/platform/status`, `/announcements`, `/admin-invitations/…`, `/system-admin/…` and `/health`. Requests from an
active System Administrator are always let through. The owner can therefore never be locked out: they can sign in,
use the archive and turn it off. Members see a maintenance screen in the app. If the setting ever had to be cleared
without the console:
`UPDATE system_setting SET value='{"v": false}' WHERE key='maintenance_enabled';` (then wait 5 seconds for the cache).

## The audit log

One table, `audit_event`, holds three categories: `admin` (every administrative change), `security` (administrator
sign-ins, refused System Administration requests, invitation acceptance attempts) and `auth` (members' sign-ins and
failed sign-ins, email confirmation). Each entry has an id, time, actor (account id, name and platform role at that
time), action, result (`success`, `failure`, `denied`), resource type and id, the visitor's address (from
`TRUSTED_PROXY_HOPS`, as for the attempt limits) and details.

It never stores passwords, tokens, invitation links or private family content. A failed sign-in for an address with no
account stores only a 16-character fingerprint of the address (a SHA-256 prefix), enough to group repeated attempts.

Protection from change: the API has no route that changes or deletes an entry (a test checks this), and on PostgreSQL
migration `0004` adds triggers that refuse `UPDATE`, `DELETE` and `TRUNCATE` on the table. A database role that owns
the table can still drop the triggers, so for stronger guarantees run the app with a database role that doesn't own
the tables, and keep regular backups (DEPLOY.md → Backups). `actor_user_id` deliberately has no foreign key, so the log
never blocks, and is never changed by, anything done to accounts.

The log only grows. At this platform's size that is fine for years; if it ever needs trimming, export and archive
old rows with a reviewed, one-off procedure (it would have to drop the trigger first, on purpose).

## Database migration `0004`

Additive only:

- New tables: `platform_admin`, `admin_invitation`, `audit_event`, `system_setting`, `announcement` and
  `email_verification`, with indexes (status, email, token hash, time, category, action, actor, resource) and foreign
  keys to `user`.
- New nullable columns: `user.email_verified_at`, `user.suspended_at`, `user.suspended_by` (foreign key
  `fk_user_suspended_by`), `user.suspension_reason`, `family.suspended_at`, `family.suspended_by`,
  `family.suspension_reason`.
- PostgreSQL: the audit log's append-only triggers.

Existing rows get `NULL`: not suspended, email not yet confirmed. No existing data is changed. Tests check this against
a database at `0003` holding real-shaped rows, and that the result matches the models exactly.

Applying it in production (DEPLOY.md, section 3): back up first (Neon restore point or `pg_dump`), read the SQL with
`python -m alembic upgrade 0003:0004 --sql`, then `python -m alembic upgrade head`, `alembic current` (0004) and
`alembic check`.

Rolling back: `python -m alembic downgrade 0003` drops the new tables (and with them the audit log, administrators,
settings and announcements recorded since: `pg_dump` them first if needed) and, on PostgreSQL, the new columns. On
SQLite (development only) the new columns are left in place, because SQLite can only drop a column by copying a table
that every other table points at.

## Environment variables

None are new. Everything this module adds is either in the database (settings, which an administrator may change) or
derived from existing variables:

- `FRONTEND_ORIGIN`: the address used in invitation and email-confirmation links.
- `TRUSTED_PROXY_HOPS`: how visitors' addresses are read for the audit log and attempt limits.
- `ACCESS_TOKEN_MINUTES`: how long a sign-in lasts, which is the window for "sign-ins that may still be active".
- `EMAIL_PROVIDER` and the rest of the email settings: needed to send invitations and confirmation links.

Secrets and infrastructure never appear in the console and can't be changed from it.

## Security notes

- **Authorization on the server, on every request.** The console's routes, its permission checks and the hidden
  buttons are conveniences; each endpoint checks for itself, and tests try every System Administration route as a
  signed-out visitor, a Viewer, a family Admin and a Custodian.
- **Immediate effect.** Suspending an account or a family, and suspending or revoking an administrator, apply on the
  next request from every device. Sign-in tokens are stateless JWTs, so there is no session list; the platform
  check is made against the database on each request instead, which is what makes revocation immediate.
- **Tokens and CSRF.** The web app sends a bearer token from `localStorage` (no cookies), so cross-site request
  forgery doesn't apply. The main risk to such tokens is script injection, which the strict Content-Security-Policy
  and React's escaping address (AUDIT.md).
- **Attempt limits.** Invitation lookup and acceptance and email confirmation are limited per visitor, like sign-in.
  The limits are kept in memory (one API process; DEPLOY.md → Known limitations).
- **Multi-factor authentication** isn't implemented. The place for it is marked in `sign_in()` (`routers/auth.py`):
  for an account with an active `platform_admin` row, return a second-factor challenge instead of a token, and
  issue the token after it is verified. Nothing else needs restructuring; `require_platform` could additionally
  require a token claim such as `"mfa": true`.
- **Input validation:** every body and query is a Pydantic model with lengths, patterns and allowed values; free text
  (reasons, announcements) is stored as text and shown with React's escaping.

## Testing

```powershell
cd backend
python -m pytest tests/test_system_admin.py -q     # 156 tests: authorization, hierarchy, invitations, suspension,
                                                   # audit, settings, maintenance, announcements, health, no leaks
python -m pytest tests/test_migrations.py -q       # includes 0004 on existing data, down and up again
python -m pytest -q                                # everything
python scripts/live_sync_check.py src/test/sysadmin.live.test.jsx src/test/sync.live.test.jsx
                                                   # the real console in Vitest against a real throwaway server
cd ..
npx vitest run src/test/SystemAdmin.test.jsx       # the console's screens, guards, dialogs and states
npm test                                           # everything
```

## Recovery

- **The owner lost their password:** they use "Forgot password" (with email), or another family Admin of theirs makes
  a reset link (Family Administration → Reset link), or, as a last resort, someone with database access runs a
  password reset for that account. Ownership is unaffected.
- **The owner's account is compromised:** with database access, run `provision_owner.py <trusted account> --transfer
  --apply`, then from the new owner's console revoke the old account's administrator access, suspend it, and review
  the audit log (filter by its account id). Change `SECRET_KEY` on the server to sign everyone out everywhere if
  needed.
- **The owner is gone for good:** `provision_owner.py <successor> --transfer --apply`, run by whoever controls the
  deployment.
- **An administrator is acting against the platform:** the owner revokes their access (effective on their next
  request), then reviews the audit log for their actions.
- **Locked out by maintenance mode:** System Administrators never are; if no administrator can sign in at all, clear
  it in the database (*Maintenance mode*, above).
- **A bad release:** DEPLOY.md → Backups and recovery; downgrade `0004` only with a backup of its tables.
