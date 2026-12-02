# Local validation report

Validated on 2026-12-02 during the local and GitHub CI review.

## Data and model

- Official UCI Beijing Multi-Site Air-Quality dataset: 420,768 observations, 12 stations.
- Training feature frame: 397,451 rows, 32 input features.
- Temporal split: 278,497 train / 68,536 validation / 50,418 final test rows.
- Candidates: persistence baseline, Random Forest, Extra Trees, HistGradientBoosting and weighted Voting.
- Selected model: Random Forest by validation RMSE (17.0846 µg/m³).
- Final test: MAE 10.6859, RMSE 21.0908, R² 0.9546.
- Artifact: 12.91 MB; SHA-256 `53C9FF7A61439469428F619BE825169A4A6F65F7DDC10FBB486906D62DF0CA26`.

## Runtime budget

- Process RSS after model load: 202.40 MB.
- Model load delta: 119.61 MB.
- Twelve-station batch latency: 53.16 ms on the local test host.
- Result: fits the proposed 512 MB Render Free web-service budget in the local benchmark.

## Platform checks

- 16/16 automated tests passed from `D:\\Du_an_3_Hmnc`.
- Ruff and Python bytecode compilation passed.
- Realtime local simulator streamed 12 stations; health reached `status=ok`, `consumer_status=streaming`, and 12 ready buffers.
- Protected forecast API returned 12 forecasts from the trained artifact.
- Desktop and mobile dashboard layouts were visually checked; no horizontal overflow was measured at the mobile breakpoint.
- Identity contract matches DA1/DA2: `/register`, `/login`, `/me`, HS256 and audience `project-three-api`. Local verification supports a shared secret; Render verification keeps the signing key inside Identity Service.

## Remaining approval gates

- Docker was not available on the current PATH, so PostgreSQL persistence is implemented and covered through the same SQLAlchemy repository path, but a live local PostgreSQL container has not yet been exercised.
- Git repository `NguyenPhuc-05/skypulse-pm25-intelligence` was created and the `phuc` branch was pushed.
- Render accepted the Blueprint plan for two Free web services and one Free PostgreSQL database in Singapore. The plan has not been applied yet.
- No Render service, database, paid plan, or Identity configuration has been created or modified at this gate.
- GitHub Actions passed on commit `39e2298`.
- Next gate: explicitly approve the reviewed Render Blueprint plan, then run production smoke tests.
