# New API v0.13.2-pkce.16-loginfix.6

Renewal-only delta from production loginfix.4 (`f163ca394a5e2d311dd0a330c4496783acfb4bfd`). Apply this patch after the verified loginfix.4 output-limit source. Preserve its matching prebuilt frontend and Go 1.26.1 compilation inputs.

Both the existing output-limit API and the new role-renewal API remain registered. The renew action only extends the original expired grant for 24 hours after explicit consent; it does not change the model, payer, limit, usage, or output-limit setting. This release adds no database migration to loginfix.4. Keep loginfix.4 as the rollback image; do not roll back to loginfix.3 because loginfix.4 installed a new column.
