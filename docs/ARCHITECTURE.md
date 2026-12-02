# SkyPulse architecture

## Runtime flow

1. `consumer.py` backfills recent events over HTTP and then subscribes to the shared WebSocket.
2. `RealtimeState` rejects duplicate sequence numbers and resets the in-memory segment on a new source session.
3. Every observation is persisted with the unique key `(session, sequence, station)`.
4. The last 72 hours per station are kept in memory and can be reconstructed from PostgreSQL after restart.
5. `features.py` produces the same ordered feature contract for offline training and realtime inference.
6. `ModelService` loads only the locally controlled joblib artifact and emits a transparent reference band of ± test RMSE. This band is not presented as a calibrated confidence interval.
7. Forecasts are persisted and later joined with their actual observation to calculate absolute error.
8. The authenticated dashboard polls the same-origin API. Only Identity login/register cross origins.

## Trust boundaries

- The browser stores the JWT in `sessionStorage`, never in a cookie or local storage.
- In local mode, the FastAPI backend verifies HS256 signature, expiry and `aud=project-three-api` with the shared secret.
- On Render, SkyPulse checks `aud=project-three-api` and delegates signature, expiry and user validation to the Identity Service `/me` endpoint. A short-lived token-hash cache limits cross-region requests without storing the raw token.
- The signing secret remains only in Identity Service and is never copied into this project or committed.
- Render connects to PostgreSQL through its internal URL in the same workspace and region.
- Joblib artifacts are loaded only from the repository's controlled training pipeline.

## Database ownership

SkyPulse owns observation, forecast, checkpoint and model-run tables. Identity remains the source of truth for accounts and does not share its database with this project.

## Scaling constraint

The initial deployment intentionally runs one web instance and one Uvicorn worker. If horizontal scaling is introduced, acquire a PostgreSQL advisory lock before starting the consumer so only one instance ingests the shared stream.
