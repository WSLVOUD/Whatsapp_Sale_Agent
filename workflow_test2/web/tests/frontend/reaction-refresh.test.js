'use strict';

/**
 * Phase 35 · 客户表情（reaction）刷新后不能丢。
 *
 * 生产现象：客户点了 ❤️，页面实时出现了；刷新一次页面后 badge 消失，
 * 再刷新一次才回来。根因是「刷新后的第一屏来自 IndexedDB 缓存」，
 * 而服务器校准只有 quoted_text / filename 变化才重绘，reaction 变化不算变更。
 */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { createEnv } = require('./harness/env');
const { Element } = require('./harness/dom');

const FRONTEND = path.resolve(__dirname, '..', '..', 'frontend');
const HTML = fs.readFileSync(path.join(FRONTEND, 'index.html'), 'utf8');
const IDS = [...HTML.matchAll(/id="([a-zA-Z0-9_-]+)"/g)].map(m => m[1]);

Element.prototype.scrollIntoView = function () {};

const _origAppend = Element.prototype.appendChild;
Element.prototype.appendChild = function (child) {
  if (child && child.nodeType === 11) {
    for (const k of child.childNodes.slice()) _origAppend.call(this, k);
    child.childNodes = [];
    return child;
  }
  return _origAppend.call(this, child);
};

function appEnv() {
  const auth = JSON.stringify({ token: 't0k', user: 'sam', expires: Date.now() + 3600 * 1000 });
  const env = createEnv({
    scripts: [
      'js/config.js', 'js/api-client.js', 'js/api.js', 'js/customer-state.js',
      'js/utils.js', 'js/media-viewer.js', 'js/ws-policy.js', 'js/message-model.js',
      'js/message-store.js', 'js/chatdb.js', 'js/task-registry.js',
      'js/chat-loader.js', 'js/conversation-session.js', 'js/websocket.js',
    ],
    storage: { auth_token: auth },
    globals: {
      WebSocket: class { constructor() {} close() {} send() {} addEventListener() {} removeEventListener() {} },
      MutationObserver: class { observe() {} disconnect() {} },
      verifyAuthWithBackend: async () => false,
      initFilterDropdowns: () => {},
      renderCustomerList: () => {},
      updateTabUnreadBadges: () => {},
      saveUnread: () => {},
      moveCustomerToTop: () => {},
      loadCustomerProfile: () => {},
    },
  });
  for (const id of IDS) {
    if (!env.dom.document.getElementById(id)) env.dom.document.mount(id);
  }
  for (const id of IDS) {
    const el = env.dom.document.getElementById(id);
    if (el) Object.defineProperty(el, 'options', { get() { return this.childNodes.filter(n => n.tagName === 'OPTION'); } });
  }
  env.dom.document.createDocumentFragment = function () {
    const f = new Element('fragment', env.dom.document);
    f.nodeType = 11;
    return f;
  };
  env.eval(fs.readFileSync(path.join(FRONTEND, 'js/app.js'), 'utf8'));
  return env;
}

const PHONE = '8618040853527@c.us';
const CONV = PHONE + '+sam';
const MSGID = 'true_151875093532875@lid_3EB0TEST';

function cachedRow(reaction) {
  return {
    id: '64210',
    conversation_id: CONV,
    phone_number: PHONE,
    chat: '111',
    role: 'Sam',
    time: '2026-11-27T17:01:50',
    timestamp: new Date('2026-11-27T17:01:50').getTime(),
    msg_id: MSGID,
    client_id: '',
    filename: '',
    quoted_text: '',
    quoted_msgid: '',
    reaction: reaction || '',
    recipient: 'sam',
    revoked: false,
  };
}

function serverRow(reaction) {
  return {
    id: '64210',
    msg_id: MSGID,
    client_id: '',
    phone_number: PHONE,
    chat: '111',
    role: 'Sam',
    time: '2026-11-27T17:01:50',
    recipient: 'sam',
    filename: '',
    sender_name: '',
    quoted_sender: '',
    quoted_text: '',
    quoted_msgid: '',
    revoked: false,
    reaction: reaction || '',
  };
}

async function renderRefresh(reaction) {
  const e = appEnv();
  e.eval(`selectedCustomer = { phone_number: ${JSON.stringify(PHONE)} };`);
  e.eval(`chatState = { conversationId: ${JSON.stringify(CONV)}, pageSize: 30,
           hasMoreLocal: false, oldestTimestamp: null, loading: false, allLoaded: false };`);
  // 刷新后的第一屏：IndexedDB 缓存里这条消息还没有表情
  await e.eval(`ChatDB.saveMessage(${JSON.stringify(cachedRow(''))})`);
  // 服务器已经有表情了
  e.sandbox.__server = { status: 'success', messages: [serverRow(reaction)] };
  e.eval(`fetchAllChat = async function () { return __server; };`);
  await e.eval(`reconcileChatCacheWithServer(${JSON.stringify(CONV)}, ${JSON.stringify(PHONE)}, null)`);
  return e;
}

test('刷新时服务器带回 reaction，页面必须立刻显示 badge（不能等第二次刷新）', async () => {
  const e = await renderRefresh('❤️');
  const rows = e.eval(`[...document.querySelectorAll('#chatHistoryMessages .chat-bubble-row')]`);
  assert.ok(rows.length > 0, '校准后必须重绘当前会话');
  const html = Array.prototype.map.call(rows, r => r.innerHTML).join('\n');
  assert.match(String(html), /chat-reaction/, '服务器已有 reaction，刷新后第一屏就要显示');
  assert.match(String(html), /❤️/);
});

test('实时推送 reaction 后必须写进本地缓存，切换客户回来仍在', async () => {
  const e = appEnv();
  e.eval(`selectedCustomer = { phone_number: ${JSON.stringify(PHONE)} };`);
  e.eval(`chatState = { conversationId: ${JSON.stringify(CONV)}, pageSize: 30,
           hasMoreLocal: false, oldestTimestamp: null, loading: false, allLoaded: false };`);
  await e.eval(`ChatDB.saveMessage(${JSON.stringify(cachedRow(''))})`);
  e.eval(`handleMessageReaction({ msg_id: ${JSON.stringify(MSGID)}, reaction: '👍',
           phone: ${JSON.stringify(PHONE)}, recipient: 'sam' })`);
  await new Promise(r => setTimeout(r, 50));
  const stored = await e.eval(`ChatDB.getAllMessages(${JSON.stringify(CONV)})
    .then(function (rows) { return (rows[0] || {}).reaction || ''; })`);
  assert.equal(stored, '👍', '实时推送必须落进本地缓存，否则切走再回来就消失');
});
