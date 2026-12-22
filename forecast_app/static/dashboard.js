const ui = (id) => document.getElementById(id);

const state = {
  config: null,
  token: sessionStorage.getItem('skypulse_token'),
  user: null,
  guest: false,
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
  pca: null,
  pcaRequest: null,
  mapStations: [],
  replayFrames: [],
  replayIndex: null,
  replayTimer: null,
  lastPulse: null,
  lab: readLabSettings(),
};

document.addEventListener('DOMContentLoaded', bootstrap);

async function bootstrap() {
  bindEvents();
  updateNavigation();
  await connectDashboard();
}

async function connectDashboard() {
  try {
    state.config = await fetchJSON('/api/v1/config', false);
    await updatePublicHealth();
    if (state.token) {
      await loadProfile();
      await refreshAll();
      startPolling();
    } else if (!['training', 'model'].includes(ui('workspace').dataset.activeScreen)) {
      openAuth();
    }
  } catch (error) {
    setStartupStatus('Đang kết nối lại với SkyPulse. Dịch vụ Render Free có thể cần thời gian để khởi động.');
    closeAuth();
    setTimeout(connectDashboard, 5000);
  }
}

function setStartupStatus(message, hours = null) {
  ui('startupStatus').hidden = !message;
  ui('startupMessage').textContent = message || '';
  ui('startupProgress').hidden = hours === null;
  ui('startupProgress').value = hours ?? 0;
  ui('workspace').classList.toggle('awaiting-data', Boolean(message));
}

function showRuntimeReadiness(health, runtime = null) {
  if (!health.consumer_connected) {
    setStartupStatus('Đang kết nối nguồn quan trắc của giảng viên. SkyPulse tự thử lại khi nguồn sẵn sàng.');
    return;
  }
  if (health.model_api && health.model_api.status !== 'up') {
    setStartupStatus('Đang chờ API mô hình. Quan trắc vẫn được cập nhật trong thời gian này.');
    return;
  }
  if (runtime && runtime.buffer_ready_stations === 0) {
    const depth = runtime.buffer_depths?.[state.station] ??
      Math.max(0, ...Object.values(runtime.buffer_depths || {}));
    const hours = Math.min(24, Math.max(0, depth - 1));
    setStartupStatus(`Đang làm nóng dữ liệu: ${hours}/24 giờ quan trắc.`, hours);
    return;
  }
  setStartupStatus('');
}

function bindEvents() {
  ui('profileButton').addEventListener('click', () => state.user ? openScreen('profile') : openAuth());
  ui('logoutButton').addEventListener('click', logoutPrompt);
  ui('adminRefresh').addEventListener('click', loadAdmin);
  window.addEventListener('hashchange', () => updateNavigation(true));
  window.addEventListener('popstate', () => updateNavigation(true));
  document.querySelectorAll('.main-nav a, .brand').forEach((link) => {
    link.addEventListener('click', (event) => {
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      openScreen(link.hash.slice(1));
    });
  });
  ui('boardSort').addEventListener('change', renderBoard);
  ui('labThreshold').value = state.lab.threshold;
  ui('labThreshold').addEventListener('input', (event) => {
    if (!event.target.validity.valid || event.target.value === '') return;
    state.lab.threshold = event.target.valueAsNumber;
    saveLabSettings();
  });
  for (const [id, key] of [['labFirst', 'first'], ['labSecond', 'second']]) {
    ui(id).addEventListener('change', (event) => {
      state.lab[key] = event.target.value;
      saveLabSettings();
    });
  }
  ui('labRows').addEventListener('click', (event) => {
    const station = event.target.closest('button[data-favorite]')?.dataset.favorite;
    if (!station) return;
    const favorites = state.lab.favorites;
    state.lab.favorites = favorites.includes(station)
      ? favorites.filter((name) => name !== station) : [...favorites, station];
    saveLabSettings();
  });
  ui('labFavorites').addEventListener('click', (event) => {
    const station = event.target.closest('button[data-compare]')?.dataset.compare;
    if (!station) return;
    state.lab.first = station;
    saveLabSettings();
    ui('labFirst').focus();
  });
  ui('errorAnalysisGroup').addEventListener('change', renderErrorAnalysis);
  ui('mapHeat').addEventListener('change', renderMap);
  ui('mapLive').addEventListener('click', () => {
    stopReplay();
    state.replayIndex = null;
    renderMap();
    void loadMap();
  });
  ui('replayPlay').addEventListener('click', toggleReplay);
  ui('replayStep').addEventListener('input', () => {
    stopReplay();
    state.replayIndex = Number(ui('replayStep').value);
    renderMap();
  });
  ui('replaySpeed').addEventListener('change', () => {
    if (state.replayTimer) {
      stopReplay();
      void toggleReplay();
    }
  });
  ui('pcaRefresh').addEventListener('click', () => void loadPca());
  ui('pcaStation').addEventListener('change', () => void renderPca());
  ui('pcaView').addEventListener('change', () => void renderPca());
  ui('boardPause').addEventListener('click', () => {
    state.boardPaused = !state.boardPaused;
    ui('boardPause').setAttribute('aria-pressed', String(state.boardPaused));
    ui('boardPause').textContent = state.boardPaused ? 'Tiếp tục bảng' : 'Tạm dừng bảng';
    renderBoard();
  });
  ui('closeAuth').addEventListener('click', closeAuth);
  ui('guestAccess').addEventListener('click', async () => {
    state.guest = true;
    closeAuth();
    openScreen('overview');
    await refreshAll();
    startPolling();
  });
  ui('authForm').addEventListener('submit', submitAuth);
  document.querySelectorAll('.auth-tabs button').forEach((button) => button.addEventListener('click', () => setAuthMode(button.dataset.mode)));
  ui('stationSelect').addEventListener('change', async (event) => {
    state.station = event.target.value;
    renderAccuracy();
    renderSelectedStation();
    if (ui('workspace').dataset.activeScreen === 'stations') await loadHistory();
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
      await fetchJSON(`${base}/register`, false, {
        method: 'POST',
        body: JSON.stringify({ email, password, client_id: state.config.client_id }),
      });
      setAuthMode('login');
      toast('Đăng ký thành công. Đang đăng nhập…');
    }
    const payload = await fetchJSON(`${base}/login`, false, {
      method: 'POST',
      body: JSON.stringify({ email, password, client_id: state.config.client_id }),
    });
    await fetchJSON('/api/v1/profile/session', false, {
      method: 'POST',
      headers: { Authorization: `Bearer ${payload.access_token}` },
    });
    state.guest = false;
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
  ui('profileAvatar').textContent = ui('profileInitial').textContent;
  ui('profileEmail').textContent = state.user.email || '—';
  ui('profileId').textContent = state.user.id;
  ui('profileRole').textContent = state.user.is_owner ? 'Quản trị viên' : 'Người dùng';
  ui('profileLink').hidden = false;
  ui('adminLink').hidden = !state.user.is_owner;
  updateNavigation();
}

function openScreen(screen) {
  if (location.hash !== `#${screen}`) history.pushState(null, '', `#${screen}`);
  updateNavigation(true);
}

function updateNavigation(resetScroll = false) {
  const links = [...document.querySelectorAll('.main-nav a')];
  const guest = state.guest && !state.token;
  ui('guestNotice').hidden = !guest;
  for (const link of links) {
    if (['#stations', '#air-lab', '#map', '#pca'].includes(link.hash)) link.hidden = guest;
  }
  const requested = links.find((link) => !link.hidden && link.hash === location.hash);
  const screen = requested?.hash.slice(1) || 'overview';
  const changed = ui('workspace').dataset.activeScreen !== screen;
  ui('workspace').dataset.activeScreen = screen;
  document.querySelectorAll('[data-screen]').forEach((panel) => {
    panel.hidden = panel.dataset.screen !== screen;
  });
  links.forEach((link) => {
    const active = link.hash === `#${screen}`;
    link.classList.toggle('active', active);
    if (active) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  });
  if (resetScroll && changed) window.scrollTo({ top: 0, behavior: 'instant' });
  if (changed && screen === 'admin') void loadAdmin();
  if (changed && screen === 'stations') void loadHistory();
  if (changed && screen === 'board') renderBoard();
  if (screen === 'air-lab') renderAirLab();
  if (changed && screen === 'overview') renderSelectedStation();
  if (screen === 'map' && (changed || (state.token && !state.mapStations.length))) void loadMap();
  if (screen !== 'map') stopReplay();
  if (screen === 'pca') {
    if (!state.pca) void loadPca();
    else if (changed) void renderPca();
  }
}

let plotlyScript;
function getPlotly() {
  if (window.Plotly) return Promise.resolve(window.Plotly);
  plotlyScript ??= new Promise((resolve, reject) => {
    const script = document.createElement('script');
    script.src = 'https://cdn.plot.ly/plotly-2.35.2.min.js';
    script.onload = () => resolve(window.Plotly);
    script.onerror = () => {
      script.remove();
      reject(new Error('Không tải được thư viện biểu đồ. Hãy thử làm mới.'));
    };
    document.head.append(script);
  }).catch((error) => {
    plotlyScript = null;
    throw error;
  });
  return plotlyScript;
}

async function loadPca() {
  const token = state.token;
  if (!token) {
    ui('pcaStatus').textContent = 'Đăng nhập để xem không gian PCA.';
    return;
  }
  if (state.pcaRequest) return;
  const request = fetchJSON('/api/v1/pca');
  state.pcaRequest = request;
  ui('pcaRefresh').disabled = true;
  ui('pcaStatus').textContent = 'Đang tính các thành phần chính…';
  try {
    const result = await request;
    if (token !== state.token) return;
    state.pca = result;
    const select = ui('pcaStation');
    const selected = select.value;
    const stations = [...new Set(result.points.map((point) => point.station))];
    select.replaceChildren(new Option('Tất cả trạm', ''), ...stations.map((station) => new Option(station)));
    if (stations.includes(selected)) select.value = selected;
    await renderPca();
  } catch (error) {
    if (token === state.token) ui('pcaStatus').textContent = error.message;
  } finally {
    if (state.pcaRequest === request) {
      state.pcaRequest = null;
      ui('pcaRefresh').disabled = false;
    }
  }
}

async function renderPca() {
  const result = state.pca;
  if (!result || ui('workspace').dataset.activeScreen !== 'pca') return;
  const plot = ui('pcaPlot');
  ui('pcaVariance').replaceChildren(...result.explained_variance.map((ratio, index) =>
    metricCard(`PC${index + 1} · Phương sai giải thích`, `${formatNumber(ratio * 100)}%`)));
  if (!result.points.length) {
    window.Plotly?.purge(plot);
    ui('pcaStatus').textContent = 'Chưa đủ cửa sổ liên tiếp có biến thiên PM2.5. Hãy thử lại khi dữ liệu đã tích lũy.';
    return;
  }
  try {
    const Plotly = await getPlotly();
    if (result !== state.pca || ui('workspace').dataset.activeScreen !== 'pca') return;
    const selected = ui('pcaStation').value;
    const is3d = ui('pcaView').value === '3d';
    const groups = Map.groupBy(result.points.filter((point) => !selected || point.station === selected),
      (point) => point.station);
    const traces = Array.from(groups, ([station, points]) => ({
      type: is3d ? 'scatter3d' : 'scatter',
      mode: 'markers',
      name: station,
      x: points.map((point) => point.components[0]),
      y: points.map((point) => point.components[1]),
      ...(is3d && { z: points.map((point) => point.components[2]) }),
      marker: { size: is3d ? 4 : 7, opacity: .8 },
      customdata: points.map((point) => [
        formatNumber(point.pm25),
        new Date(point.source_datetime).toLocaleString('vi-VN', { timeZone: 'Asia/Ho_Chi_Minh' }),
      ]),
      hovertemplate: 'PM2.5 %{customdata[0]} µg/m³<br>%{customdata[1]} (UTC+7)<extra>%{fullData.name}</extra>',
    }));
    const axes = ['PC1', 'PC2', 'PC3'].map((label, i) => ({ title: `${label} (${formatNumber(result.explained_variance[i] * 100)}%)`, gridcolor: '#d5e9ec' }));
    await Plotly.react(plot, traces, {
      ...(is3d ? { scene: { xaxis: axes[0], yaxis: axes[1], zaxis: axes[2], aspectmode: 'cube' } }
        : { xaxis: axes[0], yaxis: axes[1] }),
      margin: { t: 12, r: 15, b: 48, l: 48 },
      font: { color: '#174754' },
      paper_bgcolor: '#f6fcfb',
      plot_bgcolor: '#f6fcfb',
      legend: { orientation: 'h' },
      uirevision: is3d ? 'space' : 'plane',
    }, { responsive: true, displaylogo: false });
    if (result !== state.pca) return;
    const count = traces.reduce((total, trace) => total + trace.x.length, 0);
    ui('pcaStatus').textContent = `${count} cửa sổ · Gói ${result.source_sequence ?? '—'} · ${is3d ? 'Kéo để xoay biểu đồ' : 'Di chuột lên điểm để xem số đo'}`;
  } catch (error) {
    if (result === state.pca) ui('pcaStatus').textContent = error.message;
  }
}

function metricCard(label, value) {
  const card = document.createElement('div');
  card.className = 'panel-item';
  const name = document.createElement('dt');
  name.textContent = label;
  const reading = document.createElement('dd');
  reading.textContent = value;
  card.append(name, reading);
  return card;
}

async function loadAdmin() {
  const token = state.token;
  ui('adminMessage').textContent = 'Đang kiểm tra…';
  try {
    const [data, activity] = await Promise.all([
      fetchJSON('/api/v1/admin/overview'),
      fetchJSON(`${state.config.idp_api_url}/admin/activity?limit=100`),
    ]);
    if (token !== state.token) return;
    const details = [
      ['Kết nối', humanStatus(data.consumer_status)],
      ['Phiên nguồn', data.source_session_id ?? '—'],
      ['Gói dữ liệu', data.last_sequence ?? '—'],
      ['Trạm sẵn sàng', `${data.buffer_ready_stations}/${data.station_count}`],
    ];
    ui('adminDetails').replaceChildren(...details.map(([label, value]) => metricCard(label, value)));
    ui('adminStations').replaceChildren(...Object.entries(data.buffer_depths).map(([station, depth]) => {
      const row = document.createElement('tr');
      for (const value of [station, depth, depth >= 25 ? 'Sẵn sàng' : 'Đang tích lũy']) {
        row.insertCell().textContent = value;
      }
      return row;
    }));

    const summary = activity.summary || {};
    const identityDetails = [
      ['Người dùng', summary.total_users ?? 0],
      ['Tài khoản thường', summary.regular_users ?? 0],
      ['Lượt đăng ký', summary.registrations ?? 0],
      ['Lượt đăng nhập', summary.logins ?? 0],
      ['Lượt truy cập', summary.accesses ?? 0],
    ];
    ui('adminIdentitySummary').replaceChildren(
      ...identityDetails.map(([label, value]) => metricCard(label, value)),
    );
    ui('adminUsers').replaceChildren(...(activity.users || []).map((user) => {
      const row = document.createElement('tr');
      const projects = (user.projects || []).map((project) => project.project_name).join(', ') || 'Chưa ghi nhận';
      const lastLogin = user.last_login_at
        ? new Date(user.last_login_at).toLocaleString('vi-VN')
        : 'Chưa đăng nhập';
      for (const value of [user.email, user.is_owner ? 'Admin' : 'Người dùng', projects, lastLogin]) {
        row.insertCell().textContent = value;
      }
      return row;
    }));
    const eventNames = { register: 'Đăng ký', login: 'Đăng nhập', access: 'Truy cập' };
    ui('adminActivity').replaceChildren(...(activity.recent_events || []).map((event) => {
      const row = document.createElement('tr');
      const occurredAt = event.occurred_at ? new Date(event.occurred_at).toLocaleString('vi-VN') : '—';
      for (const value of [
        occurredAt,
        event.email,
        event.project_name,
        eventNames[event.event_type] || event.event_type,
        event.ip_address || '—',
      ]) {
        row.insertCell().textContent = value;
      }
      return row;
    }));
    ui('adminMessage').textContent = `Đã kiểm tra lúc ${new Date().toLocaleTimeString('vi-VN')}`;
  } catch (error) {
    if (token === state.token) ui('adminMessage').textContent = error.message;
  }
}

function clearSession() {
  state.token = null;
  state.guest = false;
  state.user = null;
  state.boardValues.clear();
  state.pca = null;
  stopReplay();
  state.replayIndex = null;
  state.replayFrames = [];
  ui('mapMatrix').replaceChildren();
  ui('mapMarkers').replaceChildren();
  state.pcaRequest = null;
  ui('pcaRefresh').disabled = false;
  ui('pcaVariance').replaceChildren();
  ui('pcaStation').replaceChildren(new Option('Tất cả trạm', ''));
  ui('pcaStatus').textContent = 'Đăng nhập để xem không gian PCA.';
  window.Plotly?.purge(ui('pcaPlot'));
  ui('profileInitial').textContent = '?';
  for (const id of ['profileLink', 'adminLink']) ui(id).hidden = true;
  for (const id of ['profileEmail', 'profileRole', 'profileId', 'adminDetails', 'adminStations', 'adminIdentitySummary', 'adminUsers', 'adminActivity', 'adminMessage', 'boardRows', 'boardSummary']) ui(id).replaceChildren();
  ui('boardStatus').textContent = 'Đăng nhập để theo dõi số liệu theo trạm.';
  sessionStorage.removeItem('skypulse_token');
  sessionStorage.removeItem('skypulse_user');
  clearInterval(state.timer);
  renderAirLab();
  if (['#profile', '#admin'].includes(location.hash)) openScreen('overview');
  else updateNavigation();
}
function logoutPrompt() { clearSession(); toast('Đã đăng xuất an toàn'); openAuth(); }

function startPolling() {
  clearInterval(state.timer);
  const seconds = state.config?.refresh_seconds || 5;
  state.timer = setInterval(refreshAll, (state.guest ? Math.max(seconds, 15) : seconds) * 1000);
}

async function updatePublicHealth() {
  const health = await fetchJSON('/health', false);
  showRuntimeReadiness(health);
  ui('sourceHost').textContent = health.observation_source?.host || '';
  ui('databaseStatus').textContent = health.database_connected ? 'Sẵn sàng' : 'Mất kết nối';
  const modelStates = { up: 'API mô hình sẵn sàng', waking: 'Đang đánh thức API mô hình', down: 'API mô hình chưa sẵn sàng' };
  ui('modelStatus').textContent = modelStates[health.model_api?.status] ||
    (health.model_loaded ? 'Artifact đã nạp' : health.fallback_active ? 'Baseline dự phòng' : 'Chưa sẵn sàng');
  updateConnectionStatus(health.consumer_connected, health.consumer_status);
}

async function refreshAll() {
  const token = state.token;
  const guest = state.guest && !token;
  if ((!token && !guest) || state.refreshing) return;
  state.refreshing = true;
  try {
    const prefix = guest ? '/api/v1/guest' : '/api/v1';
    const [forecastPayload, observationPayload, liveStatus, health] = await Promise.all([
      fetchJSON(prefix + '/forecasts/latest', !guest),
      fetchJSON(prefix + '/observations/latest', !guest),
      guest ? null : fetchJSON('/api/v1/status'),
      fetchJSON('/health', false),
    ]);
    if (token !== state.token || guest !== state.guest) return;
    const status = liveStatus || {
      consumer_connected: health.consumer_connected,
      consumer_status: health.consumer_status,
      last_event_at: observationPayload.observations?.[0]?.source_datetime,
    };
    state.modelApiStatus = health.model_api?.status;
    state.forecasts = state.modelApiStatus && state.modelApiStatus !== 'up' ? [] : (forecastPayload.forecasts || []);
    state.observations = observationPayload.observations || [];
    if (status.source_session_id !== state.status?.source_session_id) {
      renderAccuracy();
      if (state.chart) renderChart([]);
      stopReplay();
      state.replayIndex = null;
      state.replayFrames = [];
      ui('mapMatrix').replaceChildren();
      if (ui('workspace').dataset.activeScreen === 'map') void loadMap();
    }
    state.status = status;
    showRuntimeReadiness(health, status);
    ui('databaseStatus').textContent = health.database_connected ? 'Sẵn sàng' : 'Mất kết nối';
    if (health.model_api) {
      ui('modelStatus').textContent = health.model_api.status === 'up' ? 'API mô hình sẵn sàng'
        : health.model_api.status === 'waking' ? 'Đang đánh thức API mô hình (có thể mất ~1 phút)'
        : 'API mô hình chưa sẵn sàng';
    }
    syncStationSelector();
    renderSystem();
    renderStations();
    renderSelectedStation();
    renderModel();
    if (ui('workspace').dataset.activeScreen === 'board') renderBoard();
    if (ui('workspace').dataset.activeScreen === 'air-lab') renderAirLab();
    if (ui('workspace').dataset.activeScreen === 'map' && state.replayIndex === null) renderMap();
    if (ui('workspace').dataset.activeScreen === 'stations') await loadHistory();
    if (!guest && health.model_loaded && (!state.model || (health.model_api && state.model.model_version !== health.model_api.model_version))) {
      try {
        const model = await fetchJSON('/api/v1/model');
        if (token === state.token) {
          state.model = model;
          renderModel();
        }
      } catch (error) {
        if (token === state.token) console.warn(error.message);
      }
    }
  } catch (error) {
    if (state.token || state.guest) setStartupStatus('Tạm mất kết nối với SkyPulse. Đang tự thử lại.');
  } finally {
    state.refreshing = false;
  }
}

async function loadMap() {
  const token = state.token;
  if (!token) {
    ui('mapStatus').textContent = 'Đăng nhập để xem bản đồ quan trắc.';
    return;
  }
  try {
    const [catalog, replay] = await Promise.all([
      state.mapStations.length ? { stations: state.mapStations } : fetchJSON('/api/v1/stations'),
      fetchJSON('/api/v1/replay?hours=24'),
    ]);
    if (token !== state.token) return;
    if (state.status?.source_session_id && replay.source_session_id !== state.status.source_session_id) return;
    state.mapStations = catalog.stations;
    stopReplay();
    state.replayFrames = replay.frames;
    state.replayIndex = null;
    ui('replayStep').max = Math.max(0, replay.frames.length - 1);
    renderMapMatrix();
    renderMap();
  } catch (error) {
    if (token === state.token) ui('mapStatus').textContent = error.message;
  }
}

function stopReplay() {
  clearInterval(state.replayTimer);
  state.replayTimer = null;
  ui('replayPlay').textContent = 'Phát lại';
}

async function toggleReplay() {
  if (state.replayTimer) {
    stopReplay();
    return;
  }
  if (!state.replayFrames.length) await loadMap();
  if (!state.replayFrames.length || ui('workspace').dataset.activeScreen !== 'map') return;
  const last = state.replayFrames.length - 1;
  if (state.replayIndex === null || state.replayIndex >= last) state.replayIndex = 0;
  ui('replayPlay').textContent = 'Tạm dừng';
  renderMap();
  state.replayTimer = setInterval(() => {
    if (state.replayIndex >= last) return stopReplay();
    state.replayIndex += 1;
    renderMap();
  }, 1200 / Number(ui('replaySpeed').value));
}

function selectMapStation(station) {
  if (![...ui('stationSelect').options].some((option) => option.value === station)) return;
  ui('stationSelect').value = station;
  ui('stationSelect').dispatchEvent(new Event('change'));
  openScreen('stations');
}

function mapTime(value) {
  return value ? new Date(value).toLocaleString('vi-VN', {
    timeZone: 'Asia/Shanghai', day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit',
  }) : '—';
}

function mapSvg(tag, attributes = {}, content = '') {
  const element = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
  element.textContent = content;
  return element;
}

const windHeadings = 'N NNE NE ENE E ESE SE SSE S SSW SW WSW W WNW NW NNW'.split(' ');
const mapRadius = (value) => 6 + Math.min(16, Math.sqrt(Math.max(0, value || 0)));

function renderMap() {
  if (!state.token || ui('workspace').dataset.activeScreen !== 'map') return;
  const frame = state.replayIndex === null ? null : state.replayFrames[state.replayIndex];
  const source = frame?.observations || state.observations;
  const byStation = new Map(source.map((item) => [item.station, item]));
  const estimates = new Map(state.forecasts.map((item) => [item.station, item.predicted_pm25]));
  const points = state.mapStations.map(({ station, latitude, longitude }) => ({
    ...byStation.get(station), station,
    x: 48 + (longitude - 116.16) * 1170,
    y: 54 + (40.34 - latitude) * 775,
  }));
  const svg = ui('mapMarkers');
  const focused = document.activeElement?.getAttribute('data-station');
  svg.replaceChildren(mapSvg('text', { x: 28, y: 30, class: 'map-label' }, '↑ Bắc'));
  for (const point of points) {
    const value = numberOrNull(point.pm25);
    const level = airLevel(value);
    const radius = mapRadius(value);
    const predicted = numberOrNull(frame ? point.forecast_for_hour : estimates.get(point.station));
    const delta = value !== null && predicted !== null ? predicted - value : null;
    const group = mapSvg('g', {
      transform: `translate(${point.x} ${point.y})`, tabindex: '0', role: 'button',
      'data-station': point.station, class: 'map-station',
    });
    const label = `${point.station}: ${level.label}; PM2.5 ${formatNumber(value)}; dự báo ${formatNumber(predicted)}; chênh lệch ${formatNumber(delta)} µg/m³`;
    group.setAttribute('aria-label', label);
    group.append(mapSvg('title', {}, label));
    if (frame && predicted !== null) group.append(mapSvg('circle', {
      r: mapRadius(predicted) + 3, fill: 'none', stroke: '#174754', 'stroke-width': 2, 'stroke-dasharray': '3 3',
    }));
    group.append(mapSvg('circle', { r: radius, fill: level.color, stroke: '#fff', 'stroke-width': 2 }));
    const direction = windHeadings.indexOf((point.wind_direction || '').toUpperCase());
    if (direction >= 0 && point.wind_speed > 0) {
      const length = 10 + Math.min(22, point.wind_speed * 3);
      group.append(mapSvg('path', {
        d: `M 0 -${radius} v -${length} m -4 5 l 4 -5 l 4 5`,
        transform: `rotate(${direction * 22.5 + 180})`, stroke: '#174754', fill: 'none', 'stroke-width': 2,
      }));
    }
    group.append(mapSvg('text', { y: radius + 15, 'text-anchor': 'middle', class: 'map-label' }, point.station));
    group.addEventListener('click', () => selectMapStation(point.station));
    group.addEventListener('keydown', (event) => {
      if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault();
        selectMapStation(point.station);
      }
    });
    svg.append(group);
    if (focused === point.station) group.focus({ preventScroll: true });
  }
  renderMapHeat(points);
  ui('replayStep').value = state.replayIndex ?? Math.max(0, state.replayFrames.length - 1);
  ui('mapStatus').textContent = `${frame ? 'Phát lại' : 'Mới nhất'} · ${mapTime(frame?.source_datetime || source[0]?.source_datetime)} · ${source.length} trạm`;
}

function renderMapHeat(points) {
  const canvas = ui('mapHeatLayer');
  const context = canvas.getContext('2d');
  if (!context) return;
  context.clearRect(0, 0, canvas.width, canvas.height);
  if (!ui('mapHeat').checked) return;
  const valid = points.filter((point) => numberOrNull(point.pm25) !== null);
  if (!valid.length) return;
  const image = context.createImageData(canvas.width, canvas.height);
  for (let y = 0; y < canvas.height; y += 1) {
    for (let x = 0; x < canvas.width; x += 1) {
      let weighted = 0;
      let weightSum = 0;
      for (const point of valid) {
        const distance = (point.x - x * 700 / canvas.width) ** 2 + (point.y - y * 480 / canvas.height) ** 2;
        const weight = 1 / Math.max(100, distance);
        weighted += weight * point.pm25;
        weightSum += weight;
      }
      const color = Number.parseInt(airLevel(weighted / weightSum).color.slice(1), 16);
      const offset = (y * canvas.width + x) * 4;
      image.data.set([(color >> 16) & 255, (color >> 8) & 255, color & 255, 65], offset);
    }
  }
  context.putImageData(image, 0, 0);
}

function renderMapMatrix() {
  const table = document.createElement('table');
  table.className = 'station-health map-matrix';
  const heading = table.createTHead().insertRow();
  for (const label of ['Trạm', ...state.replayFrames.map((frame) => mapTime(frame.source_datetime))]) {
    const cell = document.createElement('th');
    cell.scope = 'col';
    cell.textContent = label;
    heading.append(cell);
  }
  const body = table.createTBody();
  for (const { station } of state.mapStations) {
    const row = body.insertRow();
    const head = document.createElement('th');
    head.scope = 'row';
    head.textContent = station;
    row.append(head);
    for (const [index, frame] of state.replayFrames.entries()) {
      const value = numberOrNull(frame.observations.find((entry) => entry.station === station)?.pm25);
      const level = airLevel(value);
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = formatNumber(value);
      button.style.backgroundColor = level.soft;
      button.setAttribute('aria-label', `${station}, ${mapTime(frame.source_datetime)}, ${formatNumber(value)} µg/m³, ${level.label}`);
      button.addEventListener('click', () => {
        stopReplay();
        state.replayIndex = index;
        renderMap();
      });
      row.insertCell().append(button);
    }
  }
  ui('mapMatrix').replaceChildren(table);
}

function renderBoard() {
  if (!state.token && !state.guest) return;
  const connected = state.status?.consumer_connected;
  ui('boardStatus').textContent = [
    state.boardPaused ? 'Đã tạm dừng' : connected ? 'Đang nhận dữ liệu' : 'Đang chờ kết nối',
    state.boardPaused ? '' : `Gói ${state.status?.last_sequence ?? '—'}`,
    'Đơn vị µg/m³',
  ].filter(Boolean).join(' · ');
  if (state.boardPaused) return;
  const forecasts = new Map(state.forecasts.map((row) => [row.station, row.predicted_pm25]));
  const rows = state.observations.map(({ station, pm25 }) => {
    const observed = numberOrNull(pm25);
    const predicted = numberOrNull(forecasts.get(station));
    return { station, observed, predicted, delta: observed === null || predicted === null ? null : predicted - observed };
  });
  const maxReading = rows.filter((row) => row.observed !== null).sort((a, b) => b.observed - a.observed)[0];
  const maxRise = rows.filter((row) => row.delta > 0).sort((a, b) => b.delta - a.delta)[0];
  ui('boardSummary').replaceChildren(
    metricCard('Trạm có số đo', rows.filter((row) => row.observed !== null).length),
    metricCard('PM2.5 cao nhất', maxReading ? `${maxReading.station} · ${formatNumber(maxReading.observed)}` : '—'),
    metricCard('Dự báo tăng mạnh nhất', maxRise ? `${maxRise.station} · +${formatNumber(maxRise.delta)}` : '—'),
  );
  const sortKey = { pm25: 'observed', delta: 'delta' }[ui('boardSort').value];
  rows.sort((a, b) => {
    if (sortKey && a[sortKey] !== b[sortKey]) {
      if (a[sortKey] === null) return 1;
      if (b[sortKey] === null) return -1;
      return b[sortKey] - a[sortKey];
    }
    return a.station.localeCompare(b.station);
  });
  const previous = state.boardValues;
  const focusedStation = document.activeElement?.dataset.boardStation;
  state.boardValues = new Map();
  const tiles = rows.map(({ station, observed, predicted, delta }) => {
    const value = `${formatNumber(observed)} → ${formatNumber(predicted)}`;
    state.boardValues.set(station, value);
    const tile = document.createElement('button');
    tile.type = 'button';
    tile.className = 'board-tile';
    tile.dataset.boardStation = station;
    tile.style.setProperty('--station-color', airLevel(observed).color);
    if (previous.has(station) && previous.get(station) !== value) tile.classList.add('board-tile-updated');
    const label = document.createElement('span');
    label.textContent = station;
    const numbers = document.createElement('strong');
    numbers.textContent = value;
    tile.title = 'Quan trắc hiện tại → Dự báo một giờ tới';
    const change = document.createElement('small');
    change.textContent = delta === null ? 'Đang chờ dự báo' : `Δ sau 1 giờ: ${delta > 0 ? '+' : ''}${formatNumber(delta)} µg/m³`;
    tile.append(label, numbers, change);
    tile.addEventListener('click', () => {
      ui('stationSelect').value = station;
      ui('stationSelect').dispatchEvent(new Event('change'));
      openScreen('stations');
    });
    return tile;
  });
  ui('boardRows').replaceChildren(...tiles);
  if (focusedStation) tiles.find((tile) => tile.dataset.boardStation === focusedStation)?.focus({ preventScroll: true });
}

function readLabSettings() {
  let saved;
  try { saved = JSON.parse(localStorage.getItem('skypulse_air_lab')); } catch {}
  return {
    first: typeof saved?.first === 'string' ? saved.first : '',
    second: typeof saved?.second === 'string' ? saved.second : '',
    threshold: Number.isInteger(saved?.threshold) && saved.threshold >= 0 && saved.threshold <= 1000 ? saved.threshold : 35,
    favorites: Array.isArray(saved?.favorites) ? saved.favorites.filter((name) => typeof name === 'string') : [],
  };
}

function saveLabSettings() {
  try { localStorage.setItem('skypulse_air_lab', JSON.stringify(state.lab)); } catch {}
  renderAirLab();
}

function renderAirLab() {
  const observations = new Map((state.token ? state.observations : []).map((row) => [row.station, row]));
  const forecasts = new Map((state.token ? state.forecasts : []).map((row) => [row.station, row]));
  const names = [...new Set([...observations.keys(), ...forecasts.keys()])].sort();
  const { first, second, threshold, favorites } = state.lab;
  const selected = [names.includes(first) ? first : names[0], names.includes(second) ? second : names[1]];
  for (const [index, id] of ['labFirst', 'labSecond'].entries()) {
    const select = ui(id);
    if (JSON.stringify([...select.options].map((option) => option.value)) !== JSON.stringify(names)) {
      select.replaceChildren(...names.map((name) => new Option(name, name)));
    }
    select.value = selected[index] ?? '';
    select.disabled = !names.length;
  }
  ui('labStatus').textContent = !state.token ? 'Đăng nhập để xem số liệu theo trạm.'
    : names.length ? 'PM2.5 tính theo µg/m³ · Tự cập nhật theo luồng quan trắc.'
      : 'Đang chờ dữ liệu quan trắc.';
  const rows = [...new Set(selected.filter(Boolean))].map((name) => {
    const forecast = forecasts.get(name);
    const predicted = numberOrNull(forecast?.predicted_pm25);
    const label = predicted === null ? 'Chờ dự báo' : predicted > threshold ? 'Vượt ngưỡng' : 'Trong ngưỡng';
    const favorite = favorites.includes(name);
    return `<tr><th scope="row">${escapeHTML(name)}</th><td>${formatNumber(observations.get(name)?.pm25)}</td>
      <td>${formatNumber(predicted)}</td><td>${label}</td>
      <td><button type="button" data-favorite="${escapeHTML(name)}" aria-label="Yêu thích trạm ${escapeHTML(name)}" aria-pressed="${favorite}">${favorite ? '★ Đã lưu' : '☆ Lưu trạm'}</button></td></tr>`;
  }).join('');
  const rowsBody = ui('labRows');
  if (rowsBody.dataset.rendered !== rows) {
    const focusedStation = rowsBody.contains(document.activeElement) ? document.activeElement.dataset.favorite : null;
    rowsBody.innerHTML = rows;
    rowsBody.dataset.rendered = rows;
    if (focusedStation) [...rowsBody.querySelectorAll('button')].find((button) => button.dataset.favorite === focusedStation)?.focus();
  }
  const [a, b] = selected.map((name) => forecasts.get(name));
  const aValue = numberOrNull(a?.predicted_pm25);
  const bValue = numberOrNull(b?.predicted_pm25);
  ui('labDifference').textContent = names.length > 1 && selected[0] === selected[1] ? 'Chọn hai trạm khác nhau để so sánh.'
    : aValue !== null && bValue !== null && a.forecast_time && a.forecast_time === b.forecast_time
      ? `Chênh lệch dự báo cùng thời điểm: ${formatNumber(Math.abs(aValue - bValue))} µg/m³.` : '';
  const shortcuts = favorites.filter((name) => names.includes(name))
    .map((name) => `<button type="button" data-compare="${escapeHTML(name)}">${escapeHTML(name)}</button>`).join('');
  const favoriteList = ui('labFavorites');
  if (favoriteList.dataset.rendered !== shortcuts) {
    favoriteList.innerHTML = shortcuts || '<span>Chưa có trạm yêu thích trong danh sách hiện tại.</span>';
    favoriteList.dataset.rendered = shortcuts;
  }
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
  const pulse = `${status.source_session_id}:${status.last_sequence}`;
  if (status.last_sequence != null && pulse !== state.lastPulse) {
    state.lastPulse = pulse;
    if (!matchMedia('(prefers-reduced-motion: reduce)').matches) {
      ui('globalStatus').animate([{ boxShadow: '0 0 0 0 #21ba9b66' }, { boxShadow: '0 0 0 12px #21ba9b00' }], 600);
    }
  }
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
  renderAirGauge(observed, predicted, level);
  ui('aqiLabel').textContent = level.label;
  ui('observedNarrative').textContent = level.text;
  ui('observedMeter').style.width = `${Math.min(100, (observed || 0) / 1.5)}%`;
  ui('forecastTrend').textContent = predicted === null && state.modelApiStatus && state.modelApiStatus !== 'up'
    ? 'Đang chờ API mô hình' : trendText(observed, predicted);
  ui('predictionInterval').textContent = forecast.lower_bound == null ? '--' : `${formatNumber(forecast.lower_bound)}–${formatNumber(forecast.upper_bound)} µg/m³`;
  const depth = state.status?.buffer_depths?.[state.station] || 0;
  ui('bufferDepth').textContent = depth;
  ui('bufferNarrative').textContent = depth >= 25 ? 'Cửa sổ feature đã đủ cho lag và rolling 24 giờ.' : `Còn ${Math.max(0, 25 - depth)} quan trắc để mô hình sẵn sàng.`;
  renderInsight(observed, predicted, depth);
  renderStationAdvisory(state.token || state.guest ? observed : null, state.token || state.guest ? predicted : null);
}

function stationAdvice(observed, predicted) {
  const value = observed === null ? predicted : predicted === null ? observed : Math.max(observed, predicted);
  if (value === null) return { level: 'waiting', message: 'Chưa đủ dữ liệu PM2.5 để đưa ra gợi ý.' };
  if (value <= 35) return { level: 'low', message: 'PM2.5 ở mức thấp theo thang SkyPulse. Có thể cân nhắc đi bộ nhẹ nếu AQI chính thức tại chỗ thuận lợi.' };
  if (value <= 75) return { level: 'moderate', message: 'PM2.5 tăng. Rút ngắn thời gian vận động ngoài trời. Trẻ em, người cao tuổi và người có bệnh tim phổi nên ưu tiên tập trong nhà nếu AQI tại chỗ xấu.' };
  if (value <= 115) return { level: 'high', message: 'PM2.5 cao. Chuyển buổi tập vào trong nhà. Nếu cần ra ngoài khi AQI xấu, cân nhắc khẩu trang lọc hạt N95 ôm kín mặt và đi trong thời gian ngắn.' };
  return { level: 'very-high', message: 'PM2.5 rất cao. Hoãn đi bộ hoặc tập ngoài trời. Nếu buộc phải ra ngoài khi AQI xấu, rút ngắn thời gian và cân nhắc đeo N95 ôm kín mặt.' };
}

function renderStationAdvisory(observed, predicted) {
  const { level, message } = stationAdvice(observed, predicted);
  ui('stationAdvisory').dataset.level = level;
  const source = predicted !== null && (observed === null || predicted > observed)
    ? `Dự báo +1 giờ: ${formatNumber(predicted)} µg/m³.`
    : observed === null ? '' : `Quan trắc: ${formatNumber(observed)} µg/m³.`;
  const text = [observed !== null || predicted !== null ? state.station : '', source, message].filter(Boolean).join(' · ');
  const result = ui('advisoryResult');
  if (result.textContent !== text) result.textContent = text;
}

let airParticleLoop = null;
function renderAirGauge(observed, predicted, level) {
  ui('overview').style.setProperty('--air-tint', level.soft);
  ui('overview').style.setProperty('--air-accent', level.color);
  for (const [id, value] of [['gaugeObserved', observed], ['gaugeForecast', predicted]]) {
    ui(id).style.visibility = value === null ? 'hidden' : 'visible';
    ui(id).setAttribute('transform', `rotate(${Math.min(300, Math.max(0, value ?? 0)) * 0.6} 100 95)`);
  }
  ui('gaugeLegend').textContent = `Quan trắc ${formatNumber(observed)} · +1 giờ ${formatNumber(predicted)} µg/m³`;
  cancelAnimationFrame(airParticleLoop);
  const canvas = ui('airParticles');
  const context = canvas.getContext('2d');
  if (!context) return;
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const count = Math.min(32, Math.round(Math.max(0, observed || 0) / 8));
  const paint = (time) => {
    context.clearRect(0, 0, canvas.width, canvas.height);
    if (ui('workspace').dataset.activeScreen !== 'overview' || reduced.matches || !state.token || !count) return;
    context.fillStyle = level.color;
    context.globalAlpha = .26;
    for (let i = 0; i < count; i += 1) {
      const x = (i * 137 + time * (0.012 + (i % 3) * 0.007)) % canvas.width;
      const y = (i * 191) % canvas.height;
      context.fillRect(x, y, 2 + i % 3, 2 + i % 3);
    }
    airParticleLoop = requestAnimationFrame(paint);
  };
  airParticleLoop = requestAnimationFrame(paint);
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
  const { station, token } = state;
  if (!station || !token) return;
  try {
    const [payload, accuracy] = await Promise.all([
      fetchJSON(`/api/v1/history?station=${encodeURIComponent(station)}&limit=72`),
      fetchJSON(`/api/v1/accuracy?station=${encodeURIComponent(station)}&window=24`),
    ]);
    if (station !== state.station || token !== state.token || ui('workspace').dataset.activeScreen !== 'stations') return;
    if (state.status && payload.source_session_id !== state.status.source_session_id) return;
    renderChart(payload.history || [], payload.observations || []);
    renderAccuracy(accuracy.source_session_id === payload.source_session_id ? accuracy : null);
  } catch (error) { console.warn(error); }
}

function renderAccuracy(accuracy) {
  ui('latestError').textContent = formatNumber(accuracy?.mae);
  ui('errorNarrative').textContent = accuracy?.count
    ? `MAE trên tối đa ${accuracy.window} dự báo gần nhất, n=${accuracy.count}.`
    : 'Đang chờ dự báo được đối chiếu.';
}

function renderChart(rows, observations = []) {
  if (!window.Chart) return;
  const timeline = new Map();
  const at = (timestamp) => {
    const time = new Date(timestamp).getTime();
    if (!timeline.has(time)) timeline.set(time, {});
    return timeline.get(time);
  };
  for (const row of rows) {
    at(row.observation_time).observed = row.observed_pm25;
    const target = at(row.forecast_time);
    if (row.actual_pm25 != null) target.observed = row.actual_pm25;
    Object.assign(target, { forecast: row.predicted_pm25, lower: row.lower_bound, upper: row.upper_bound });
  }
  for (const row of observations) at(row.source_datetime).observed = row.pm25;
  const points = [...timeline].sort(([a], [b]) => a - b);
  const labels = points.map(([time]) => new Date(time).toLocaleString('vi-VN', {
    day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Shanghai',
  }));
  const values = (key) => points.map(([, item]) => item[key] ?? null);
  const data = {
    labels,
    datasets: [
      { label: 'Quan trắc', data: values('observed'), borderColor: '#29a8e8', backgroundColor: '#29a8e8', pointRadius: 2, tension: .32 },
      { label: 'Dự báo', data: values('forecast'), borderColor: '#12b981', backgroundColor: '#12b981', pointRadius: 1.5, borderDash: [5, 4], tension: .32 },
      { label: 'Cận trên ± RMSE test', data: values('upper'), borderWidth: 0, pointRadius: 0, backgroundColor: 'rgba(18,185,129,.10)', fill: '+1' },
      { label: 'Cận dưới ± RMSE test', data: values('lower'), borderWidth: 0, pointRadius: 0, backgroundColor: 'rgba(18,185,129,.10)', fill: false },
    ],
  };
  const options = { responsive: true, maintainAspectRatio: false, interaction: { intersect: false, mode: 'index' }, plugins: { legend: { display: false }, tooltip: { backgroundColor: '#073f4c', padding: 12 } }, scales: { x: { grid: { display: false }, ticks: { color: '#78929a', maxTicksLimit: 8, font: { size: 9 } } }, y: { beginAtZero: true, grid: { color: 'rgba(8,67,78,.07)' }, ticks: { color: '#78929a', font: { size: 9 } }, title: { display: true, text: 'PM2.5 (µg/m³)', color: '#78929a', font: { size: 9 } } } } };
  if (state.chart) { state.chart.data = data; state.chart.update(); }
  else state.chart = new Chart(ui('forecastChart'), { type: 'line', data, options });
}

function renderModel() {
  const model = state.model || {};
  const interval = model.error_band;
  const band = interval?.method === 'split_conformal'
    ? `Khoảng dự báo ${formatNumber(interval.target_coverage * 100)}% · phủ ${formatNumber(interval.test_coverage * 100)}% trên test`
    : 'Dải tham chiếu ± RMSE test';
  ui('intervalLabel').textContent = band;
  ui('chartBand').textContent = band;
  ui('modelVersion').textContent = model.model_version || '--';
  ui('modelName').textContent = model.model_name || 'Ensemble Learning';
  ui('featureCount').textContent = model.feature_count ?? '--';
  ui('modelRmse').textContent = formatNumber(model.metrics?.test?.rmse);
  renderErrorAnalysis();
}

function renderErrorAnalysis() {
  const analysis = state.model?.error_analysis;
  const high = analysis?.pollution?.['≥150'];
  ui('errorAnalysisNote').textContent = high
    ? `Ở mức PM2.5 từ 150 µg/m³, chênh lệch trung bình giữa dự báo và thực tế là ${formatNumber(high.bias)} µg/m³ (n=${high.count}).`
    : 'Chưa có báo cáo phân tích lỗi cho phiên bản mô hình này.';
  const selected = ui('errorAnalysisGroup').value;
  const groups = Object.entries(analysis?.[selected] || {});
  if (selected === 'pollution') {
    const order = ['<35', '35–<75', '75–<150', '≥150'];
    groups.sort(([left], [right]) => order.indexOf(left) - order.indexOf(right));
  }
  ui('errorAnalysisRows').replaceChildren(...groups.map(([label, score]) => {
    const row = document.createElement('tr');
    for (const value of [label, score.count, score.mae, score.rmse, score.bias, score.persistence_mae]) {
      row.insertCell().textContent = typeof value === 'number' ? formatNumber(value) : value;
    }
    return row;
  }));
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
