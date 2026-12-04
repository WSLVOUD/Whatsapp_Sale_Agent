'use strict';

/**
 * Phase 35 · 文件「只发一个却渲染多次」：缓存/拉取路径丢失消息身份。
 *
 * 生产实证（2026-11-27 14:16，客户 kkkk）：
 *   - 库里只有两行文件记录（64108 / 64109），WhatsApp 也只收到两个文件；
 *   - 页面同一条文件出现 2~3 个气泡，刷新后消失；
 *   - 64108 被 UltraMsg 回显补上了真实 msgid，64109 没有（同 30 秒窗口内
 *     第二个文件的回显被第一个文件的行抢走，见 6001 入库侧回归测试）。
 *
 * 三条读取路径（本地乐观 / WS 推送 / cursor / 全量拉取）各自用不同主键写
 * IndexedDB，而 ChatDB.normalizeMessage 又把唯一稳定的 client_id 丢掉：
 * 任何一次「从缓存整页重绘」都会把同一条消息画成多条。
 */

const test = require('node:test');
const assert = require('node:assert/strict');

const { createEnv } = require('./harness/env');

const PHONE = '8618040853527@c.us';
const RECIP = 'sam';
const CONV = PHONE + '+' + RECIP;
const URL1 = 'http://81.70.25.72:8080/video/bf0a35ea87cd4006871cc8d0a8866307.txt';
const CID1 = 'media:17957601603577554894e376908';

function setup(scripts) {
  const auth = JSON.stringify({ token: 't0k', user: RECIP, expires: Date.now() + 3600 * 1000 });
  const env = createEnv({
    scripts: scripts,
    storage: { auth_token: auth },
    globals: {
      WebSocket: class { constructor() {} close() {} send() {} addEventListener() {} removeEventListener() {} },
      ChatDB: undefined,
      MutationObserver: class { observe() {} disconnect() {} },
      renderCustomerList: () => {},
      updateTabUnreadBadges: () => {},
      saveUnread: () => {},
      moveCustomerToTop: () => {},
      loadCustomerProfile: () => {},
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
      r.dataset.filename = ${JSON.stringify(opts.filename || '')};
      r.dataset.local = ${JSON.stringify(opts.local ? '1' : '')};
      r.dataset.ts = String(Date.now());
      document.getElementById('chatHistoryMessages').appendChild(r);
    })();
  `);
}

function rowCount(env) {
  return env.eval(`document.querySelectorAll('#chatHistoryMessages .chat-bubble-row').length`);
}

test('ChatDB 必须持久化 client_id / local（否则缓存重绘后无法精确合并）', async () => {
  const env = setup(['js/config.js', 'js/task-registry.js', 'js/chatdb.js']);
  const ChatDB = env.eval('ChatDB');
  await env.eval(`ChatDB.saveMessage({
    id: 'local_${CID1}', conversation_id: ${JSON.stringify(CONV)},
    phone_number: ${JSON.stringify(PHONE)}, chat: ${JSON.stringify(URL1)},
    role: 'agent', time: '2026-11-27T14:16:01', timestamp: ${Date.now()},
    msg_id: '', client_id: ${JSON.stringify(CID1)}, local: true, filename: '常用命令.txt'
  })`);
  const rows = await ChatDB.getAllMessages(CONV);
  assert.equal(rows.length, 1);
  assert.equal(rows[0].client_id, CID1, 'client_id 是跨路径唯一身份，不能在写缓存时丢掉');
  assert.equal(rows[0].local, true, '本地乐观标记也要保留，合并策略依赖它');
});

test('同一条归档行在 cursor / 全量拉取里必须得到同一个主键', () => {
  const env = setup(['js/message-model.js']);
  const key = env.eval(`MessageModel.archiveKey({ id: 64109, msgid: null })`);
  assert.equal(key, 'srv-64109', '没有真实 msgid 时统一用 srv-<行id>');
  const real = env.eval(`MessageModel.archiveKey({ id: 64108, msgid: 'true_x' })`);
  assert.equal(real, 'true_x', '有真实 msgid 时仍然以它为准');
});

test('服务端多路重复（本地乐观 + 推送 + cursor + 拉取）→ 合并为 1 条', async () => {
  const env = setup([
    'js/config.js', 'js/customer-state.js', 'js/utils.js', 'js/media-viewer.js',
    'js/ws-policy.js', 'js/message-model.js', 'js/message-store.js',
    'js/chatdb.js', 'js/task-registry.js', 'js/websocket.js',
  ]);

  // 真实的四条写入：主键不同，但 client_id 相同（同一次发送）
  await env.eval(`ChatDB.saveMessages([
    { id: 'local_${CID1}', conversation_id: ${JSON.stringify(CONV)}, phone_number: ${JSON.stringify(PHONE)},
      chat: ${JSON.stringify(URL1)}, role: 'agent', msg_id: '', client_id: ${JSON.stringify(CID1)},
      local: true, filename: '常用命令.txt', time: '2026-11-27T14:16:01', timestamp: ${Date.now()} },
    { id: 'srv_1723', conversation_id: ${JSON.stringify(CONV)}, phone_number: ${JSON.stringify(PHONE)},
      chat: ${JSON.stringify(URL1)}, role: 'ai', msg_id: '', client_id: ${JSON.stringify(CID1)},
      filename: '常用命令.txt', time: '2026-11-27T14:16:01', timestamp: ${Date.now()} },
    { id: 'srv-64109', conversation_id: ${JSON.stringify(CONV)}, phone_number: ${JSON.stringify(PHONE)},
      chat: ${JSON.stringify(URL1)}, role: 'ai', msg_id: '', client_id: ${JSON.stringify(CID1)},
      filename: '常用命令.txt', time: '2026-11-27T14:16:01', timestamp: ${Date.now()} }
  ])`);

  const rows = await env.eval('ChatDB.getAllMessages(' + JSON.stringify(CONV) + ')');
  const merged = env.eval('MessageStore.merge(' + JSON.stringify(rows) + ', ' + JSON.stringify(RECIP) + ')');
  assert.equal(merged.length, 1, 'client_id 相同就是同一条消息');

  merged.forEach((m) => addRow(env, {
    side: 'ai', text: m.chat, msgId: m.msg_id || m.id,
    clientId: m.client_id, filename: m.filename, local: m.local,
  }));
  env.eval('reconcileChatRows()');
  assert.equal(rowCount(env), 1, '渲染后的 DOM 对账也必须收敛为 1 条');
});
