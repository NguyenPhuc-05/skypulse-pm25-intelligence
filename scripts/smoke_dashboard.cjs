const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require(process.env.SKYPULSE_PLAYWRIGHT || 'playwright');

const appPath = path.resolve(__dirname, '../forecast_app');
const origin = 'https://skypulse-test.example';
const hours = ['2013-03-01T01:00:00+08:00', '2013-03-01T02:00:00+08:00'];
const observations = hours.map((source_datetime, index) => ({
  station: 'Dongsi', source_datetime, pm25: 59 + index, wind_direction: 'N', wind_speed: 2,
}));
const source_session_id = 'fixture-session';
const runtime = {
  source_session_id, consumer_connected: true, consumer_status: 'streaming', last_sequence: 2,
  station_count: 1, buffer_ready_stations: 0, buffer_depths: { Dongsi: 12 },
};
const responses = {
  '/api/v1/config': { refresh_seconds: 30 },
  '/api/v1/profile': { id: 'test', email: 'test@example.invalid', is_owner: false },
  '/health': { ...runtime, database_connected: true, model_loaded: true },
  '/api/v1/status': runtime,
  '/api/v1/observations/latest': { observations: observations.slice(-1) },
  '/api/v1/forecasts/latest': { forecasts: [{ station: 'Dongsi', predicted_pm25: 68 }] },
  '/api/v1/model': { model_name: 'Random Forest', metrics: { test: { rmse: 17 } } },
  '/api/v1/stations': { stations: [{ station: 'Dongsi', latitude: 39.929, longitude: 116.417 }] },
  '/api/v1/replay': { source_session_id, frames: observations.map((row, index) => ({
    sequence: index + 1, source_datetime: row.source_datetime, observations: [{ ...row, forecast_for_hour: 58 }],
  })) },
  '/api/v1/history': { source_session_id, history: [], observations },
  '/api/v1/accuracy': { source_session_id, count: 1, mae: 2, window: 24 },
};

(async () => {
  const channel = process.env.SKYPULSE_BROWSER_CHANNEL;
  const browser = await chromium.launch(channel ? { channel } : {});
  try {
    for (const width of [390, 1440]) {
      const page = await browser.newPage({ viewport: { width, height: 900 }, reducedMotion: 'reduce' });
      const pageErrors = [];
      page.on('pageerror', (error) => pageErrors.push(error.message));
      await page.addInitScript(() => sessionStorage.setItem('skypulse_token', 'fixture'));
      await page.route('**/*', async (route) => {
        const url = new URL(route.request().url());
        if (url.origin !== origin) return route.fulfill({ status: 200, body: '' });
        if (url.pathname === '/') {
          const body = fs.readFileSync(path.join(appPath, 'templates/dashboard.html'), 'utf8');
          return route.fulfill({ contentType: 'text/html; charset=utf-8', body });
        }
        if (url.pathname.startsWith('/static/')) {
          return route.fulfill({ path: path.join(appPath, url.pathname) });
        }
        assert.ok(url.pathname in responses, url.pathname);
        return route.fulfill({ json: responses[url.pathname] });
      });
      await page.goto(origin);
      await page.getByText('Đang làm nóng dữ liệu: 11/24 giờ quan trắc.').waitFor();
      await page.getByText('Quan trắc 60 · +1 giờ 68 µg/m³').waitFor();
      assert.ok(await page.locator('#gaugeObserved').getAttribute('transform'));
      await page.getByRole('link', { name: 'Bản đồ', exact: true }).click();
      await page.getByRole('button', { name: /Dongsi:.*PM2.5 60/ }).waitFor();
      await page.getByRole('button', { name: 'Phát lại', exact: true }).click();
      await page.getByRole('button', { name: /Dongsi:.*PM2.5 59/ }).waitFor();
      await page.getByRole('button', { name: 'Về dữ liệu mới nhất' }).click();
      await page.getByRole('button', { name: /Dongsi:.*PM2.5 60/ }).click();
      await page.waitForURL(/#stations$/);
      assert.equal(await page.locator('#stationSelect').inputValue(), 'Dongsi');
      await page.getByText('MAE trên tối đa 24 dự báo gần nhất, n=1.').waitFor();
      for (const tab of ['Tổng quan', 'Trạm đo', 'Bản đồ']) {
        await page.getByRole('link', { name: tab, exact: true }).click();
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), tab);
      }
      assert.deepEqual(pageErrors, []);
      await page.close();
      console.log(`Passed at ${width}px: readiness, gauge, map, replay, station navigation, MAE, overflow`);
    }
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
