# Main account provisioning (New API)

An operator-side command for the Main account projection and backfill. It is **not**
a web route and must only receive profiles provided by the existing trusted Main
account authority: enabled, verified accounts from the fixed Main issuer. Never
call it with a browser payload, an unverified profile, or identity claimed by email.
The calling worker owns authentication, activation checks, and safe retry scheduling.

The command accepts one JSON object on stdin: `subject` (the canonical, stable
Main ID as a string), `username` and `email` (current verified Main profile).
`email` may be explicitly null for an active, phone-verified Main account.
Empty or omitted email is rejected; a null email is never an identity match key.
The profile travels only over private stdin, never args or stdout. Supply
`--apply` to create a missing account, or omit it for the read-only comparison.
Successful stdout is a single JSON object, e.g. `{"status":"missing"}`.
Statuses: `present`, `missing`, `created`, and `conflict`. Any other failure
exits nonzero and emits a fixed diagnostic without profile or DSN values.

- Uses existing New API OAuth provider 1 (`pingxingxian`) and its configuration
  guard; no migration, no provider creation or changes, no user sessions.
- Existing active bindings are left unchanged. Defunct bindings, and any
  username or email matches owned by another account (including soft deletions),
  return `conflict`. Record for operator review; do not merge or relink.
- A fresh common user and subject binding are written in a single transaction,
  with zero credits in normal projection mode and without password, API key, session, role promotion or rewards.
- Use the reviewed application's database configuration privately. For SQLite,
  set the absolute path of an existing database; never create an empty one.
  SQL connections should use a restricted credentials scope. Read-only staging
  accepts read privileges; applying needs insert privileges on the two output
  tables and the native provider row lock. Keep a database backup policy, but
  this command does not duplicate backups or write data outside its transaction.

## Build and verify

Build from the verified expanded pkce.16 (or later compatible reviewed) source
directory, with the same pinned Go toolchain and dependency cache as the normal
release. This separate tool does not alter the running New API server binary.

```sh
go test -mod=readonly /path/to/overlays/scripts/main-account-provision/main.go /path/to/overlays/scripts/main-account-provision/main_test.go
go build -mod=readonly -buildvcs=false -o /path/to/operator-bin/main-account-provision /path/to/overlays/scripts/main-account-provision/main.go
```

In the private runner, mirror the reviewed settings `SQL_DSN` (or
`SQLITE_PATH`), `MAIN_OAUTH_ACCOUNT_SYNC_ENABLED=true` and
`CUSTOM_OAUTH_PKCE_PROVIDERS` with the pinned provider. Start with isolated fixtures,
then compare in read-only mode. Recheck the Main subject is still verified and
active immediately before apply. Confirm first existing SSO login resolves the
same provider+subject, not a second account, before enabling live consumers.

## Registration-only credit

The Main registration worker, **not a browser or the backfill command**, adds
`--signup-credit` to preview and `--signup-credit --apply` to confirm. A fresh
signup accepts an optional `display_name`; legacy calls still default to username.
Both the private adapter and the trusted OAuth profile accept 32/80/254 Unicode
characters for username/display name/email, without shortening them. Native local
registration validation is unchanged. Verified phone-only records use JSON null
for email, never a fabricated mailbox in New API.

Build the private binary and the gateway against the matching complete source.
Use `patches/new-api-phone-signup-profile.patch` only on the pre-phone baseline;
the models62.2-reasoning source already includes that behavior. On the phone-aware
source apply `patches/new-api-unified-signup-profile-limits.patch`; its companion
`-tests.patch` is only for verification. Keep the running gateway's other overlays,
source-delivery and recovery entry points. No schema change, SQL batch or automatic rollout.

Configure the operator with the running gateway's exact database **and Redis
configuration if enabled**. The campaign reads the live stored quota unit (native
default only if absent); one USD must resolve to a positive integer, and the global
new-user gift must be off. Do not start the campaign if the gateway recently changed
these values until effective runtime options agree. Preview is read-only. Apply uses
one already-redeemed promotional voucher keyed by the stable Main subject, including
soft-deleted vouchers in replay checks. No reusable voucher code is issued. The
grant, balance increment and new binding commit together. A later login, retry,
spent balance or quota rate change cannot repeat the grant. The registration path
also needs read/insert on redemptions, read on options and update on that user's quota.
Do not recycle or manually reopen registration vouchers. Unsetting the Main start
time stops new eligibility; never erase balances, bindings or vouchers on rollback.
