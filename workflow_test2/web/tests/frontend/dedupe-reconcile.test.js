'use strict';

/**
 * Phase 35 · 聊天区按「消息身份」对账（client_id / msg_id）。
 *
 * 背景：同一条消息会被三条路径各画一次 ——
 *   ① notify_sent 即时推送（带 client_id）
 *   ② UltraMsg 回显（带 client_id + 真实 msg_id）
 *   ③ cursor / 历史拉取（带真实 msg_id）
 * 服务端现在给每次发送生成稳定 client_id，所以前端只做精确身份合并，
 * **不再用「同内容 + 时间窗」猜**（那会误合并连发的两条 "ok"，也会漏掉迟到回显）。
 */
const test = require('node:test');
const assert = require('node:assert/strict');

const { createEnv } = require('./harness/env');

function setup() {
  const auth = JSON.stringify({ token: 't0k', user: 'sam', expires: Date.now() + 3600 * 1000 });
  const env = createEnv({
    scripts: [
      'js/config.js', 'js/customer-state.js', 'js/utils.js', 'js/media-viewer.js',
      'js/ws-policy.js', 'js/message-model.js', 'js/websocket.js',
    ],
    idb: false,
    storage: { auth_token: auth },
    globals: {
      WebSocket: class {
        constructor() {}
        close() {}
        send() {}
        addEventListener() {}
        removeEventListener() {}
      },
      ChatDB: { saveMessage: () => Promise.resolve() },
      unreadMessages: {},
      currentState: 0,
      MutationObserver: class {
        observe() {}
        disconnect() {}
      },
      renderCustomerList: function () {},
      updateTabUnreadBadges: function () {},
      saveUnread: function () {},
      moveCustomerToTop: function () {},
      loadCustomerProfile: function () {},
    },
  });
  env.dom.document.mount('chatHistoryMessages');
  return env;
}

function addRow(env, opts) {
  env.eval(`
    (function () {
      var r = document.createElement('div');
      r.className = 'chat-bubble-row ${opts.side === 'user' ? 'received' : 'sent'}';
      r.dataset.role = ${JSON.stringify(opts.side === 'user' ? 'user' : 'ai')};
      r.dataset.chatText = ${JSON.stringify(opts.text || '')};
      r.dataset.msgId = ${JSON.stringify(opts.msgId || '')};
      r.dataset.msgIdReal = ${JSON.stringify(opts.msgId ? '1' : '')};
      r.dataset.clientId = ${JSON.stringify(opts.clientId || '')};
      r.dataset.ts = String(${Number(opts.ts || Date.now())});
      r.dataset.filename = ${JSON.stringify(opts.filename || '')};
      document.getElementById('chatHistoryMessages').appendChild(r);
    })();
  `);
}

function rows(env) {
  return env.eval(`document.querySelectorAll('#chatHistoryMessages .chat-bubble-row').length`);
}

function firstRow(env) {
  return e => e;
}

test('同一 client_id：先到的无 msg_id 行 + 后到的回显行 → 1 条，保留 msg_id', () => {
  const e = setup();
  addRow(e, { side: 'ai', text: 'hello', clientId: 'unified_text:abc#1' });
  addRow(e, { side: 'ai', text: 'hello', clientId: 'unified_text:abc#1', msgId: 'true_x' });

  e.eval('reconcileChatRows()');

  assert.equal(rows(e), 1);
  assert.equal(
    e.eval(`document.querySelector('#chatHistoryMessages .chat-bubble-row').dataset.msgId`),
    'true_x');
});

test('同一 client_id 被画了 3 次（1 条只有 client_id + 2 条同 msg_id）→ 1 条', () => {
  const e = setup();
  const url = 'http://81.70.25.72:8080/video/fdb8fe\n docker启动.txt';
  addRow(e, { side: 'ai', text: url, clientId: 'media_file:1', filename: '' });
  addRow(e, { side: 'ai', text: url, clientId: 'media_file:1', msgId: 'true_m', filename: 'docker启动.txt' });
  addRow(e, { side: 'ai', text: url, clientId: 'media_file:1', msgId: 'true_m', filename: 'docker启动.txt' });

  e.eval('reconcileChatRows()');

  assert.equal(rows(e), 1);
  assert.equal(
    e.eval(`document.querySelector('#chatHistoryMessages .chat-bubble-row').dataset.filename`),
    'docker启动.txt');
});

test('不同 client_id、内容完全一样 → 都保留（连发两条一样的话）', () => {
  const e = setup();
  addRow(e, { side: 'ai', text: '1', clientId: 'unified_text:a#1' });
  addRow(e, { side: 'ai', text: '1', clientId: 'unified_text:b#1' });

  e.eval('reconcileChatRows()');
  assert.equal(rows(e), 2);
});

test('不再按内容猜测：无 id 行 + 有 id 行、同内容同时间 → 仍保留两条', () => {
  const e = setup();
  const now = Date.now();
  addRow(e, { side: 'ai', text: 'same text', ts: now });
  addRow(e, { side: 'ai', text: 'same text', msgId: 'true_y', ts: now + 500 });

  e.eval('reconcileChatRows()');
  assert.equal(rows(e), 2, '没有共同 id 就不能证明是同一条（旧的时间窗启发式已删除）');
});

test('同一个真实 msg_id 画了两次 → 1 条', () => {
  const e = setup();
  addRow(e, { side: 'ai', text: 'hello', msgId: 'true_x' });
  addRow(e, { side: 'ai', text: 'hello', msgId: 'true_x' });

  e.eval('reconcileChatRows()');
  assert.equal(rows(e), 1);
});

test('两条都没有任何 id → 不能合并', () => {
  const e = setup();
  addRow(e, { side: 'ai', text: '好的' });
  addRow(e, { side: 'ai', text: '好的' });

  e.eval('reconcileChatRows()');
  assert.equal(rows(e), 2);
});

test('手动上传文件的三路重复（本地乐观行 + 两次推送 + cursor 行）→ 1 条', () => {
  const e = setup();
  const url = 'http://81.70.25.72:8080/video/0802fe35887b.pdf';
  const cid = 'media:1795759558918737ed6350db1';

  // ① 前端本地先画的那条：带 client_id（后端返回的），没有 WhatsApp msg_id
  addRow(e, { side: 'ai', text: url, clientId: cid, filename: 'CT00000233_33215.pdf' });
  // ② 服务端媒体广播（同一 client_id）
  addRow(e, { side: 'ai', text: url, clientId: cid, filename: 'CT00000233_33215.pdf' });
  // ③ cursor 补拉（client_id + 真实 msg_id）
  addRow(e, {
    side: 'ai', text: url, clientId: cid,
    msgId: 'true_151875093532875@lid_3EB0F9E20C13AD7',
    filename: 'CT00000233_33215.pdf',
  });

  e.eval('reconcileChatRows()');

  assert.equal(rows(e), 1);
  assert.equal(
    e.eval(`document.querySelector('#chatHistoryMessages .chat-bubble-row').dataset.msgId`),
    'true_151875093532875@lid_3EB0F9E20C13AD7');
});

// ===== 真实追加链路：handleNewMessage =====

const PHONE = '8618040853527@c.us';

test('实时链路：先推「有 client_id 无 msg_id」，再推「同 client_id + 真实 msg_id」→ 1 条', () => {
  const e = setup();
  e.eval(`selectedCustomer = { phone_number: ${JSON.stringify(PHONE)} };`);

  e.eval(`handleNewMessage({
    phone: ${JSON.stringify(PHONE)}, role: 'Sam', chat: 'No problem, Sam',
    time: '2026-11-27T13:37:11', msg_id: '', client_id: 'unified_text:abc#1'
  });`);
  assert.equal(rows(e), 1);

  e.eval(`handleNewMessage({
    phone: ${JSON.stringify(PHONE)}, role: 'Sam', chat: 'No problem, Sam',
    time: '2026-11-27T13:37:11', msg_id: 'true_echo', client_id: 'unified_text:abc#1'
  });`);

  assert.equal(rows(e), 1, 'client_id 相同就是同一条，不能再画');
  assert.equal(
    e.eval(`document.querySelector('#chatHistoryMessages .chat-bubble-row').dataset.msgId`),
    'true_echo', '把真实 msg_id 补到同一条上');
});

test('实时链路：没有 client_id 的两条不同消息都保留', () => {
  const e = setup();
  e.eval(`selectedCustomer = { phone_number: ${JSON.stringify(PHONE)} };`);

  e.eval(`handleNewMessage({
    phone: ${JSON.stringify(PHONE)}, role: 'user', chat: '1',
    time: '2026-11-27T13:40:00', msg_id: 'true_c1'
  });`);
  e.eval(`handleNewMessage({
    phone: ${JSON.stringify(PHONE)}, role: 'user', chat: '1',
    time: '2026-11-27T13:40:20', msg_id: 'true_c2'
  });`);

  assert.equal(rows(e), 2);
});
