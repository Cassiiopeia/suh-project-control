import assert from 'node:assert/strict';
import { beforeEach, test } from 'node:test';

import worker from '../src/index.js';
import { handleStatusRequest } from '../src/status_route.js';
import { FakeD1Database } from '../test_support/fake_d1.js';
import { createEnvironment } from '../test_support/fakes.js';
import {
  HIDDEN_STRINGS, STATUS_NOW_MILLISECONDS, createPublicIncidents, createPublicRollup, createRecentResults, createStatusConfig,
  createTodayRollup,
} from '../test_support/status_fixtures.js';

const ORIGIN = 'https://status.suhsaechan.kr';
const EXPECTED_CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src 'self' data:; base-uri 'none'; frame-ancestors 'none'";

beforeEach((context) => {
  context.mock.method(console, 'warn', () => {});
});

/** 공개·비공개 데이터가 든 D1 + 실행 SQL 기록 (daily_rollup·check_run에도 행을 넣어 읽지 않음 확인) */
function createSeededDatabase() {
  const database = new FakeD1Database();
  database.setMetaValue('config_json', JSON.stringify(createStatusConfig()));
  database.setMetaValue('recent_results_json', JSON.stringify(createRecentResults()));
  database.setMetaValue('today_rollup_json', JSON.stringify(createTodayRollup()));
  database.setMetaValue('public_rollup_json', JSON.stringify(createPublicRollup()));
  database.setMetaValue('public_incidents_json', JSON.stringify(createPublicIncidents()));
  database.setMetaValue('last_heartbeat_at', new Date(STATUS_NOW_MILLISECONDS - 60000).toISOString());
  for (const row of [{ day: '2026-11-05', service_id: 'elum-api', total: 10, ok: 0 }]) {
    database.prepare('INSERT INTO daily_rollup (day, service_id, total, ok) VALUES (?, ?, ?, ?)')
      .bind(row.day, row.service_id, row.total, row.ok).runSync();
  }
  database.prepare('INSERT INTO check_run (checked_at, results_json) VALUES (?, ?)').bind('2026-11-07T03:00:00Z', '{}').runSync();
  const executedSql = [];
  const originalPrepare = database.prepare.bind(database);
  database.prepare = (sql) => {
    executedSql.push(sql);
    return originalPrepare(sql);
  };
  database.executedSql = executedSql;
  return database;
}

/** Cache API 가짜 (URL 키), isMatchFailing·isPutFailing이면 예외 */
function createFakeCache({ isMatchFailing = false, isPutFailing = false } = {}) {
  const responseByUrl = new Map();
  return {
    responseByUrl,
    async match(request) {
      if (isMatchFailing) throw new Error('cache read broken');
      return responseByUrl.get(request.url)?.clone();
    },
    put(request, response) {
      if (isPutFailing) throw new Error('cache write broken');
      responseByUrl.set(request.url, response);
      return Promise.resolve();
    },
  };
}

test('GET / > 공개 HTML + 보안·캐시 헤더, 비공개 정보 없음', async () => {
  const database = createSeededDatabase();
  const response = await handleStatusRequest(new Request(`${ORIGIN}/`), createEnvironment(database), STATUS_NOW_MILLISECONDS, null);
  assert.equal(response.status, 200);
  assert.equal(response.headers.get('content-type'), 'text/html; charset=utf-8');
  assert.equal(response.headers.get('cache-control'), 'public, max-age=60');
  assert.equal(response.headers.get('x-content-type-options'), 'nosniff');
  assert.equal(response.headers.get('content-security-policy'), EXPECTED_CSP);
  const html = await response.text();
  assert.ok(html.includes('이룸 API'));
  for (const hidden of HIDDEN_STRINGS) assert.equal(html.includes(hidden), false, hidden);
});
