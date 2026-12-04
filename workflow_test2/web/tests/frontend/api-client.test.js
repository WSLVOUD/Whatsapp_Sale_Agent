'use strict';

/**
 * Phase 2 · API 请求基础设施测试。
 *
 * 覆盖：默认/自定义超时、外部 AbortSignal 取消、超时与外部信号组合、
 *       定时器清理、URL 前缀拼接、错误分类。
 */
const test = require('node:test');
const assert = require('node:assert/strict');

const { createEnv } = require('./harness/env');

function abortError() {
  const err = new Error('The operation was aborted');
  err.name = 'AbortError';
  return err;
}

/** 一个直到 signal.abort() 才结束的 fetch 替身。 */
function hangingFetch(seen) {
  return (url, init) => new Promise((resolve, reject) => {
    seen.push({ url, signal: init && init.signal });
    const signal = init && init.signal;
    if (signal) {
      if (signal.aborted) return reject(abortError());
      signal.addEventListener('abort', () => reject(abortError()), { once: true });
    }
  });
}

function envWithHangingFetch(globals) {
  const env = createEnv({
    scripts: ['js/api-client.js'],
    dom: false,
    idb: false,
    globals: Object.assign({ BASE_URL: 'http://127.0.0.1:6103' }, globals || {}),
  });
  const seen = [];
  env.sandbox.fetch = hangingFetch(seen);
  env.seen = seen;
  return env;
}

test('默认 30 秒超时会中止请求并抛出可分类的超时错误', async () => {
  const env = envWithHangingFetch();
  const p = env.sandbox.apiFetch('/slow');
  assert.equal(env.seen.length, 1);
  const caught = p.catch((e) => e);
  env.clock.advance(29999);
  await env.flush();
  env.clock.advance(1);
  const err = await caught;
  assert.equal(err.code, 'TIMEOUT');
  assert.equal(err.name, 'TimeoutError');
  assert.match(err.message, /30000ms/);
});

test('自定义 timeout 生效', async () => {
  const env = envWithHangingFetch();
  const caught = env.sandbox.apiFetch('/x', { timeout: 500 }).catch((e) => e);
  env.clock.advance(499);
  await env.flush();
  assert.equal(env.seen.length, 1);
  env.clock.advance(1);
  const err = await caught;
  assert.equal(err.code, 'TIMEOUT');
});

test('外部 AbortSignal 可以主动取消请求', async () => {
  const env = envWithHangingFetch();
  const ctrl = new AbortController();
  const caught = env.sandbox.apiFetch('/x', { signal: ctrl.signal }).catch((e) => e);
  ctrl.abort();
  const err = await caught;
  assert.equal(err.name, 'AbortError');
  assert.notEqual(err.code, 'TIMEOUT');
  // 取消后不应残留内部定时器
  assert.equal(env.clock.pendingCount(), 0);
});

test('外部 signal 与内部超时组合：超时仍然生效', async () => {
  const env = envWithHangingFetch();
  const ctrl = new AbortController(); // 永不 abort
  const caught = env.sandbox.apiFetch('/x', { signal: ctrl.signal, timeout: 1000 }).catch((e) => e);
  env.clock.advance(1000);
  const err = await caught;
  assert.equal(err.code, 'TIMEOUT', '内部超时必须仍然触发，不能被外部 signal 覆盖');
});

test('请求成功后清理所有定时器（无泄漏）', async () => {
  const env = createEnv({ scripts: ['js/api-client.js'], dom: false, idb: false });
  env.sandbox.fetch = async () => ({ ok: true, status: 200 });
  const res = await env.sandbox.apiFetch('/ok');
  assert.equal(res.status, 200);
  assert.equal(env.clock.pendingCount(), 0, '成功路径必须 clearTimeout');
});

test('请求失败后同样清理定时器', async () => {
  const env = createEnv({ scripts: ['js/api-client.js'], dom: false, idb: false });
  env.sandbox.fetch = async () => { throw new TypeError('Failed to fetch'); };
  await assert.rejects(() => env.sandbox.apiFetch('/boom'), /Failed to fetch/);
  assert.equal(env.clock.pendingCount(), 0);
});

test('相对路径拼接 BASE_URL，绝对地址保持不变', async () => {
  const env = createEnv({
    scripts: ['js/api-client.js'], dom: false, idb: false,
    globals: { BASE_URL: 'http://127.0.0.1:6103' },
  });
  const urls = [];
  env.sandbox.fetch = async (url) => { urls.push(url); return { ok: true, status: 200 }; };
  await env.sandbox.apiFetch('/a');
  await env.sandbox.apiFetch('b');
  await env.sandbox.apiFetch('http://127.0.0.1:6101/db/x');
  assert.deepEqual(urls, [
    'http://127.0.0.1:6103/a',
    'http://127.0.0.1:6103/b',
    'http://127.0.0.1:6101/db/x',
  ]);
});

test('timeout<=0 或非数字表示不设超时', async () => {
  const env = envWithHangingFetch();
  const ctrl = new AbortController();
  env.sandbox.apiFetch('/x', { timeout: 0, signal: ctrl.signal }).catch(() => {});
  assert.equal(env.clock.pendingCount(), 0, 'timeout=0 不应注册定时器');
  ctrl.abort();
});

test('describeApiError 对错误分类', async () => {
  const env = createEnv({ scripts: ['js/api-client.js'], dom: false, idb: false });
  const classify = env.sandbox.describeApiError;
  assert.equal(typeof classify, 'function');

  const timeout = new Error('timeout');
  timeout.code = 'TIMEOUT';
  assert.equal(classify(timeout), 'timeout');

  const abort = new Error('x');
  abort.name = 'AbortError';
  assert.equal(classify(abort), 'canceled');

  assert.equal(classify(new TypeError('Failed to fetch')), 'network');

  const http = new Error('HTTP 500');
  http.status = 500;
  assert.equal(classify(http), 'http');

  const auth = new Error('HTTP 403');
  auth.status = 403;
  assert.equal(classify(auth), 'auth');

  const parse = new SyntaxError('bad json');
  assert.equal(classify(parse), 'parse');

  assert.equal(classify(null), 'unknown');
});
