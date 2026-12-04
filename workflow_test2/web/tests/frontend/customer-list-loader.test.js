'use strict';

/**
 * Phase 36 · 客户列表「缓存优先」加载。
 *
 * 生产现象：从默认的「跟进客户」切到其它标签，要等好几秒列表才换。
 * 根因：页面初始化 `preloadAllStateMaps()` 已经把各状态列表取回来了，
 * 但 `switchTab()` 仍然重新请求 `/follower/customer` 并且**等响应回来才渲染**。
 * 这条链路一旦网络慢/服务忙，切换就是「点一下等几秒」。
 *
 * 本测试锁定修复后的契约：
 *  1. 有缓存时，调用同步渲染（不等网络）；
 *  2. 后台响应数据没变 → 不重复重绘（不闪屏）；
 *  3. 响应回来时已切到别的标签 → 只更新缓存，不覆盖当前列表；
 *  4. 请求失败且有缓存 → 保留列表、不清空；
 *  5. 不传 useCache 的调用保持旧行为（以服务端为准）。
 */
const test = require('node:test');
const assert = require('node:assert/strict');

const { createEnv } = require('./harness/env');

function setup(opts = {}) {
  const calls = { renders: 0, details: 0, badges: 0, unread: 0, phoneMap: 0 };
  const pending = [];
  const fetchCalls = [];

  const env = createEnv({
    scripts: ['js/customer-state.js', 'js/customer-list-loader.js'],
    dom: false,
    idb: false,
    globals: {
      currentState: opts.currentState || 0,
      aiGeneratedText: '',
      generatedImageUrl: '',
      RECIPIENT: 'ethan.dai',
      globalCustomersCache: opts.cache || {},
      updatePhoneStateMap: () => { calls.phoneMap += 1; },
      renderCustomerList: () => { calls.renders += 1; },
      updateCountBadge: () => { calls.badges += 1; },
      updateTabUnreadBadges: () => { calls.unread += 1; },
      renderDetailPanel: () => { calls.details += 1; },
      saveCurrentScriptState: () => {},
      fetchCustomersFromServer: (state) => {
        fetchCalls.push(state);
        return new Promise((resolve, reject) => pending.push({ state, resolve, reject }));
      },
    },
  });

  return { env, calls, pending, fetchCalls };
}

const A = { phone_number: '861@c.us', state_follow: 1, last_msg_time: '2026-11-30 10:00' };
const B = { phone_number: '862@c.us', state_follow: 1, last_msg_time: '2026-11-30 09:00' };

test('有缓存：先同步渲染，不等网络', async () => {
  const s = setup({ cache: { 1: [A, B] }, currentState: 1 });
  const p = s.env.eval(`loadCustomers(1, { useCache: true })`);

  // 还没 resolve 任何 fetch，列表已经换好
  assert.equal(s.calls.renders, 1, '缓存存在时必须先渲染一次');
  assert.equal(s.env.sandbox.customers.length, 2);
  assert.equal(s.fetchCalls[0], 1, '缓存渲染后仍要后台校准');

  s.pending[0].resolve([A, B]);
  await p;
  assert.equal(s.calls.renders, 1, '数据没变不能重复重绘（会闪屏）');
});

test('无缓存：仍等网络返回后渲染一次', async () => {
  const s = setup({ currentState: 1 });
  const p = s.env.eval(`loadCustomers(1, { useCache: true })`);

  assert.equal(s.calls.renders, 0, '没有缓存时不能凭空渲染');
  s.pending[0].resolve([A]);
  await p;
  assert.equal(s.calls.renders, 1);
  assert.equal(s.env.sandbox.customers.length, 1);
});

test('响应回来时已切到别的标签：只更新缓存，不覆盖当前列表', async () => {
  const s = setup({ cache: { 1: [A] }, currentState: 1 });
  const p = s.env.eval(`loadCustomers(1, { useCache: true })`);
  assert.equal(s.calls.renders, 1);

  // 用户等不及，已经切到 state=2
  s.env.sandbox.currentState = 2;

  const fresh = [A, B];
  s.pending[0].resolve(fresh);
  await p;

  assert.equal(s.calls.renders, 1, '过期响应不能再渲染一次');
  assert.equal(s.env.sandbox.globalCustomersCache[1], fresh,
    '过期响应仍要写回该标签的缓存，下次切换才不是旧数据');
});

test('请求失败但有缓存：保留列表，不清空', async () => {
  const s = setup({ cache: { 1: [A] }, currentState: 1 });
  const p = s.env.eval(`loadCustomers(1, { useCache: true })`);
  assert.equal(s.calls.renders, 1);

  s.pending[0].reject(new Error('HTTP 500'));
  await p;

  assert.equal(s.env.sandbox.customers.length, 1, '失败不能把已显示的列表清空');
  assert.equal(s.calls.renders, 1, '失败不能再渲染空列表');
});

test('列表指纹包含 AI 徽标字段：agent_mode 变化必须重绘', () => {
  const s = setup();
  const sig = s.env.sandbox.customerListSignature;
  const turing = { phone_number: '861@c.us', state_follow: 1,
                   last_msg_time: '2026-11-30 10:00', agent_mode: 'turing',
                   ai_state: 1, followup_state: 0 };
  const activation = Object.assign({}, turing, { agent_mode: 'activation',
                                                 followup_state: 1 });
  assert.notEqual(sig([turing]), sig([activation]),
    'agent_mode 变化必须在指纹里，否则后台校准不会重绘，徽标停在旧值');
});

test('缓存是旧 agent_mode、服务端是 activation：后台校准要重绘', async () => {
  const stale = Object.assign({}, A, { agent_mode: 'turing', ai_state: 1,
                                       followup_state: 0 });
  const s = setup({ cache: { 1: [stale] }, currentState: 1 });
  const p = s.env.eval(`loadCustomers(1, { useCache: true })`);
  assert.equal(s.calls.renders, 1, '先渲染缓存');

  const fresh = Object.assign({}, A, { agent_mode: 'activation', ai_state: 1,
                                       followup_state: 1 });
  s.pending[0].resolve([fresh]);
  await p;

  assert.equal(s.calls.renders, 2, 'agent_mode 变了必须重绘，徽标才会变成激活客户AI');
  assert.equal(s.env.sandbox.customers[0].agent_mode, 'activation');
});

test('不带 useCache 的调用保持旧行为：先等网络', async () => {
  const s = setup({ cache: { 1: [A] }, currentState: 1 });
  const p = s.env.eval(`loadCustomers(1)`);

  assert.equal(s.calls.renders, 0, '状态变更等刷新必须等真实数据，不用缓存顶替');

  const fresh = [A, B];
  s.pending[0].resolve(fresh);
  await p;
  assert.equal(s.calls.renders, 1);
  assert.equal(s.env.sandbox.customers.length, 2);
});
