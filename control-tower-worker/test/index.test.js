import assert from 'node:assert/strict';
import { test } from 'node:test';

import worker from '../src/index.js';
import { FakeD1Database } from '../test_support/fake_d1.js';
import { createEnvironment, createSignedHeartbeatRequest } from '../test_support/fakes.js';

const ORIGIN = 'https://status.suhsaechan.kr';


test('처리 중 예외는 500 JSON (오류 문구 미노출)', async (context) => {
  const errorMock = context.mock.method(console, 'error', () => {});
  const database = new FakeD1Database();
  database.prepare = () => { throw new Error('secret internal detail'); };
  const request = await createSignedHeartbeatRequest({ config_version: 'v1' }, Date.now());
  const response = await worker.fetch(request, createEnvironment(database), {});
  assert.equal(response.status, 500);
  assert.deepEqual(await response.json(), { error: 'internal' });
  assert.equal(errorMock.mock.calls.some((call) => String(call.arguments.join(' ')).includes('secret internal detail')), false);
});
