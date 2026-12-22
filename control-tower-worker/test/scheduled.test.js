import assert from 'node:assert/strict';
import { beforeEach, test } from 'node:test';

import { handleHeartbeat } from '../src/heartbeat.js';
import { runScheduled } from '../src/scheduled.js';
import { FakeD1Database } from '../test_support/fake_d1.js';
import {
  BASE_MILLISECONDS, TEST_WEBHOOK_URL, createEnvironment, createFakeFetch, createSignedHeartbeatRequest, webhookCalls,
} from '../test_support/fakes.js';

const SECOND_MILLISECONDS = 1000;
const MINUTE_MILLISECONDS = 60 * SECOND_MILLISECONDS;
const DAY_MILLISECONDS = 24 * 60 * MINUTE_MILLISECONDS;
// 2026-11-04 KST 23:58 (= 14:58Z)
const BEFORE_KST_MIDNIGHT_MILLISECONDS = Date.UTC(2026, 10, 4, 14, 58);
const SILENCE_TEXT = '관제소 심박 끊김(마지막 09:00 KST). 집 인터넷, Windows 서버, NAS 중 하나 장애 가능';

let database;
let environment;

beforeEach((context) => {
  database = new FakeD1Database();
  environment = createEnvironment(database);
  context.mock.method(console, 'warn', () => {});
  context.mock.method(console, 'log', () => {});
  context.mock.method(console, 'error', () => {});
});

function service(id, overrides = {}) {
  return {
    id, name: id, project_id: 'elum', status: 'active', is_public: true,
    external: { url: `https://${id}.example.com/`, expect: [], timeout_seconds: 10 }, ...overrides,
  };
}

function storeConfig(services, alert = { failures_to_down: 3, slow_milliseconds: 5000 }) {
  database.setMetaValue('config_json', JSON.stringify({ alert, projects: [], services, maintenance: [] }));
  database.setMetaValue('config_version', 'v1');
}

/** 서비스 상태 코드 표 + 웹훅 상태 코드로 응답하는 fetch */
function routedFetch(statusByHost = {}, webhookStatus = 204) {
  return createFakeFetch((url) => {
    if (url === TEST_WEBHOOK_URL) return new Response(null, { status: webhookStatus });
    return new Response('ignored body', { status: statusByHost[new URL(url).host] ?? 200 });
  });
}

function checkRunCount() {
  return database.query('SELECT COUNT(*) AS count FROM check_run')[0].count;
}


test('심박 3분 초과면 비상 알림 1회, 끊긴 동안 반복 없음, 다음 심박에서 복구 1회', async () => {
  database.setMetaValue('last_heartbeat_at', new Date(BASE_MILLISECONDS).toISOString());

  const atLimit = routedFetch();
  await runScheduled(environment, BASE_MILLISECONDS + 180 * SECOND_MILLISECONDS, atLimit);
  assert.equal(webhookCalls(atLimit).length, 0);

  const silent = routedFetch();
  await runScheduled(environment, BASE_MILLISECONDS + 181 * SECOND_MILLISECONDS, silent);
  const sent = webhookCalls(silent);
  assert.equal(sent.length, 1);
  assert.deepEqual(JSON.parse(sent[0].init.body), { content: SILENCE_TEXT, allowed_mentions: { parse: [] } });
  assert.equal(database.metaValue('emergency_state'), 'down');
  assert.equal(database.metaValue('emergency_since'), '2026-11-04T00:00:00.000Z');

  const stillSilent = routedFetch();
  await runScheduled(environment, BASE_MILLISECONDS + 4 * MINUTE_MILLISECONDS, stillSilent);
  assert.equal(webhookCalls(stillSilent).length, 0);

  const recoveredAt = BASE_MILLISECONDS + 10 * MINUTE_MILLISECONDS;
  const recoveryFetch = routedFetch();
  const request = await createSignedHeartbeatRequest({ config_version: 'v1', public_incidents: [] }, recoveredAt);
  await handleHeartbeat(request, environment, recoveredAt, recoveryFetch);
  assert.equal(JSON.parse(webhookCalls(recoveryFetch)[0].init.body).content, '관제소 심박 복구 (끊김 09:00 ~ 09:10 KST)');
  assert.equal(database.metaValue('emergency_state'), 'ok');

  const afterRecovery = routedFetch();
  await runScheduled(environment, recoveredAt + MINUTE_MILLISECONDS, afterRecovery);
  assert.equal(webhookCalls(afterRecovery).length, 0);
});
