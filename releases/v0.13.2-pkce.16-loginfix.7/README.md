# New API v0.13.2-pkce.16-loginfix.7 — Tavern permanent grants

Build from the verified loginfix.4 corresponding source, apply loginfix.6's documented renewal patch, then the verified phone profile patch at 448d2a3, followed by the two patches in this directory. Rebuild the web frontend from its pinned lock and embed it with Go 1.26.1 (linux/amd64). Never substitute the older loginfix.6 binary for the phone-auth production baseline.

Active and newly activated room grants no longer expire automatically. Already expired grants are not silently reactivated. Only the original payer can explicitly renew an expired eligible invitation indefinitely. The authenticated renewal request must explicitly carry indefinite=true; existing clients that offer 24 hours fail safely. No reset of usage, limits, wallet, or model. No new column. The paired Element and Synapse release restores role output limits (x1=384, x5=1920, x20=7680).

Stage and verify the corresponding source, gateway image, Matrix module and Element asset cohort before activating. Do not enable a partial release, invoke paid models, or automatically revert to a previous image or index.
