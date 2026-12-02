# SkyPulse — Realtime PM2.5 Forecast Platform

SkyPulse dự báo PM2.5 trước một giờ cho 12 trạm Beijing bằng Random Forest và ensemble learning. Một FastAPI Web Service phục vụ API, consumer realtime và dashboard; PostgreSQL lưu observation, forecast, checkpoint và metadata model. Identity Service dùng chung với DA1/DA2 cấp JWT riêng cho `aud=project-three-api`.

## Điểm khác biệt

- Cùng một feature contract cho training và realtime, có test parity.
- Split theo thời gian, baseline bắt buộc và metrics theo từng trạm.
- Time-aware stacking tự xây thay vì truyền `TimeSeriesSplit` sai cách cho `StackingRegressor`.
- PostgreSQL phục hồi buffer sau cold start, không phải chờ lại 24 giờ mô phỏng.
- Dự báo có dải tham chiếu ± RMSE trên test set, đối chiếu actual và theo dõi sai số gần nhất.
- Dashboard Sky–Emerald Aurora, responsive và có Identity SSO.

## Cấu trúc

```text
forecast_app/       FastAPI, consumer, feature builder, DB, SSO, UI
training/           download, chuẩn bị dữ liệu, train và evaluate
scripts/            simulator local và dữ liệu tổng hợp
tests/              leakage, feature parity, auth, state và API
docs/               kiến trúc và checklist nghiệm thu
artifacts/          model + feature schema + metrics (sinh khi train)
data/               dữ liệu raw/processed (không commit)
render.yaml         Blueprint nháp; chưa được apply khi chưa duyệt
```

## Chạy local

Yêu cầu Python 3.12 và Docker Desktop nếu dùng PostgreSQL local.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
Copy-Item .env.example .env
docker compose up -d postgres
```

Tạo `JWT_SECRET` tối thiểu 32 ký tự và dùng cùng giá trị với Identity Service local. Thêm `project-three-api` vào `CLIENT_IDS` của Identity Service.

Chạy nguồn quan trắc local để demo nhanh:

```powershell
.\.venv\Scripts\python.exe -m uvicorn scripts.local_observation_simulator:app --port 8000
```

Trong `.env`, đổi URL nguồn sang `http://127.0.0.1:8000` và `ws://127.0.0.1:8000/ws/v1/live`, sau đó chạy:

```powershell
.\.venv\Scripts\python.exe -m uvicorn forecast_app.main:app --reload --port 8100
```

Mở `http://127.0.0.1:8100`.

## Huấn luyện

```powershell
.\.venv\Scripts\python.exe -m training.download_data
.\.venv\Scripts\python.exe -m training.prepare_training_data
.\.venv\Scripts\python.exe -m training.train_models
.\.venv\Scripts\python.exe -m training.evaluate
.\.venv\Scripts\python.exe -m scripts.benchmark_model
```

`--fast` dùng để smoke test. `--include-stacking` bật rolling-origin stacking và sẽ tốn nhiều RAM/thời gian hơn.

## Kiểm thử

```powershell
.\.venv\Scripts\python.exe -m compileall -q forecast_app training scripts tests
.\.venv\Scripts\python.exe -m ruff check forecast_app training scripts tests
.\.venv\Scripts\python.exe -m pytest -q
```

## API

- Public: `/`, `/health`, `/api/v1/config`, `/docs`
- JWT: `/api/v1/model`, `/api/v1/status`, `/api/v1/observations/latest`, `/api/v1/forecasts/latest`, `/api/v1/forecasts/{station}`, `/api/v1/history`

## Triển khai

`render.yaml` khai báo hai Web Service và một PostgreSQL trên gói Free tại Singapore. Blueprint đã được Render lập kế hoạch nhưng chưa apply; benchmark artifact/RAM đã được lưu tại `artifacts/benchmark.json`. Khi triển khai, cập nhật Identity Service:

1. Thêm `project-three-api` vào `CLIENT_IDS`.
2. Thêm origin dashboard mới vào `FRONTEND_ORIGINS`.
3. Bật `VERIFY_TOKENS_WITH_IDENTITY=true` để backend xác minh token qua `/me` của Identity Service; SkyPulse vẫn tự kiểm tra `aud=project-three-api` và không sao chép khóa ký sang project khác.

Xem [kiến trúc](docs/ARCHITECTURE.md) và [checklist nghiệm thu](docs/ACCEPTANCE.md).
