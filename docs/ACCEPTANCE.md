# Acceptance checklist

## Machine learning

- [x] Dataset checksum and training range are recorded in `artifacts/metrics.json`.
- [x] Train, validation and test are split only by time.
- [x] Persistence baseline, Random Forest, Extra Trees, HGB and Voting are reported.
- [x] Optional stacking uses rolling-origin out-of-fold predictions grouped by timestamp.
- [x] MAE, RMSE and R² are reported globally and per station.
- [x] Feature parity and leakage tests pass.
- [x] Final test set is evaluated only after model selection.
- [x] Artifact size and runtime memory are measured in `artifacts/benchmark.json`.

## Platform

- [x] Local split-service forecast parity and outage recovery.
- [x] Rolling MAE reads reconciled forecasts for the active session.
- [x] History and reconciliation do not mix replay sessions.
- [ ] Model API deployed independently, shared key and dashboard URL configured on Render.
- [ ] Split deployment verified against the shared DA3-0 production session.

- [x] SSO contract accepts `project-three-api` and rejects a wrong audience.
- [x] Observation backfill, duplicate and session-switch flows are covered locally.
- [x] Rolling-deploy duplicate writes are idempotent across stale service instances.
- [x] Persistence restore recovers at least 24 hours of buffer after restart.
- [x] Health distinguishes model, database, source and warm-up states.
- [x] Dashboard was visually checked at mobile and desktop widths.
- [x] No secrets or raw data are configured for commit.
- [x] Local test suite passes from the final handoff directory.
- [x] GitHub Actions passes on the new repository.
- [x] Deployed Render smoke tests pass (API, model, PostgreSQL, realtime consumer, simulator and Identity SSO/CORS).
