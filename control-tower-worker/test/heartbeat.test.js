import assert from 'node:assert/strict';
import { beforeEach, test } from 'node:test';

import { handleHeartbeat } from '../src/heartbeat.js';
import { FakeD1Database } from '../test_support/fake_d1.js';
import {
  BASE_MILLISECONDS, HEARTBEAT_URL, createEnvironment, createFakeFetch, createSignedHeartbeatRequest, webhookCalls,
} from '../test_support/fakes.js';

const MINUTE_MILLISECONDS = 60 * 1000;
const SNAPSHOT = {
  alert: { failures_to_down: 3, slow_milliseconds: 5000 },
  projects: [{ id: 'elum', name: '이룸' }],
  services: [],
  maintenance: [],
};
const INCIDENTS = [{ service_id: 'elum-api', started_at: '2026-11-04T08:00:00+09:00' }];

let database;
let environment;

beforeEach((context) => {
  database = new FakeD1Database();
  environment = createEnvironment(database);
  context.mock.method(console, 'warn', () => {});
  context.mock.method(console, 'log', () => {});
});

function heartbeatBody(overrides = {}) {
  return { sent_at: '2026-11-04T09:00:00+09:00', config_version: 'v1', public_incidents: [], ...overrides };
}

async function sendHeartbeat(body, nowMilliseconds = BASE_MILLISECONDS, fakeFetch = createFakeFetch(() => new Response(null, { status: 204 }))) {
  const request = await createSignedHeartbeatRequest(body, nowMilliseconds);
  const response = await handleHeartbeat(request, environment, nowMilliseconds, fakeFetch);
  return { status: response.status, body: await response.json(), fakeFetch };
}

test('서명이 없거나 틀리면 401이고 아무것도 기록하지 않는다', async () => {
  const unsigned = new Request(HEARTBEAT_URL, { method: 'POST', body: JSON.stringify(heartbeatBody()) });
  const response = await handleHeartbeat(unsigned, environment, BASE_MILLISECONDS, createFakeFetch(() => null));
  assert.equal(response.status, 401);
  assert.deepEqual(await response.json(), { error: 'unauthorized' });

  const stale = await createSignedHeartbeatRequest(heartbeatBody(), BASE_MILLISECONDS - 301 * 1000);
  const staleResponse = await handleHeartbeat(stale, environment, BASE_MILLISECONDS, createFakeFetch(() => null));
  assert.equal(staleResponse.status, 401);
  assert.equal(database.metaValue('last_heartbeat_at'), null);
});


test('비상 down 상태면 복구 웹훅을 1회만 보내고 ok로 바꾼다', async () => {
  database.setMetaValue('emergency_state', 'down');
  database.setMetaValue('emergency_since', '2026-11-03T23:57:00.000Z');
  database.setMetaValue('config_version', 'v1');

  const recoveredAt = BASE_MILLISECONDS + 5 * MINUTE_MILLISECONDS;
  const first = await sendHeartbeat(heartbeatBody(), recoveredAt);
  const sent = webhookCalls(first.fakeFetch);
  assert.equal(sent.length, 1);
  assert.equal(sent[0].init.method, 'POST');
  assert.deepEqual(JSON.parse(sent[0].init.body), {
    content: '관제소 심박 복구 (끊김 08:57 ~ 09:05 KST)', allowed_mentions: { parse: [] },
  });
  assert.equal(database.metaValue('emergency_state'), 'ok');

  const second = await sendHeartbeat(heartbeatBody(), recoveredAt + MINUTE_MILLISECONDS);
  assert.equal(webhookCalls(second.fakeFetch).length, 0);
});


// 프로젝트 썸네일 심박 (base64 문자만 들어 있으면 내용은 임의 문자열로 충분)
const ICON_BASE64 = 'UklGRg==';
