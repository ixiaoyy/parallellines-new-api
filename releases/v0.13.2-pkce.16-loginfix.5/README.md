# v0.13.2-pkce.16-loginfix.5

Backend-only follow-up to loginfix.3. The loginfix.4 tag is reserved for the separate role output-limit candidate and is not part of this build. Apply `tavern-role-renewal.patch` to its expanded source, keep its exact built frontend, and build with Go 1.26.1 and the matching `common.Version` as before.

Only the original Matrix inviter, currently joined along with the role, can explicitly renew an expired authorization backed by the same native invite and current linked New API wallet. Explicitly revoked grants are not renewable. Renewal preserves payer, role, model, spending limit, reserved and spent quota, and event deduplication. It extends only the same grant deadline, for 24 hours from confirmation. No balance is touched by renewal.

Deploy New API first; the unchanged Synapse payload is accepted and produces the unchanged response. Add this exact build to the shared-account projection allowlist before switching. Then deploy the paired Synapse module and finally Element. Roll back in reverse order: the new Synapse sends an additional invitation proof for joined roles, which older New API builds do not accept. Verify owner vs other member, expired vs revoked, and unchanged wallet/quota using isolated test data; no paid model call is required.
