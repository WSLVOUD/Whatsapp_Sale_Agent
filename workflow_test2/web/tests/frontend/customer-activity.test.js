'use strict';

/**
 * Phase 35 · 客户列表「最后聊天时间」回归测试。
 *
 * 锁定的 Bug（生产 6003，客户 Chef Gopi）：
 *   1. 客户卡片上的时间停在打开页面那一刻，和右侧聊天面板的最后一条消息对不上；
 *   2. 最新来消息的客户没有排到列表最上面。
 *
 * 共同根因：列表的卡片时间与排序键都是 `customers[].last_msg_time`（接口快照），
 * 而实时消息（WebSocket new_message）从不回写这个字段。
 *
 * 这里走真实的 WebSocket 消息处理函数 `handleNewMessage`，不是绕过它直接调
 * CustomerActivity，确保「事件 → 列表模型 → 渲染」整条链路都被覆盖。
 */
const test = require('node:test');
const assert = require('node:assert/strict');

const { createEnv } = require('./harness/env');

const SCRIPTS = [
  'js/config.js',
  'js/customer-state.js',
  'js/customer-activity.js',
  'js/utils.js',
  'js/media-viewer.js',
  'js/ws-policy.js',
  'js/message-model.js',
  'js/websocket.js',
  'js/customer-list.js',
];

function createAuth() {
  return JSON.stringify({ token: 'test-token', user: 'sam', expires: Date.now() + 3600 * 1000 });
}

/**
 * 起一个真实的 6003 前端沙箱：真实脚本 + 确定性 DOM / localStorage。
 * 列表初始值与接口返回同构（last_msg_time 为 ISO 字符串）。
 */
function setup(customers) {
  const env = createEnv({
    scripts: SCRIPTS,
    idb: false,
    storage: { auth_token: createAuth() },
    globals: {
      WebSocket: class {
        constructor() {}
        close() {}
        send() {}
        addEventListener() {}
        removeEventListener() {}
      },
      // 消息缓存不是本测试的对象，用最小替身避免依赖 IndexedDB
      ChatDB: { saveMessage: () => Promise.resolve() },
      unreadMessages: {},
      currentState: 0,
    },
  });

  env.dom.document.mount('customerList');
  env.dom.document.mount('currentStateLabel');
  // handleNewMessage 用它判断「是否正在查看该客户的聊天」，真实页面里一定存在
  env.dom.document.mount('chatHistoryMessages');
  env.eval(`customers = ${JSON.stringify(customers)};`);
  env.eval('renderCustomerList();');

  return env;
}

/** 列表当前渲染顺序（DOM 顺序 = 业务员看到的顺序）。 */
function renderedOrder(env) {
  return Array.from(env.eval(`
    [...document.getElementById('customerList').querySelectorAll('.customer-item')]
      .map(function (el) { return el.dataset.phone; })
  `));
}

/** 某客户卡片上「最后聊天时间」的完整 tooltip 文本（含年月日时分）。 */
function cardLastMsgTitle(env, phone) {
  const html = env.eval(`
    (function () {
      var el = [...document.getElementById('customerList').querySelectorAll('.customer-item')]
        .filter(function (x) { return x.dataset.phone === ${JSON.stringify(phone)}; })[0];
      return el ? el.innerHTML : '';
    })()
  `);
  const m = /最后一次聊天时间：([^"]*)"/.exec(String(html));
  return m ? m[1] : '';
}

const BASE_CUSTOMERS = [
  { phone_number: 'A', pushname: 'Karam', last_msg_time: '2026-11-10T19:23:42', is_pinned: 1 },
  { phone_number: 'B', pushname: 'MIKE', last_msg_time: '2026-11-27T10:25:00', is_pinned: 0 },
  { phone_number: 'C', pushname: 'Chef Gopi', last_msg_time: '2026-11-27T09:58:29', is_pinned: 0 },
];

test('新消息 → 卡片时间推进，且该客户排到列表最上面（置顶客户仍在最前）', () => {
  const env = setup(BASE_CUSTOMERS);
  assert.deepEqual(renderedOrder(env), ['A', 'B', 'C'], '初始顺序按最后聊天时间倒序，置顶优先');

  env.eval(`handleNewMessage({
    phone: 'C', role: 'user', chat: 'Can u send me the brochure',
    time: '2026-11-27T10:54:20', msg_id: 'm-c-1'
  });`);

  assert.equal(
    env.eval(`customers.find(function (c) { return c.phone_number === 'C'; }).last_msg_time`),
    '2026-11-27T10:54:20',
    '列表模型里该客户的最后聊天时间必须被实时消息推进'
  );
  assert.deepEqual(renderedOrder(env), ['A', 'C', 'B'], '最新聊天的客户排到置顶客户之后的第一个');
  assert.equal(cardLastMsgTitle(env, 'C'), '2026-11-27 10:54', '卡片显示的时间要和聊天面板一致');
});

test('正在查看该客户时，卡片时间同样推进（原 Bug 就是在打开该客户时发生的）', () => {
  const env = setup(BASE_CUSTOMERS);
  env.eval(`selectedCustomer = customers.find(function (c) { return c.phone_number === 'C'; });`);

  env.eval(`handleNewMessage({
    phone: 'C', role: 'user', chat: '75inch?',
    time: '2026-11-27T10:54:20', msg_id: 'm-c-2'
  });`);

  assert.equal(cardLastMsgTitle(env, 'C'), '2026-11-27 10:54');
  assert.deepEqual(renderedOrder(env), ['A', 'C', 'B']);
});

test('乱序/重复推送不回退时间，也不打乱顺序', () => {
  const env = setup(BASE_CUSTOMERS);
  env.eval(`handleNewMessage({ phone: 'C', role: 'user', chat: 'x', time: '2026-11-27T10:54:20' });`);
  env.eval(`handleNewMessage({ phone: 'C', role: 'user', chat: 'x', time: '2026-11-27T10:50:00' });`);
  env.eval(`handleNewMessage({ phone: 'C', role: 'user', chat: 'x', time: '2026-11-27T10:54:20' });`);

  assert.equal(
    env.eval(`customers.find(function (c) { return c.phone_number === 'C'; }).last_msg_time`),
    '2026-11-27T10:54:20'
  );
  assert.deepEqual(renderedOrder(env), ['A', 'C', 'B']);
});

test('不在当前列表的号码不新建条目（别的状态标签的客户）', () => {
  const env = setup(BASE_CUSTOMERS);
  const changed = env.eval(`CustomerActivity.applyIncoming('Z', '2026-11-27T12:00:00')`);
  assert.equal(changed, false);
  assert.equal(env.eval('customers.length'), 3);
  assert.deepEqual(renderedOrder(env), ['A', 'B', 'C']);
});

test('置顶客户始终排在最前，新消息只影响其余客户之间的顺序', () => {
  const env = setup(BASE_CUSTOMERS);
  env.eval(`handleNewMessage({ phone: 'B', role: 'user', chat: 'hi', time: '2026-11-27T11:00:00' });`);
  assert.deepEqual(renderedOrder(env), ['A', 'B', 'C'], '置顶的 A 不能被普通客户的新消息挤下去');
});

test('静态检查：index.html 必须加载 customer-activity.js，且先于 websocket.js', () => {
  // 少了这个 <script>，websocket.js 里的回写就静默降级成 no-op，
  // 卡片时间/置顶会退回老行为——必须由测试兜住。
  const fs = require('node:fs');
  const path = require('node:path');
  const { FRONTEND_DIR } = require('./harness/env');
  const html = fs.readFileSync(path.join(FRONTEND_DIR, 'index.html'), 'utf8');
  const order = [...html.matchAll(/<script src="([^"]+)"/g)].map((m) => m[1].split('?')[0]);

  const at = order.indexOf('js/customer-activity.js');
  assert.ok(at >= 0, 'index.html 必须引入 customer-activity.js');
  const wsAt = order.indexOf('js/websocket.js');
  assert.ok(wsAt >= 0, 'index.html 必须引入 websocket.js');
  assert.ok(at < wsAt, 'customer-activity.js 必须先于 websocket.js 加载');
});

test('断线重连后静默重拉客户列表（补齐断线期间漏掉的推送）', async () => {
  const factories = [];
  class FakeWebSocket {
    static OPEN = 1;
    static CONNECTING = 0;
    static CLOSED = 3;
    static CLOSING = 2;
    constructor(url) {
      this.url = url;
      this.readyState = FakeWebSocket.CONNECTING;
      this.onopen = null;
      this.onmessage = null;
      this.onclose = null;
      this.onerror = null;
      factories.push(this);
    }
    close() {}
    send() {}
  }

  const loadCalls = [];
  const env = createEnv({
    scripts: ['js/config.js', 'js/customer-state.js', 'js/customer-activity.js',
      'js/utils.js', 'js/ws-policy.js', 'js/message-model.js', 'js/websocket.js'],
    idb: false,
    storage: { auth_token: createAuth() },
    globals: {
      WebSocket: FakeWebSocket,
      ChatDB: { saveMessage: () => Promise.resolve() },
      unreadMessages: {},
      currentState: 0,
      loadCustomers: (state, options) => {
        loadCalls.push({ state, options });
        return Promise.resolve();
      },
    },
  });

  env.eval('connectWebSocket();');
  const first = factories[factories.length - 1];
  first.readyState = FakeWebSocket.OPEN;
  first.onopen();
  assert.equal(loadCalls.length, 0, '首次连接不重复拉列表（页面刚加载过）');

  env.eval('connectWebSocket();');   // 模拟断线后重连
  const second = factories[factories.length - 1];
  second.readyState = FakeWebSocket.OPEN;
  second.onopen();

  assert.equal(loadCalls.length, 1, '重连后要对一次列表，补齐断线期间漏掉的推送');
  assert.equal(loadCalls[0].state, 0);
  assert.equal(loadCalls[0].options && loadCalls[0].options.silent, true,
    '后台补拉要静默：失败不弹窗、不清空列表');
});
