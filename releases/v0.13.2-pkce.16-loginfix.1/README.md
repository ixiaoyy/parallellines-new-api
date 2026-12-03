# v0.13.2-pkce.16-loginfix.1: stable console session refresh

This candidate changes only the New API console's React login boundary. The
already verified subject and authentication epoch are rechecked in the
background without removing the mounted console. Account switches, logout,
revocation and unavailable proof still fail closed. No account provisioning,
vision feature, billing, credential, data migration, or route changes are part
of this candidate.

The immutable pkce.17 corresponding-source download is a **carrier only**.
The recipe checks its published SHA-256, reverses the entire vision patch,
verifies the reconstructed full tree against the independent pkce.16 source and
asset manifests, then checks that only the login component changes before
rebuilding the frontend. All Go inputs are byte-identical to the live .16
release. Keep the historical release files unchanged.

Use the existing Node executable, Bun 1.4.4 and Go 1.26.1 (with required public
Go modules already in the Go cache):

~~~sh
gh release download v0.13.2-pkce.17 -R ixiaoyy/parallellines-new-api \
  -p new-api-v0.13.2-pkce.17-candidate-corresponding-source.tar.gz
python -B releases/v0.13.2-pkce.16-loginfix.1/release.py prepare \
  --carrier-archive new-api-v0.13.2-pkce.17-candidate-corresponding-source.tar.gz \
  --destination /path/to/new/verified
LOGIN_BOUNDARY_SOURCE=/path/to/new/verified/source/web/src/components/auth/MainUnifiedBoundary.jsx \
  node --test scripts/test-console-session-refresh.mjs
python -B releases/v0.13.2-pkce.16-loginfix.1/release.py build \
  --source /path/to/new/verified/source --output /path/to/new/output
~~~

The build uses the frozen Bun lock and a clean tracked checkout, inspects
frontend references, and verifies each actual embedded file in the Linux
amd64 binary. The receipt binds the binary, frontend and source manifests to
that checkout. Use the matching source revision as SOURCE_REVISION when
building the separate runtime image with this directory's Dockerfile.runtime
and the verified output as its build context. Building does not publish or
deploy. Keep the UI and Go image changes together; do not copy or hot-edit
bundles into a running production container.
