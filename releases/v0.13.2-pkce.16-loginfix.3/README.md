# v0.13.2-pkce.16-loginfix.3

Backend-only Tavern diagnostics based on loginfix.2. Splits the ambiguous reply-text error into empty and oversized results. For these two cases only the gateway logs the validated finish reason, UTF-8 byte count and bounded provider-reported token counts when present. Private reasoning, provider response bodies and user text are not logged. Charging, refunds, and outbound request limits are unchanged.

Apply tavern-reply-diagnostics.patch to loginfix.2 expanded source with the exact previous built frontend. Run NativeSettlementBeforeReply, ReplyTextNormalization and DiagnosticUsage in the controller package using Go 1.26.1. Build for linux/amd64 using CGO_ENABLED=0, buildvcs=false and the common.Version ldflag v0.13.2-pkce.16-loginfix.3 as in the previous release. Add the exact version to the shared-account projection allowlist before switching. The previous active image is the rollback target.
