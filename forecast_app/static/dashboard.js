const ui = (id) => document.getElementById(id);

const state = {
  config: null,
  token: sessionStorage.getItem('skypulse_token'),
  user: null,
  authMode: 'login',
  forecasts: [],
  observations: [],
  status: null,
  model: null,
  station: null,
  chart: null,
  timer: null,
  refreshing: false,
  boardPaused: false,
  boardValues: new Map(),
};

document.addEventListener('DOMContentLoaded', bootstrap);

async function bootstrap() {
  bindEvents();
  try {
    state.config = await fetchJSON('/api/v1/config', false);
    await updatePublicHealth();
    if (state.token) {
      await loadProfile();
      await refreshAll();
      startPolling();
    } else {
      openAuth();
    }
  } catch (error) {
    toast(`Không thể khởi tạo: ${error.message}`);
  }
}

function bindEvents() {
  ui('profileButton').addEventListener('click', () => state.user ? location.assign('#profile') : openAuth());
  ui('logoutButton').addEventListener('click', logoutPrompt);
  ui('adminLink').addEventListener('click', loadAdmin);
  ui('adminRefresh').addEventListener('click', loadAdmin);
  window.addEventListener('hashchange', updateNavigation);
  ui('boardPause').addEventListener('click', () => {
    state.boardPaused = !state.boardPaused;
    ui('boardPause').setAttribute('aria-pressed', String(state.boardPaused));
    ui('boardPause').textContent = state.boardPaused ? 'Tiếp tục bảng' : 'Tạm dừng bảng';
    renderBoard();
  });
  ui('closeAuth').addEventListener('click', closeAuth);
  ui('authForm').addEventListener('submit', submitAuth);
  document.querySelectorAll('.auth-tabs button').forEach((button) => button.addEventListener('click', () => setAuthMode(button.dataset.mode)));
  ui('stationSelect').addEventListener('change', async (event) => {
    state.station = event.target.value;
    renderSelectedStation();
    await loadHistory();
  });
}

async function fetchJSON(url, authenticated = true, options = {}) {
  const headers = { 'Content-Type': 'application/json', ...(options.headers || {}) };
  if (authenticated && state.token) headers.Authorization = `Bearer ${state.token}`;
  const response = await fetch(url, { ...options, headers });
  let payload = {};
  try { payload = await response.json(); } catch { payload = {}; }
  if (response.status === 401 && authenticated) {
    clearSession();
    openAuth();
    throw new Error('Phiên đăng nhập đã hết hạn');
  }
  if (!response.ok) throw new Error(detailMessage(payload) || `HTTP ${response.status}`);
  return payload;
}

function detailMessage(payload) {
  if (typeof payload.detail === 'string') return payload.detail;
  if (Array.isArray(payload.detail)) return payload.detail.map((item) => item.msg).join(', ');
  return '';
}

async function submitAuth(event) {
  event.preventDefault();
  const email = ui('emailInput').value.trim();
  const password = ui('passwordInput').value;
  ui('authError').textContent = '';
  ui('submitAuth').disabled = true;
  ui('submitAuth').textContent = 'Đang xác thực…';
  try {
    const base = state.config.idp_api_url;
    if (state.authMode === 'register') {
      await fetchJSON(`${base}/register`, false, { method: 'POST', body: JSON.stringify({ email, password }) });
      toast('Đăng ký thành công. Đang đăng nhập…');
    }
    const payload = await fetchJSON(`${base}/login`, false, {
      method: 'POST',
      body: JSON.stringify({ email, password, client_id: state.config.client_id }),
    });
    state.token = payload.access_token;
    sessionStorage.setItem('skypulse_token', state.token);
    await loadProfile();
    closeAuth();
    await refreshAll();
    startPolling();
  } catch (error) {
    ui('authError').textContent = error.message;
  } finally {
    ui('submitAuth').disabled = false;
    ui('submitAuth').textContent = state.authMode === 'login' ? 'Tiếp tục với SkyPulse' : 'Tạo tài khoản SkyPulse';
  }
}

function setAuthMode(mode) {
  state.authMode = mode;
  document.querySelectorAll('.auth-tabs button').forEach((button) => button.classList.toggle('active', button.dataset.mode === mode));
  ui('authTitle').textContent = mode === 'login' ? 'Chào mừng trở lại' : 'Tạo tài khoản mới';
  ui('submitAuth').textContent = mode === 'login' ? 'Tiếp tục với SkyPulse' : 'Tạo tài khoản SkyPulse';
  ui('passwordInput').autocomplete = mode === 'login' ? 'current-password' : 'new-password';
  ui('authError').textContent = '';
}

function openAuth() { ui('authOverlay').classList.add('open'); }
function closeAuth() { ui('authOverlay').classList.remove('open'); }
async function loadProfile() {
  state.user = await fetchJSON('/api/v1/profile');
  ui('profileInitial').textContent = (state.user.email || '?')[0].toUpperCase();
  ui('profileEmail').textContent = state.user.email || '—';
  ui('profileId').textContent = state.user.id;
  ui('profileRole').textContent = state.user.is_owner ? 'Quản trị viên' : 'Người dùng';
  ui('profile').hidden = ui('profileLink').hidden = false;
  ui('admin').hidden = ui('adminLink').hidden = !state.user.is_owner;
  updateNavigation();
  if (location.hash === '#admin' && state.user.is_owner) await loadAdmin();
}

function updateNavigation() {
  document.querySelectorAll('.main-nav a').forEach((link) => {
    link.classList.toggle('active', link.hash === (location.hash || '#overview'));
  });
}

async function loadAdmin() {
  const token = state.token;
  try {
    const data = await fetchJSON('/api/v1/admin/overview');
    if (token !== state.token) return;
    const details = [
      ['Kết nối', humanStatus(data.consumer_status)],
      ['Phiên nguồn', data.source_session_id ?? '—'],
      ['Gói dữ liệu', data.last_sequence ?? '—'],
      ['Trạm sẵn sàng', data.buffer_ready_stations],
      ...Object.entries(data.buffer_depths),
    ];
    ui('adminDetails').replaceChildren(...details.map(([label, value]) => {
      const row = document.createElement('p');
      row.textContent = `${label} · ${value}`;
      return row;
    }));
  } catch (error) {
    if (token === state.token) ui('adminDetails').textContent = error.message;
  }
}

function clearSession() {
  state.token = null;
  state.user = null;
  state.boardValues.clear();
  ui('profileInitial').textContent = '?';
  for (const id of ['profile', 'profileLink', 'admin', 'adminLink']) ui(id).hidden = true;
  for (const id of ['profileEmail', 'profileRole', 'profileId', 'adminDetails', 'boardRows']) ui(id).replaceChildren();
  ui('boardStatus').textContent = 'Đăng nhập để theo dõi số liệu theo trạm.';
  sessionStorage.removeItem('skypulse_token');
  sessionStorage.removeItem('skypulse_user');
  clearInterval(state.timer);
}
function logoutPrompt() { clearSession(); toast('Đã đăng xuất an toàn'); openAuth(); }

function startPolling() {
  clearInterval(state.timer);
  state.timer = setInterval(refreshAll, (state.config?.refresh_seconds || 5) * 1000);
}

async function updatePublicHealth() {
  const health = await fetchJSON('/health', false);
  ui('databaseStatus').textContent = health.database_connected ? 'Sẵn sàng' : 'Mất kết nối';
  ui('modelStatus').textContent = health.model_loaded ? 'Artifact đã nạp' : health.fallback_active ? 'Baseline dự phòng' : 'Chưa sẵn sàng';
  updateConnectionStatus(health.consumer_connected, health.consumer_status);
}

async function refreshAll() {
  if (!state.token || state.refreshing) return;
  state.refreshing = true;
  const token = state.token;
  try {
    const [forecastPayload, observationPayload, status, model] = await Promise.all([
      fetchJSON('/api/v1/forecasts/latest'),
      fetchJSON('/api/v1/observations/latest'),
      fetchJSON('/api/v1/status'),
      fetchJSON('/api/v1/model'),
    ]);
    if (token !== state.token) return;
    state.forecasts = forecastPayload.forecasts || [];
    state.observations = observationPayload.observations || [];
    state.status = status;
    state.model = model;
    syncStationSelector();
    renderSystem();
    renderStations();
    renderSelectedStation();
    renderModel();
    renderBoard();
    await loadHistory();
  } catch (error) {
    if (state.token) toast(error.message);
  } finally {
    state.refreshing = false;
  }
}

function renderBoard() {
  if (!state.token) return;
  const connected = state.status?.consumer_connected;
  ui('boardStatus').textContent = [
    state.boardPaused ? 'Đã tạm dừng' : connected ? 'Đang nhận dữ liệu' : 'Đang chờ kết nối',
    state.boardPaused ? '' : `Gói ${state.status?.last_sequence ?? '—'}`,
    'Đơn vị µg/m³',
  ].filter(Boolean).join(' · ');
  if (state.boardPaused) return;
  const forecasts = new Map(state.forecasts.map((row) => [row.station, row.predicted_pm25]));
  const previous = state.boardValues;
  state.boardValues = new Map();
  ui('boardRows').replaceChildren(...state.observations.map((observation) => {
    const { station, pm25 } = observation;
    const predicted = forecasts.get(station);
    const value = `${formatNumber(pm25)} → ${formatNumber(predicted)}`;
    state.boardValues.set(station, value);
    const tile = document.createElement('button');
    tile.type = 'button';
    tile.className = 'board-tile';
    if (previous.has(station) && previous.get(station) !== value) tile.classList.add('board-tile-updated');
    const label = document.createElement('span');
    label.textContent = station;
    const numbers = document.createElement('strong');
    numbers.textContent = value;
    tile.title = 'Quan trắc hiện tại → Dự báo một giờ tới';
    tile.append(label, numbers);
    tile.addEventListener('click', () => {
      ui('stationSelect').value = station;
      ui('stationSelect').dispatchEvent(new Event('change'));
      location.assign('#stations');
    });
    return tile;
  }));
}

function syncStationSelector() {
  const names = [...new Set([...state.forecasts.map((item) => item.station), ...state.observations.map((item) => item.station)])].sort();
  if (!names.length) return;
  if (!state.station || !names.includes(state.station)) state.station = names[0];
  ui('stationSelect').innerHTML = names.map((name) => `<option value="${escapeHTML(name)}" ${name === state.station ? 'selected' : ''}>${escapeHTML(name)}</option>`).join('');
}

function renderSystem() {
  const status = state.status || {};
  updateConnectionStatus(status.consumer_connected, status.consumer_status);
  ui('sourceStatus').textContent = status.consumer_connected ? 'Streaming realtime' : humanStatus(status.consumer_status);
  ui('lastUpdate').textContent = status.last_event_at ? new Date(status.last_event_at).toLocaleTimeString('vi-VN') : '--:--:--';
  ui('heroStationCount').textContent = String(status.station_count || state.observations.length).padStart(2, '0');
  ui('heroBufferReady').textContent = String(status.buffer_ready_stations || 0).padStart(2, '0');
  ui('sessionId').textContent = status.source_session_id || '--';
  ui('sequenceId').textContent = status.last_sequence ?? '--';
  ui('stationUpdated').textContent = status.last_event_at ? `Cập nhật ${relativeTime(status.last_event_at)}` : 'Chưa có dữ liệu';
}

function updateConnectionStatus(connected, status) {
  const pill = ui('globalStatus');
  pill.classList.toggle('online', Boolean(connected));
  pill.querySelector('span:last-child').textContent = connected ? 'Live · Realtime' : humanStatus(status);
}

function humanStatus(status) {
  return ({ starting: 'Đang khởi tạo', restored: 'Đã phục hồi', backfilling: 'Đang backfill', connecting: 'Đang kết nối', reconnecting: 'Đang kết nối lại', stopped: 'Đã dừng' })[status] || 'Đang chờ nguồn';
}

function renderStations() {
  if (!state.observations.length) return;
  ui('stationGrid').innerHTML = state.observations.map((item) => {
    const level = airLevel(item.pm25);
    return `<button class="station-tile ${item.station === state.station ? 'active' : ''}" data-station="${escapeHTML(item.station)}" type="button"><small>${escapeHTML(item.station)}</small><strong>${formatNumber(item.pm25)} <span>µg/m³</span></strong><span class="station-aqi" style="background:${level.color};box-shadow:0 0 0 5px ${level.soft}"></span></button>`;
  }).join('');
  document.querySelectorAll('.station-tile').forEach((tile) => tile.addEventListener('click', async () => {
    state.station = tile.dataset.station;
    ui('stationSelect').value = state.station;
    renderStations(); renderSelectedStation(); await loadHistory();
  }));
}

function renderSelectedStation() {
  const observation = state.observations.find((item) => item.station === state.station) || {};
  const forecast = state.forecasts.find((item) => item.station === state.station) || {};
  const observed = numberOrNull(observation.pm25 ?? forecast.observed_pm25);
  const predicted = numberOrNull(forecast.predicted_pm25);
  const level = airLevel(observed);
  ui('observedPm25').textContent = formatNumber(observed);
  ui('predictedPm25').textContent = formatNumber(predicted);
  ui('heroPm25').textContent = formatNumber(observed);
  ui('heroForecast').textContent = predicted === null ? '--' : formatNumber(predicted);
  ui('aqiLabel').textContent = level.label;
  ui('observedNarrative').textContent = level.text;
  ui('observedMeter').style.width = `${Math.min(100, (observed || 0) / 1.5)}%`;
  ui('forecastTrend').textContent = trendText(observed, predicted);
  ui('predictionInterval').textContent = forecast.lower_bound == null ? '--' : `${formatNumber(forecast.lower_bound)}–${formatNumber(forecast.upper_bound)} µg/m³`;
  ui('latestError').textContent = formatNumber(forecast.absolute_error);
  ui('errorNarrative').textContent = forecast.absolute_error == null ? 'Sẽ xuất hiện khi dự báo được đối chiếu.' : forecast.absolute_error < 10 ? 'Sai số gần nhất đang ở vùng rất tốt.' : 'Theo dõi thêm các dự báo kế tiếp để đánh giá ổn định.';
  const depth = state.status?.buffer_depths?.[state.station] || 0;
  ui('bufferDepth').textContent = depth;
  ui('bufferNarrative').textContent = depth >= 25 ? 'Cửa sổ feature đã đủ cho lag và rolling 24 giờ.' : `Còn ${Math.max(0, 25 - depth)} quan trắc để mô hình sẵn sàng.`;
  renderInsight(observed, predicted, depth);
}

function renderInsight(observed, predicted, depth) {
  let title = 'Đang tích lũy cửa sổ dữ liệu';
  let text = 'SkyPulse cần tối thiểu 25 quan trắc liên tiếp để tạo lag và rolling statistics không rò rỉ tương lai.';
  const readiness = Math.min(100, depth / 25 * 100);
  if (predicted !== null && observed !== null) {
    const delta = predicted - observed;
    if (delta > 8) { title = 'PM2.5 có xu hướng tăng'; text = `Dự báo tăng ${formatNumber(delta)} µg/m³ trong một giờ tới. Người nhạy cảm nên hạn chế hoạt động ngoài trời kéo dài.`; }
    else if (delta < -8) { title = 'Chất lượng không khí đang cải thiện'; text = `PM2.5 được dự báo giảm ${formatNumber(Math.abs(delta))} µg/m³. Xu hướng cần được xác nhận bằng các quan trắc kế tiếp.`; }
    else { title = 'Không khí tương đối ổn định'; text = `Biến động dự kiến ${formatNumber(Math.abs(delta))} µg/m³, chưa cho thấy thay đổi lớn trong một giờ tới.`; }
  }
  ui('insightTitle').textContent = title;
  ui('insightText').textContent = text;
  ui('readinessText').textContent = `${Math.round(readiness)}%`;
  ui('readinessBar').style.width = `${readiness}%`;
  ui('heroReadiness').textContent = `${Math.round(readiness)}%`;
}

async function loadHistory() {
  if (!state.station || !state.token) return;
  try {
    const payload = await fetchJSON(`/api/v1/history?station=${encodeURIComponent(state.station)}&limit=72`);
    renderChart(payload.history || []);
  } catch (error) { console.warn(error); }
}

function renderChart(rows) {
  if (!window.Chart) return;
  const labels = rows.map((row) => new Date(row.forecast_time).toLocaleString('vi-VN', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }));
  const data = {
    labels,
    datasets: [
      { label: 'Quan trắc', data: rows.map((row) => row.actual_pm25 ?? null), borderColor: '#29a8e8', backgroundColor: '#29a8e8', pointRadius: 2, tension: .32, spanGaps: true },
      { label: 'Dự báo', data: rows.map((row) => row.predicted_pm25), borderColor: '#12b981', backgroundColor: '#12b981', pointRadius: 1.5, borderDash: [5, 4], tension: .32 },
      { label: 'Cận trên ± RMSE test', data: rows.map((row) => row.upper_bound), borderWidth: 0, pointRadius: 0, backgroundColor: 'rgba(18,185,129,.10)', fill: '+1' },
      { label: 'Cận dưới ± RMSE test', data: rows.map((row) => row.lower_bound), borderWidth: 0, pointRadius: 0, backgroundColor: 'rgba(18,185,129,.10)', fill: false },
    ],
  };
  const options = { responsive: true, maintainAspectRatio: false, interaction: { intersect: false, mode: 'index' }, plugins: { legend: { display: false }, tooltip: { backgroundColor: '#073f4c', padding: 12 } }, scales: { x: { grid: { display: false }, ticks: { color: '#78929a', maxTicksLimit: 8, font: { size: 9 } } }, y: { beginAtZero: true, grid: { color: 'rgba(8,67,78,.07)' }, ticks: { color: '#78929a', font: { size: 9 } }, title: { display: true, text: 'PM2.5 (µg/m³)', color: '#78929a', font: { size: 9 } } } } };
  if (state.chart) { state.chart.data = data; state.chart.update(); }
  else state.chart = new Chart(ui('forecastChart'), { type: 'line', data, options });
}

function renderModel() {
  const model = state.model || {};
  ui('modelVersion').textContent = model.model_version || '--';
  ui('modelName').textContent = model.model_name || 'Ensemble Learning';
  ui('featureCount').textContent = model.feature_count ?? '--';
  ui('modelRmse').textContent = formatNumber(model.metrics?.test?.rmse);
}

function airLevel(value) {
  if (value == null) return { label: 'Đang chờ', text: 'Đang tích lũy cửa sổ quan trắc.', color: '#91a5aa', soft: 'rgba(145,165,170,.12)' };
  if (value <= 35) return { label: 'Tốt', text: 'Không khí trong vùng tốt theo ngưỡng PM2.5.', color: '#12b981', soft: 'rgba(18,185,129,.12)' };
  if (value <= 75) return { label: 'Trung bình', text: 'Nhóm nhạy cảm nên theo dõi biến động tiếp theo.', color: '#e3b23c', soft: 'rgba(227,178,60,.14)' };
  if (value <= 115) return { label: 'Kém', text: 'Nên giảm hoạt động ngoài trời kéo dài.', color: '#f0844b', soft: 'rgba(240,132,75,.14)' };
  return { label: 'Ô nhiễm cao', text: 'Ưu tiên ở trong nhà và theo dõi khuyến cáo sức khỏe.', color: '#d84d68', soft: 'rgba(216,77,104,.14)' };
}

function trendText(observed, predicted) {
  if (observed == null || predicted == null) return '--';
  const delta = predicted - observed;
  return `${delta >= 0 ? '+' : '−'}${formatNumber(Math.abs(delta))}`;
}
function numberOrNull(value) { const number = Number(value); return value == null || !Number.isFinite(number) ? null : number; }
function formatNumber(value) { const number = numberOrNull(value); return number === null ? '--' : number.toLocaleString('vi-VN', { maximumFractionDigits: 1 }); }
function relativeTime(value) {
  const seconds = Math.max(0, (Date.now() - new Date(value).getTime()) / 1000);
  if (seconds < 60) return `${Math.round(seconds)} giây trước`;
  if (seconds < 3600) return `${Math.round(seconds / 60)} phút trước`;
  if (seconds < 86400) return `${Math.round(seconds / 3600)} giờ trước`;
  return `${Math.round(seconds / 86400)} ngày trước`;
}
function escapeHTML(value) { return String(value).replace(/[&<>'"]/g, (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;' })[char]); }
function toast(message) { ui('toast').textContent = message; ui('toast').classList.add('show'); setTimeout(() => ui('toast').classList.remove('show'), 3500); }
