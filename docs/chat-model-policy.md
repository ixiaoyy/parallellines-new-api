# Chat paid model policy

New API owns the platform models allowed through its Chat OAuth relay. Chat owns
the display, ordering and access controls for that connection. The catalog does
not describe BYOK connectors, the separate free connector, per-user channel
eligibility, or live route health.

For a paired release, use the **prepared corresponding source of the exact
gateway build being rolled out**, after verifying its release receipt. Do not
use a generic checkout, a historical candidate, or the Workspace AI default.

    python scripts/export-chat-model-policy.py --source-dir VERIFIED_GATEWAY_SOURCE --chat-default APPROVED_CHAT_DEFAULT

New API release operators explicitly select the Chat default from that build's
paid OAuth allowlist. The exporter reads the allowlist from
`model/oauth_relay.go` and prints one JSON object. Pass it unchanged as
`gatewayPolicy` to Chat's full model-access configuration helper, using the
trusted release handoff. The object has no credentials, balance or user data.
Regenerate it for every change to the paid allowlist or the approved Chat
default; never hand-edit it. The exporter does not verify deployment or route
availability. Malformed policy and defaults outside the list stop before any
Chat configuration write. Chat's connection-only recovery remains independent.
