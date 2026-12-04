'use strict';

/**
 * Phase 2 · 跨端口地址与鉴权边界测试。
 *
 * 覆盖：6003→6001 / 6103→6101 端口映射、显式覆盖、未知端口回退、
 *       6003 token 只注入同源请求、未登录时跳转登录页。
 */
const test = require('node:test');
const assert = require('node:assert/strict');

const { createEnv } = require('./harness/env');

function authStorage(user = 'elian.zhu') {
  return {
    auth_token: JSON.stringify({
      token: 'tok-123',
      user,
      expires: Date.now() + 3600 * 1000,
      is_admin: false,
    }),
  };
}

function loadConfig(opts = {}) {
  return createEnv({
    scripts: ['js/api-client.js', 'js/config.js'],
    dom: false,
    idb: false,
    storage: opts.storage || authStorage(),
    location: Object.assign({
      origin: 'http://127.0.0.1:6103',
      port: '6103',
      hostname: '127.0.0.1',
      href: 'http://127.0.0.1:6103/index.html',
      search: '',
    }, opts.location || {}),
    globals: opts.globals || {},
  });
}

test('6103（隔离）映射到 6101', () => {
  const env = loadConfig();
  assert.equal(env.eval('CHAT_API_PORT'), '6101');
  assert.equal(env.eval('CHAT_API_BASE'), 'http://127.0.0.1:6101');
});

test('6003（生产）映射到 6001', () => {
  const env = loadConfig({
    location: { origin: 'http://127.0.0.1:6003', port: '6003' },
  });
  assert.equal(env.eval('CHAT_API_BASE'), 'http://127.0.0.1:6001');
});

test('window.__CHAT_API_PORT__ 可显式覆盖', () => {
  const env = loadConfig({ globals: { __CHAT_API_PORT__: '6201' } });
  assert.equal(env.eval('CHAT_API_BASE'), 'http://127.0.0.1:6201');
});

test('未知端口回退到 6001', () => {
  const env = loadConfig({
    location: { origin: 'http://127.0.0.1:8080', port: '8080' },
  });
  assert.equal(env.eval('CHAT_API_BASE'), 'http://127.0.0.1:6001');
});

test('token 只注入同源请求，不发给跨端口服务', async () => {
  const env = loadConfig();
  const urls = [];
  // 覆盖底层 fetch（config.js 的包装器保存的是加载时的引用）
  env.fetch.setHandler(async (call) => { urls.push(call.url); return { ok: true, status: 200 }; });

  await env.eval("window.fetch('http://127.0.0.1:6103/follower/customer')");
  await env.eval("window.fetch('http://127.0.0.1:6101/db/all_chat?conversation_id=x')");

  assert.match(urls[0], /[?&]token=tok-123/);
  assert.doesNotMatch(urls[1], /token=/, '6001/6101 是另一个服务，不得携带 6003 的 token');
  assert.equal(urls[1], 'http://127.0.0.1:6101/db/all_chat?conversation_id=x');
});

test('未登录时跳转登录页并阻止后续脚本', () => {
  const env = createEnv({
    scripts: [],
    dom: false,
    idb: false,
    storage: {},
    location: { origin: 'http://127.0.0.1:6103', port: '6103', href: 'http://127.0.0.1:6103/index.html' },
  });
  assert.throws(() => {
    const fs = require('node:fs');
    const path = require('node:path');
    const vm = require('node:vm');
    const { FRONTEND_DIR } = require('./harness/env');
    const code = fs.readFileSync(path.join(FRONTEND_DIR, 'js/config.js'), 'utf8');
    vm.runInContext(code, env.context, { filename: 'js/config.js' });
  }, /未登录/);
  assert.equal(env.sandbox.location.href, '/login.html');
  assert.equal(env.storage.getItem('auth_token'), null);
});
