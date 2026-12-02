# Validation report

Validated on 2026-12-02 during the local and GitHub CI review.

## Data and model

- Official UCI Beijing Multi-Site Air-Quality dataset: 420,768 observations, 12 stations.
- Training feature frame: 397,451 rows, 32 input features.
- Temporal split: 278,497 train / 68,536 validation / 50,418 final test rows.
- Candidates: persistence baseline, Random Forest, Extra Trees, HistGradientBoosting and weighted Voting.
- Selected model: Random Forest by validation RMSE (17.0846 µg/m³).
- Final test: MAE 10.6859, RMSE 21.0908, R² 0.9546.
- Artifact: 12.91 MB; SHA-256 `53C9FF7A61439469428F619BE825169A4A6F65F7DDC10FBB486906D62DF0CA26`.

## Stacking validation

Stacking combined Random Forest, Extra Trees and HistGradientBoosting using Ridge and five rolling-origin folds grouped by timestamp. Each fold leaves a one-step gap for the one-hour forecast target. The run used the complete training and validation partitions (278,497 and 68,536 rows).

| Model | Validation MAE | Validation RMSE | Validation R² |
| --- | ---: | ---: | ---: |
| Persistence | 14.1110 | 27.6658 | 0.8159 |
| Random Forest | 8.5730 | 17.0846 | 0.9298 |
| Weighted Voting | 8.5070 | 17.1966 | 0.9289 |
| Time-aware Stacking | 8.5303 | 17.3478 | 0.9276 |

Random Forest remains the production model because it had the lowest validation RMSE. The held-out test results above are for Random Forest.

## Runtime budget

- Split-service local smoke test: Dashboard HTTP mode used 136.24 MiB RSS and loaded neither scikit-learn nor joblib.
- Model benchmark: 203.13 MiB after loading the artifact and 55.52 ms for a 12-station batch. These are local measurements, not Render instance metrics.

- Process RSS after model load: 202.40 MB.
- Model load delta: 119.61 MB.
- Twelve-station batch latency: 53.16 ms on the local test host.
- Result: fits the proposed 512 MB Render Free web-service budget in the local benchmark.

## Platform checks

- The final local suite passed 26 tests, Ruff and compile checks.
- Edge headless passed the same-origin fixture smoke at 390 and 1440 px, including warm-up, gauge, map, replay, station navigation, rolling MAE and horizontal overflow.
- Final conformal artifact: 12.99 MiB, 281.34 MiB RSS after load in the benchmark process, 143.25 ms for a batch of 12. Resource values vary with host load and should be confirmed on Render.
- Ruff and Python bytecode compilation passed.
- Realtime local simulator streamed 12 stations; health reached `status=ok`, `consumer_status=streaming`, and 12 ready buffers.
- Protected forecast API returned 12 forecasts from the trained artifact.
- Desktop and mobile dashboard layouts were visually checked; no horizontal overflow was measured at the mobile breakpoint.
- Identity contract matches DA1/DA2: `/register`, `/login`, `/me`, HS256 and audience `project-three-api`. Local verification supports a shared secret; Render verification keeps the signing key inside Identity Service.

## Production deployment

- Docker was not available on the current PATH, so PostgreSQL persistence is implemented and covered through the same SQLAlchemy repository path, but a live local PostgreSQL container has not yet been exercised.
- Git repository `NguyenPhuc-05/skypulse-pm25-intelligence` was created and the `phuc` branch was pushed.
- The production smoke checks below refer to the existing deployment, before the split-service cutover.
- Render Blueprint is in sync with two Free web services and one Free PostgreSQL database in Singapore.
- API health reported `status=ok`, `model_loaded=true`, `fallback_active=false`, `database_connected=true`, `consumer_status=streaming` and 12 ready station buffers.
- Simulator health reported `status=ok`, one active session and 12 stations.
- Identity Service was updated by merging `project-three-api` and the SkyPulse origin into the existing allowlists; all unrelated variables and secrets were preserved.
- A production login-contract check from the SkyPulse origin reached Identity and returned the expected invalid-credentials response for a synthetic account. This confirms the client ID and CORS path without creating a user or using real credentials.
- Initial Identity, SkyPulse API and simulator smoke checks had no error-level Render logs. Active DA1/DA2 API services remained unsuspended and had no error-level logs.
- A rolling-deploy duplicate race found during the final documentation deploy was removed with atomic conflict-safe inserts for observations and forecasts. The regression test simulates a stale second instance and verifies exactly one row per unique event/model key.
- Expected WebSocket disconnects are logged as retry warnings rather than application errors. Blueprint build filters keep API-only and documentation changes from restarting the observation simulator.
- PostgreSQL remains private-only. The current Render Free database is scheduled to expire on 2027-01-01 unless upgraded or migrated.
