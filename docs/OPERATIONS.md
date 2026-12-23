# Operations

## Production release policy

The operator completes code checks and tests locally before release. Direct
production pushes should not repeat lint, type checks, API snapshot comparisons,
architecture checks, test database migrations or application tests, including
the backend suite. Keep existing pull request checks. Build and publish only
what changed. Retain artifact and revision verification, required production
migrations, health checks, failure handling and rollback safeguards.
Keep the release-specific patch order and the legacy rollback guard.

## Runtime and secrets

Use `compose.yaml` as a reference for the existing deployment. Fill `.env.example`
outside the checkout with the current project, image, data mount, network and
secret-file paths. Do not start new defaults against an existing service. The
image tag must identify a reviewed build; record its immutable digest before use.
Keep new data under `/data`. Existing session/crypto secrets must survive upgrades.
Filled files are server-only, in mode 0700 directories and mode 0600 files.

Compose publishes only `127.0.0.1:13000`; public access goes through the explicitly
attached Nginx edge network. Do not expose raw ports. Validate with
`docker compose --env-file /data/parallellines/api/deploy.env config --quiet`.
Do not emit expanded Compose configuration into shared logs.

## Unified browser login (pkce.10 candidate)

The [pkce.10 recipe](../releases/v0.13.2-pkce.10/README.md) adds the explicit
`MAIN_UNIFIED_WEB_LOGIN_ENABLED` switch, defaulting off. When enabled, public
credentials belong only to Main; native `/api/user/login` also rejects Root.
Public pages remain anonymous. New browser proof uses bounded single-process
memory and live Main checks, without changing API keys, Chat relay or billing.

Private Root recovery is separately disabled by default. Enable it only after
explicit UID allowlisting, loopback-only host publishing and unconditional public
proxy denial of both recovery path prefixes are verified. A loopback Host header
alone is not the network boundary. Keep the original password/MFA path; do not
add a public Root exception or infer recovery identity from missing OIDC binding.
This is a local prepared candidate, not evidence of production activation.

## Native login provider

For the default-off legacy mode, use New API's existing root session in its native UI/API; no extra management
token is required. Register a custom OAuth provider with slug `pingxingxian`:

| Field | Value |
| --- | --- |
| client ID | `parallellines-newapi` |
| client secret | Independent server-only value registered with the identity bridge |
| discovery | `https://pingxingxian.space/auth/oidc/.well-known/openid-configuration` |
| authorization/token/UserInfo URLs | Exact values from verified issuer discovery |
| scopes | `openid profile` for the base release; `openid profile email` for profile/account sync |
| User ID field | `sub` |
| username / display name | `preferred_username` / `name` |
| email field | `email` (optional; do not use for identity merging) |
| auth_style | `2` (`client_secret_basic`) |
| callback | `https://api.pingxingxian.space/oauth/pingxingxian` |

The current fixed-version native API is `POST /api/custom-oauth-provider/`.
Authenticate normally and send the matching `New-Api-User` header. Do not record
request bodies, secret values, cookies, or authorization headers. Provider GET
responses and the create response omit the client secret entirely.

Set native options individually, retaining unrelated settings:

```json
{"key":"ServerAddress","value":"https://api.pingxingxian.space"}
{"key":"PasswordRegisterEnabled","value":"false"}
{"key":"RegisterEnabled","value":"true"}
```

`RegisterEnabled` permits first-time OAuth account creation; password registration
remains disabled. Preserve existing root password login as recovery until a
verified owner handover. With account sync disabled, new accounts have the ordinary
role (1); administrator binding remains an authenticated existing-admin operation.
The [pkce.7 opt-in account sync](../releases/v0.13.2-pkce.7/README.md) instead maps
verified current Main `admin` to native admin (10), and `user/moderator` to ordinary
(1), while retaining existing root (100). No email inference or account merging is
allowed. Native registration/invitation quota options keep their existing meaning;
Chat adds no invitation context or extra grants. A normal account must not manage
channels, other users, or quotas. Role revocation is synchronized on verified Chat
requests or OAuth login, not pushed to an otherwise idle API session.

## Models and quotas

Do not store real channel keys in repository files. Keep them server-side and
configure through the native administrator contract. For the OpenAI-compatible
type 1 channel, the base URL is an origin without `/v1`; relay appends the API
path. Confirm actual upstream model IDs before configuration.

The requested catalog is `gpt-6-luna`, `gpt-6.1-terra`, `gpt-6.1-sol`, with Luna
preferred. This document does not create channels, allocate credits, or validate
paid requests. Set native `monitor_setting.auto_test_channel_enabled=false`,
`CHANNEL_TEST_FREQUENCY=0`, and the channel's settings JSON flags
`upstream_model_update_check_enabled=false` and
`upstream_model_update_auto_sync_enabled=false` when paid automated checks are not
approved. The channel `settings` field itself is a JSON string.

Quota accounting is New API-specific. Do not copy LibreChat credit conversions.
SSO establishes identity. Version pkce.2 adds a separate opt-in adapter that maps
verified Chat-client UserInfo to an exact existing native OAuth binding and uses
an independent internal credential per user. See [OAUTH-RELAY.md](OAUTH-RELAY.md)
for its fixed claims, migration, routes, zero-quota model discovery and limits.
Do not pass an SSO access token to stock relay routes or give users a shared key.

Version pkce.3 adds `OPENAI_STANDARD_BILLING_ENABLED=true` for the reviewed three
models on direct official OpenAI Chat Completions/Responses. It consumes actual
upstream usage and exposes matching policy metadata in the native price details.
It does not assign balances or prove actual invoice parity. See
[STANDARD-BILLING-RELEASE.md](STANDARD-BILLING-RELEASE.md). No global legacy ratio
maps are needed for this policy. Missing/invalid usage is an explicit failure,
not a successful zero-cost request.

## Immutable release preflight

Run `python3 -B deploy/plan-release.py /private/path/to/approved-plan.json` from
the existing New API deployment operator. This command cannot pull, build,
write configuration, change feature flags, run migrations, or restart containers.
It checks the current container, its source labels, actual binary, the fixed
loopback status endpoint, the data mount, and the pinned Compose service hash.

The bounded, operator-reviewed JSON has `schema: 1`, `scope` with `project` and
`data_source`, and `before` / `target` identities. Each identity has `image`
(native sha256 image ID, not a tag), `binary_sha256`, `compose_hash`,
`revision` (the exact source commit), `version` (the image release label),
and `runtime_version` (the independently pinned value compiled into the binary).
Populate `before` from the last successful release receipt, not an unverified
container. Populate `target` from the reviewed, locally staged image and the
approved Compose model. Before approving the target, compare the old and new
effective Compose models privately and require an image-only delta. Keep the
exact binary digest, matching source archive digest/URL, source commit and
rollback image receipt together. Never copy their values from a release name,
an unrelated candidate's build recipe, or a green CI check. Do not publish the
private plan. Container labels may use a longer release name than the version
reported by the binary; the check deliberately treats them as separate facts.

- `skip_unchanged`: the matching image, binary, Compose hash and health are
  already verified. Do not rebuild, back up again or restart for this release.
- `ready_for_review`: the approved baseline still matches and the reviewed
  target is available by immutable ID. Carry the same staged image into the
  existing locked, one-service image-only deployment procedure below. Re-run
  the preflight immediately before the switch and again afterward; the latter
  must return `skip_unchanged`. This is not an instruction to deploy on its own.
- `blocked`: stop on missing/stale evidence, moved mounts, version or identity
  drift. Do not update the plan to make unknown production state pass.

This check intentionally does not read environment values, test sign-in, call a
model or certify readiness for a new business policy.

### Use the existing Compose entry for an image-only release

On the approved Linux gateway host, from the existing Compose project directory
and private operator environment, retain the active absolute `COMPOSE_FILE`
chain and its env-file/Workspace AI overlay. For an artifact admitted for this
release, stage one digest-addressable local image; never rebuild it on the gateway.
Use the exact reviewed local repository digest (`name@sha256:...`), not a mutable
tag or a source archive. Old tag-only or binary-only releases need a reviewed,
digest-addressable staged artifact and exact live manifest first; do not apply
the historical pkce.8→pkce.9 maintenance script to a newer release.

Prepare a regular private image overlay at a stable absolute path with exactly
this shape (quoted digest, LF and final newline):

```yaml
services:
  newapi:
    image: "registry.example.invalid/newapi@sha256:<64 lowercase hex>"
```

```sh
sh /path/to/reviewed/deploy/compose-new-api.sh release-image /private/plan.json \
  --image-override /private/reviewed-image.yaml --image-ref "$APPROVED_IMAGE_DIGEST"
```

The command defaults to checks only. `ready_image_only` means the current and
target service hashes match, the locally staged digest maps to the exact
reviewed native image, and the resolved Compose model differs only in
`services.newapi.image`. The model is kept in process memory only; results never
print it or credentials. Run under the existing exclusive deployment window
with a reviewed recovery point and consistent SQLite backup, then add
`--apply` to explicitly activate. It takes an additional local release lock,
rechecks the live preimage, calls only `up -d --no-deps --no-build --pull never
newapi`, and returns success only after rechecking the running candidate.
`skip_unchanged` does not call Compose up, rebuild, or restart. For a successful
release keep the reviewed image overlay in the active operator Compose chain
and receipt; do not delete the file or revert to the abbreviated reference
configuration. A blocked or uncertain result after the switch requires review
under the same lock; no automatic rollback or database restore is attempted.

## Upgrade and rollback

1. Release source and reviewed patch from Git. Check source and patch hashes;
   run focused tests. Build off-server or on the data disk. The existing binary
   artifact can be installed through `Dockerfile.runtime` only after verifying
   its release checksum; never copy an unknown binary over a mutable image tag.
2. Back up the target SQLite database consistently and preserve the matching
   image digest, service definition and source release. Keep backups private.
3. Recreate only this service, retaining existing data and secret mounts. Check
   startup, `/api/status`, enabled login provider, and ordinary/admin permission
   boundaries. This does not require a model completion request.
4. Preserve the applicable license text and original notices. For the current
   multilingual rollout, deliver the newly built binary, its exact Git revision,
   and complete corresponding source produced by the versioned
   `package-source.py`; make that archive's exact URL available to service users
   as required by `NOTICE.md`. Earlier binary-only delivery records remain
   historical. This records technical source correspondence, not a determination
   that publication fulfills every license obligation.

After any internal Chat credential is issued, stock v0.13.2 and pkce.1 are unsafe
rollback targets: they lack the internal-key visibility and direct-use guards.
Keep pkce.2 and disable `CHAT_OAUTH_RELAY_ENABLED`, or roll forward. For a proposed
old-binary rollback, first stop/drain issuance and run
`python3 scripts/guard-legacy-rollback.py /data/new-api.db` against the actual DB;
any non-NULL internal-purpose row (even disabled/soft-deleted) blocks rollback.
This read-only guard never deletes credentials or restores data. Never blindly
restore a pre-upgrade database because post-backup writes would be lost. Preserve
root recovery and all volumes; do not prune images or affect other services.

After activating pkce.3, the provided billing release helper stays on pkce.3
even on activation failure. It retains the policy flag and may disable the Chat
relay, but never restores pkce.2 or an old database automatically. Existing
internal credentials and any newer ledger writes must remain protected.

## Nginx

`deploy/nginx-api.conf` is an additive vhost, not a replacement for the main
configuration. Ensure its certificate exists, attach Nginx to the specified edge
network without losing its other networks/gateway, and make the upstream alias
resolve correctly. Validate `nginx -t`, reload safely, and verify existing hosts
as well as the API host. Preserve inode when changing a single-file bind mount.
Verify certificate-renewal reload hooks separately; a renewal timer alone is not
evidence that Nginx has loaded renewed certificates.
