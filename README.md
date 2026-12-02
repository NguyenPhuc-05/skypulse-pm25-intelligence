# SkyPulse — Realtime PM2.5 Forecast Platform

SkyPulse dự báo PM2.5 trước một giờ cho 12 trạm Bắc Kinh. Kiến trúc tách dịch vụ dùng Model API để dựng đặc trưng, nạp artifact và dự báo. Dashboard FastAPI tiếp nhận quan trắc, lưu PostgreSQL và phục vụ giao diện với JWT `aud=project-three-api`.

`DA3-0 → Dashboard backend và giao diện → Model API`. Dashboard lưu quan trắc và kết quả vào PostgreSQL.

| Thành phần | Địa chỉ |
| --- | --- |
| Dashboard hiện tại | [SkyPulse](https://skypulse-api-5irf.onrender.com/) |
| Model API | Lấy URL thật trên Render sau khi tạo dịch vụ |
| PostgreSQL | [Trang quản trị Render](https://dashboard.render.com/d/dpg-dc7tto7lk1mc73frube0-a), chuỗi kết nối chỉ dùng nội bộ |
| Nguồn production | [DA3-0 dùng chung](https://beijing-observation-simulator.onrender.com) |

### Chuyển đổi Render thủ công

1. Tắt Auto-Sync của Blueprint đang dùng và tạm tắt Auto-Deploy của dashboard trước khi đẩy nhánh `phuc`. Bản dashboard mới yêu cầu URL Model API khi khởi động.
2. Khi CI xanh, xem diff Blueprint. Tạo Model API và nhóm biến `skypulse-internal` theo cấu hình. Nếu đồng bộ sẽ triển khai đồng thời dashboard, tạo Model API trước bằng tay rồi đồng bộ Blueprint sau khi dashboard đã có URL. Hai dịch vụ phải nhận cùng một khóa từ nhóm biến. Kiểm tra `/health` và `/docs` ở URL Model API thật.
3. Đặt `MODEL_API_URL` bằng origin HTTPS của Model API trong **Environment** của dashboard. Render bỏ qua trường `sync: false` khi cập nhật Blueprint hiện có, nên cần điền thủ công. Giữ khóa trong nhóm biến Render, không sao chép vào mã nguồn.
4. Triển khai dashboard tại URL cũ. Xác nhận `/health` báo Model API `up`, PostgreSQL kết nối, nguồn DA3-0 trùng phiên và có 12 trạm sẵn sàng. Bật lại tự động triển khai sau khi xác minh.

| Model API | Truy cập |
| --- | --- |
| `GET /health`, `GET /docs` | Công khai |
| `GET /api/v1/model`, `GET /api/v1/features/schema` | Công khai |
| `POST /api/v1/forecast` | Chỉ backend gửi `X-API-Key` |

## Điểm khác biệt

- Cùng một feature contract cho training và realtime, có test parity.
- Split theo thời gian, baseline bắt buộc và metrics theo từng trạm.
- Time-aware stacking tự xây thay vì truyền `TimeSeriesSplit` sai cách cho `StackingRegressor`.
- PostgreSQL phục hồi buffer sau cold start, không phải chờ lại 24 giờ mô phỏng.
- Ghi observation/forecast idempotent bằng `ON CONFLICT DO NOTHING`, an toàn khi Render rolling deploy chạy chồng hai instance.
- Build filter tách API và simulator; thay đổi tài liệu không gây redeploy, thay đổi API không ngắt nguồn WebSocket.
- Dự báo có dải tham chiếu ± RMSE trên test set, đối chiếu actual và theo dõi sai số gần nhất.
- Dashboard Sky–Emerald Aurora, responsive và có Identity SSO.

## Cấu trúc

```text
forecast_app/       FastAPI, consumer, client HTTP, DB, SSO, UI
model_service/      Model API, feature builder và nạp artifact
training/           download, chuẩn bị dữ liệu, train và evaluate
scripts/            simulator local và dữ liệu tổng hợp
tests/              leakage, feature parity, auth, state và API
docs/               kiến trúc và checklist nghiệm thu
artifacts/          model + feature schema + metrics (sinh khi train)
data/               dữ liệu raw/processed (không commit)
render.yaml         Blueprint production cho API, simulator và PostgreSQL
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

Để chạy đúng kiến trúc tách dịch vụ, đặt `MODEL_API_URL=http://127.0.0.1:8200` và tự chọn một khóa thử trong trường `MODEL_API_KEY` của file `.env` local. Chạy Model API trong một terminal riêng:

```powershell
.\.venv\Scripts\python.exe -m uvicorn model_service.main:app --port 8200
```

Mở thêm một terminal để chạy dashboard:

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

## So sánh các mô hình gốc trên tập test

Mô hình gốc được chọn theo validation. Bảng test chỉ dùng để báo cáo và không đổi quyết định đó.

| Mô hình | MAE | RMSE | R² |
| --- | ---: | ---: | ---: |
| Persistence | 18.9596 | 36.3741 | 0.8651 |
| Random Forest | 10.6859 | 21.0908 | 0.9546 |
| Extra Trees | 10.7643 | 21.2213 | 0.9541 |
| HistGradientBoosting | 10.9244 | 21.5528 | 0.9526 |
| Voting | 10.5764 | 20.9136 | 0.9554 |
| Stacking theo thời gian | 10.7886 | 21.4089 | 0.9533 |

## Đặc trưng gió và không gian

Cùng split theo thời gian, cùng cấu hình Random Forest. Mô hình kết hợp thắng theo RMSE validation. MAE và RMSE có đơn vị µg/m³.

| Cấu hình | MAE val | RMSE val | R² val | MAE test | RMSE test | R² test |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Persistence | 14.1110 | 27.6658 | 0.8159 | 18.9596 | 36.3741 | 0.8651 |
| Random Forest gốc | 8.5730 | 17.0846 | 0.9298 | 10.6859 | 21.0908 | 0.9546 |
| Thêm gió | 8.5204 | 16.9288 | 0.9311 | 10.6283 | 21.0052 | 0.9550 |
| Thêm không gian | 8.2282 | 16.2733 | 0.9363 | 10.2791 | 20.1352 | 0.9587 |
| Gió và không gian | 8.1938 | 16.1767 | 0.9371 | 10.2307 | 20.1015 | 0.9588 |

RMSE validation giảm từ 17,08 xuống 16,18 µg/m³. Báo cáo từng trạm nằm trong `artifacts/metrics.json`. Tọa độ lấy từ [bảng 1 của nghiên cứu dữ liệu Bắc Kinh](https://www.mdpi.com/2071-1050/14/9/5104).

## Khoảng dự báo

Calibration dùng residual trên phần cuối validation. Model được fit trên train, và khoảng được đo trên tập test riêng. Nhóm ít mẫu dùng ngưỡng của trạm hoặc toàn mạng. Các số dưới đây là đo thực nghiệm trên tập test, không phải cam kết độ phủ cho từng giờ.

| Khoảng | Độ phủ test | Độ rộng trung bình | RMSE test |
| --- | ---: | ---: | ---: |
| Dải ± RMSE của bản gió và không gian | 87,45% | 37,77 µg/m³ | 20,10 µg/m³ |
| Split conformal (mục tiêu 80%) | 79,71% | 27,94 µg/m³ | 20,12 µg/m³ |

## Phân tích lỗi

Ở 11.089 mẫu test có PM2.5 thực tế từ 150 µg/m³, MAE của mô hình là 19,17 µg/m³ so với 34,91 của persistence. Bias là −6,31 µg/m³, cho thấy mô hình vẫn có xu hướng dự báo thấp ở các đợt ô nhiễm cao. Tab Mô hình xem được phân nhóm theo mức ô nhiễm, giờ mô phỏng và hướng gió. Báo cáo đầy đủ nằm trong `artifacts/error_analysis.json`.

## Kiểm thử

```powershell
.\.venv\Scripts\python.exe -m compileall -q forecast_app model_service training scripts tests
.\.venv\Scripts\python.exe -m ruff check forecast_app model_service training scripts tests
.\.venv\Scripts\python.exe -m pytest -q
```

## API

- Public: `/`, `/health`, `/api/v1/config`, `/docs`
- JWT: `/api/v1/model`, `/api/v1/status`, `/api/v1/observations/latest`, `/api/v1/forecasts/latest`, `/api/v1/forecasts/{station}`, `/api/v1/history`, `/api/v1/accuracy`, `/api/v1/pca`
- JWT: `/api/v1/stations` trả tọa độ và `/api/v1/replay?hours=24` trả chuỗi của phiên đang phát.

Bản đồ có lớp nội suy PM2.5, mũi tên gió và phát lại 1×, 2×, 4×. Ma trận giữ số đo trên từng ô để đọc được khi không phân biệt màu. Khi khởi động, giao diện hiển thị số giờ đã tích lũy. Tổng quan có hai kim cho quan trắc và dự báo, kèm hiệu ứng tắt theo cài đặt giảm chuyển động của trình duyệt.

Để chạy smoke trình duyệt với dữ liệu giả lập, cài Playwright cho môi trường kiểm thử rồi chạy `node scripts/smoke_dashboard.cjs`. Có thể đặt `SKYPULSE_BROWSER_CHANNEL=msedge` để dùng Edge đã có trên Windows.

## Triển khai

`render.yaml` chuẩn bị thêm Model API độc lập vào hệ thống Free tại Singapore. Bản production hiện tại vẫn dùng cấu hình cũ đến khi hoàn thành chuyển đổi thủ công:

- Dashboard/API: <https://skypulse-api-5irf.onrender.com>
- Nguồn production: [DA3-0 dùng chung](https://beijing-observation-simulator.onrender.com).
- Production dùng nguồn quan trắc chung của giảng viên. Simulator trong repo dành cho local và kiểm thử; dịch vụ Render dự phòng được giữ lại.
- PostgreSQL: kết nối riêng qua internal URL; không mở truy cập ngoài.

Identity Service dùng chung đã cho phép `project-three-api` và origin của SkyPulse. Production bật `VERIFY_TOKENS_WITH_IDENTITY=true`: backend tự kiểm tra `aud=project-three-api`, sau đó xác minh chữ ký, hạn token và người dùng qua `/me`. Khóa ký vẫn chỉ nằm trong Identity Service, không được sao chép sang project này.

Smoke test production ngày 2026-12-02 xác nhận model artifact được nạp, PostgreSQL kết nối, consumer streaming đủ 12 trạm và SSO/CORS hoạt động. Xem chi tiết trong [báo cáo validation](docs/LOCAL_VALIDATION.md).

Xem [kiến trúc](docs/ARCHITECTURE.md) và [checklist nghiệm thu](docs/ACCEPTANCE.md).
