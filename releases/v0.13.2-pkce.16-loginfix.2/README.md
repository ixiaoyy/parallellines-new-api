# v0.13.2-pkce.16-loginfix.2

Backend-only Tavern reply compatibility hotfix based on v0.13.2-pkce.16-loginfix.1. The gateway now accepts an array of text-only message content parts and returns a single text string to the bot. The model, service tier, tools and finish reason checks remain strict. Token validation, reservation, settlement, refund, and event idempotency are unchanged. Errors identify the failed validation branch without logging content. No environment variables or schema change.

Prepare the verified loginfix.1 source and its exact built frontend using the previous release recipe and inventory. Apply tavern-text-parts.patch to the expanded tree. Before building, verify that the only changes relative to the previous built source manifest are the two controller files in the patch. Do not reuse the pre-build frontend from the carrier archive.

Run with Go 1.26.1:

    go test -mod=readonly ./controller -run "^TestTavernFlux(NativeSettlementBeforeReply|ReplyTextNormalization)$" -count=1
    CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -mod=readonly -buildvcs=false -ldflags "-s -w -X github.com/QuantumNous/new-api/common.Version=v0.13.2-pkce.16-loginfix.2" -o new-api-linux-amd64 .

Verify the new binary carries the same loginfix.1 frontend manifest. Deploy as a new image, retain loginfix.1 for rollback, and include the new image version in the existing account projection dispatcher allowlist before switching. No paid model call is required for regression validation.
