'use strict';

/**
 * Phase 35 · 前端资源版本看门狗（AppVersion）。
 *
 * 锁定的需求：部署新前端后，**已经打开的页面**要自己切到新版本，
 * 不能要求业务员手动刷新；同时不能打断正在输入的人。
 *
 * 判定信号用的是 index.html 的 ETag（StaticFiles 按文件生成），
 * 测试用假 fetch 返回不同 ETag 来模拟「部署了新版本」。
 */
const test = require('node:test');
const assert = require('node:assert/strict');

const { createEnv } = require('./harness/env');

/**
 * 起一个只加载 app-version.js 的沙箱。
 * @param {object} opts
 * @param {string} opts.etag     服务器当前 ETag
 * @param {boolean} opts.failing 是否模拟请求失败
 */
function setup(opts) {
  const state = {
    etag: opts.etag || '"v1"',
    failing: !!opts.failing,
    calls: [],
  };

  function fakeFetch(url, init) {
    state.calls.push({ url: String(url), method: (init && init.method) || 'GET' });
    if (state.failing) {
      return Promise.resolve({ ok: false, status: 503, headers: { get: () => null } });
    }
    return Promise.resolve({
      ok: true,
      status: 200,
      headers: {
        get(name) {
          const key = String(name).toLowerCase();
          if (key === 'etag') return state.etag;
          if (key === 'last-modified') return 'Fri, 27 Nov 2026 03:05:38 GMT';
          return null;
        },
      },
    });
  }

  const env = createEnv({
    scripts: ['js/app-version.js'],
    idb: false,
    globals: { fetch: fakeFetch, __reloads: 0 },
  });

  // 记录刷新调用，而不是真的跳转
  env.eval('location.reload = function () { __reloads += 1; };');

  return {
    env,
    state,
    reloads: () => env.eval('__reloads'),
    check: () => env.eval('AppVersion.check()'),
    /** 模拟一次轮询间隔到点（间隔 20 分钟，业务要求） */
    async tick(ms = 20 * 60 * 1000) {
      env.clock.advance(ms);
      await env.flush(12);
    },
  };
}

test('建立基线：首次检查只记版本，不刷新页面', async () => {
  const t = setup({ etag: '"v1"' });
  await t.env.flush(12);

  assert.equal(t.env.eval('AppVersion.baseline'), '"v1"');
  assert.equal(t.reloads(), 0);
  assert.ok(t.state.calls.length >= 1, '必须真的请求过 index.html');
  assert.equal(t.state.calls[0].method, 'HEAD', '用 HEAD 只取版本头，不拉整页');
});

test('部署了新版本 → 自动刷新，无需人工操作', async () => {
  const t = setup({ etag: '"v1"' });
  await t.env.flush(12);
  assert.equal(t.reloads(), 0);

  t.state.etag = '"v2"';   // 相当于部署了新前端
  await t.tick();

  assert.equal(t.reloads(), 1, '检测到新版本应当自己刷新');
  assert.equal(t.env.eval('AppVersion.baseline'), '"v2"', '基线要更新，避免刷新循环');
});

test('轮询间隔是 20 分钟：19 分钟内不检查，超过才检查', async () => {
  const t = setup({ etag: '"v1"' });
  await t.env.flush(12);
  const baselineCalls = t.state.calls.length;

  await t.tick(19 * 60 * 1000);
  assert.equal(t.state.calls.length, baselineCalls, '19 分钟内不应该再检查');

  await t.tick(2 * 60 * 1000);
  assert.ok(t.state.calls.length > baselineCalls, '超过 20 分钟必须检查一次');
});

test('版本没变 → 不刷新（不能每个轮询都刷）', async () => {
  const t = setup({ etag: '"v1"' });
  await t.env.flush(12);

  await t.tick();
  await t.tick();
  await t.tick();

  assert.equal(t.reloads(), 0);
});

test('用户正在输入时先不打断，失焦后再刷新', async () => {
  const t = setup({ etag: '"v1"' });
  await t.env.flush(12);

  t.env.eval('document.activeElement = { tagName: "TEXTAREA", isContentEditable: false };');
  t.state.etag = '"v2"';
  await t.tick();

  assert.equal(t.reloads(), 0, '正在输入时不能刷新，否则会丢草稿');
  assert.equal(t.env.eval('AppVersion.pendingReload'), true, '要记下待刷新');

  t.env.eval('document.activeElement = document.body;');
  t.env.eval('document.dispatchEvent({ type: "focusout" });');
  assert.equal(t.reloads(), 1, '输入结束后补上刷新');
});

test('消息输入框里有没发出去的草稿时也不刷新（防止丢掉已写好的回复）', async () => {
  const t = setup({ etag: '"v1"' });
  await t.env.flush(12);

  // 焦点不在输入框，但里面已经有写好的回复
  const box = t.env.dom.document.mount('chatMessageInput', { tag: 'textarea' });
  box.value = 'Okay, wait a moment. Let me check the price for you.';

  t.state.etag = '"v2"';
  await t.tick();
  assert.equal(t.reloads(), 0, '有未发送草稿时不能刷新');
  assert.equal(t.env.eval('AppVersion.pendingReload'), true);

  // 发出去了（输入框清空）→ 下一次检查补上刷新
  box.value = '';
  await t.tick();
  assert.equal(t.reloads(), 1);
});

test('标签页在后台时不等待输入焦点，直接刷新', async () => {
  const t = setup({ etag: '"v1"' });
  await t.env.flush(12);

  t.env.eval('document.hidden = true;');
  t.env.eval('document.activeElement = { tagName: "INPUT", isContentEditable: false };');
  t.state.etag = '"v2"';
  await t.tick();

  assert.equal(t.reloads(), 1);
});

test('请求失败 / 拿不到版本 → 什么都不做（不凭猜测刷新）', async () => {
  const t = setup({ etag: '"v1"', failing: true });
  await t.env.flush(12);

  assert.equal(t.env.eval('AppVersion.baseline'), null, '没拿到版本就不该有基线');
  assert.equal(t.reloads(), 0);

  t.state.failing = false;
  t.state.etag = '"v2"';
  await t.tick();
  assert.equal(t.reloads(), 0, '第一次成功只建基线');

  t.state.etag = '"v3"';
  await t.tick();
  assert.equal(t.reloads(), 1, '有基线之后才比较');
});

test('静态检查：index.html 必须加载 app-version.js', () => {
  const fs = require('node:fs');
  const path = require('node:path');
  const { FRONTEND_DIR } = require('./harness/env');
  const html = fs.readFileSync(path.join(FRONTEND_DIR, 'index.html'), 'utf8');
  const order = [...html.matchAll(/<script src="([^"]+)"/g)].map((m) => m[1].split('?')[0]);
  assert.ok(order.indexOf('js/app-version.js') >= 0, 'index.html 必须引入 app-version.js');
});
