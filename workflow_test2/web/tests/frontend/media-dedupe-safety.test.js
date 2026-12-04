'use strict';

/**
 * Phase 35 · 媒体回显去重不能误删客户媒体。
 *
 * 旧规则只看「S3 无后缀 + 无 filename + 60 秒内同侧有带名媒体」，
 * 客户先发 PDF、10 秒后发照片时，照片会被当回显删掉（库里有、界面没有）。
 * 新规则要求两条行能证明是同一条（client_id 或真实 msg_id 相同）。
 */
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const { createEnv } = require('./harness/env');
const { Element } = require('./harness/dom');

const FRONTEND = path.resolve(__dirname, '..', '..', 'frontend');
const HTML = fs.readFileSync(path.join(FRONTEND, 'index.html'), 'utf8');
const IDS = [...HTML.matchAll(/id="([a-zA-Z0-9_-]+)"/g)].map(m => m[1]);

// DocumentFragment 最小实现（测试脚手架）
const _origAppend = Element.prototype.appendChild;
Element.prototype.appendChild = function (child) {
  if (child && child.nodeType === 11) {
    for (const k of child.childNodes.slice()) _origAppend.call(this, k);
    child.childNodes = [];
    return child;
  }
  return _origAppend.call(this, child);
};
const _origInsert = Element.prototype.insertBefore;
Element.prototype.insertBefore = function (child, ref) {
  if (child && child.nodeType === 11) {
    for (const k of child.childNodes.slice()) _origInsert.call(this, k, ref);
    child.childNodes = [];
    return child;
  }
  return _origInsert.call(this, child);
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
      r.dataset.msgTime = String(${Number(opts.ts || Date.now())});
      r.dataset.ts = String(${Number(opts.ts || Date.now())});
      document.getElementById('chatHistoryMessages').appendChild(r);
    })();
  `);
}

function rows(env) {
  return env.eval(`document.querySelectorAll('#chatHistoryMessages .chat-bubble-row').length`);
}

test('客户先发文件、10 秒后发照片：照片不能被当成回显删除', () => {
  const e = appEnv();
  const now = Date.now();
  addRow(e, { side: 'user', text: 'http://81.70.25.72:8080/video/doc.pdf', filename: 'doc.pdf', ts: now });
  addRow(e, {
    side: 'user', ts: now + 10_000,
    text: 'https://s3.eu-central-1.amazonaws.com/ultramsgmedia/2026/11/195048/customerphoto',
  });

  e.eval('dedupeSameMedia()');

  assert.equal(rows(e), 2, '没有共同 client_id/msg_id 时，不能按时间窗删除客户照片');
});

test('同一 client_id 的原图 + S3 回显仍然合并为 1 条', () => {
  const e = appEnv();
  const now = Date.now();
  addRow(e, {
    side: 'ai', text: 'http://81.70.25.72:8080/video/original.png',
    filename: 'original.png', clientId: 'media:abc', ts: now,
  });
  addRow(e, {
    side: 'ai', ts: now + 3_000, clientId: 'media:abc',
    text: 'https://s3.eu-central-1.amazonaws.com/ultramsgmedia/2026/11/195048/echo',
  });

  e.eval('dedupeSameMedia()');

  assert.equal(rows(e), 1, '有稳定 client_id 才能证明是同一条回显');
});

test('本地上屏对象带 recipient/conversation_id 时不会被 MessageStore 丢弃', () => {
  const e = appEnv();
  e.eval(`selectedCustomer = { phone_number: '8618040853527@c.us' };`);
  e.eval(`renderChatMessages([{
    id: 'local_media:abc', conversation_id: '8618040853527@c.us+sam', recipient: 'sam',
    phone_number: '8618040853527@c.us', chat: 'http://81.70.25.72:8080/video/a.txt',
    role: 'agent', time: new Date().toISOString(), msg_id: '', client_id: 'media:abc',
    filename: 'a.txt', local: true
  }], 'append')`);
  assert.equal(rows(e), 1);
});
