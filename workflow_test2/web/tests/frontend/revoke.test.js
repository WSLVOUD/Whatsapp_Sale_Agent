'use strict';

/**
 * Phase 35 · 撤回消息的返回约定。
 *
 * 锁定的 Bug（生产 6003）：
 *   点「撤回消息」后弹窗报「撤回失败」，但后端其实已经成功：
 *   `{"ok":true,"state":"success","http_status":200,
 *     "response":{"status":"pending","message":"ok"}}`
 *   —— 前端还在读顶层 `result.status`（旧格式），而状态被包在 `response` 里，
 *   于是 `undefined` 落到失败分支，直接把整个 JSON 弹给用户。
 */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const { createEnv, FRONTEND_DIR } = require('./harness/env');

function loadWith(payload) {
  const env = createEnv({
    scripts: ['js/api-client.js', 'js/api.js'],
    dom: false,
    idb: false,
    globals: {
      BASE_URL: 'http://127.0.0.1:6103',
      RECIPIENT: 'sam',
      fetch: () => Promise.resolve({
        ok: true,
        status: 200,
        headers: { get: () => null },
        json: async () => payload,
        text: async () => JSON.stringify(payload),
      }),
    },
  });
  return env;
}

test('后端成功（状态包在 response 里）→ 归一化成可判断的成功', async () => {
  const env = loadWith({
    ok: true, state: 'success', http_status: 200,
    response: { status: 'pending', message: 'ok' },
  });
  const r = await env.eval('deleteMessage("true_x")');

  assert.equal(r.ok, true, '后端 ok:true 必须被识别为成功');
  assert.equal(r.status, 'pending');
  assert.equal(r.message, 'ok');
});

test('后端明确失败（无账号）→ ok:false 且带原因', async () => {
  const env = loadWith({ ok: false, state: 'failed', message: 'no_account' });
  const r = await env.eval('deleteMessage("true_x")');

  assert.equal(r.ok, false);
  assert.equal(r.message, 'no_account');
});

test('Provider 异常（unknown）→ ok:false 且带错误文本', async () => {
  const env = loadWith({ ok: false, state: 'unknown', message: 'Timeout: 30s' });
  const r = await env.eval('deleteMessage("true_x")');

  assert.equal(r.ok, false);
  assert.equal(r.message, 'Timeout: 30s');
});

test('兼容旧形状 {status:"pending"}（没有信封）', async () => {
  const env = loadWith({ status: 'pending', message: 'ok' });
  const r = await env.eval('deleteMessage("true_x")');

  assert.equal(r.ok, true);
  assert.equal(r.status, 'pending');
});

test('静态检查：页面按 result.ok 判断，而不是再猜 status 字段', () => {
  const text = fs.readFileSync(path.join(FRONTEND_DIR, 'js/app.js'), 'utf8');
  assert.ok(text.includes('if (result.ok)'),
    '撤回复用的成功判断必须读归一化后的 ok 字段');
});
