'use strict';

/**
 * Phase 35 · 引用媒体消息的跳转必须按文件名精确匹配。
 *
 * 生产现象：引用条写的是 "Me: 📄 docker启动.txt"，点击却跳到最近的
 * CT00000233_33215.pdf（同为文件类型），因为 mediaHit 在「文件名对不上」时
 * 仍然退化成「同类型就算命中」。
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

Element.prototype.scrollIntoView = function () {};
// 让 harness 的 classList 可迭代（app.js 的 mediaKindOf 使用 for...of）
const _origCreate = null;
const _classSet = Object.getOwnPropertyDescriptor(Element.prototype, 'classList');
Element.prototype._classListInit = true;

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

function addMediaRow(env, { text, filename, kind, ts, msgId }) {
  const row = env.dom.document.createElement('div');
  row.className = 'chat-bubble-row sent';
  row.dataset.role = 'ai';
  row.dataset.chatText = text;
  row.dataset.filename = filename || '';
  row.dataset.msgTime = String(ts);
  row.dataset.msgId = msgId || '';
  row.dataset.msgIdReal = msgId ? '1' : '';
  const media = env.dom.document.createElement('div');
  media.className = `media-bubble media-type-${kind}`;
  // harness ClassList 没有迭代器，补一个（只影响测试替身）
  media.classList[Symbol.iterator] = function* () { yield* this._set(); };
  row.appendChild(media);
  env.dom.document.getElementById('chatHistoryMessages').appendChild(row);
  return row;
}

function addTextRow(env, { text, ts }) {
  const row = env.dom.document.createElement('div');
  row.className = 'chat-bubble-row sent';
  row.dataset.role = 'ai';
  row.dataset.chatText = text;
  row.dataset.msgTime = String(ts);
  env.dom.document.getElementById('chatHistoryMessages').appendChild(row);
  return row;
}

test('引用文件名与最近的同类型文件不同时，必须跳到文件名匹配的那条', () => {
  const e = appEnv();
  const t = Date.now();
  const docker = addMediaRow(e, {
    text: 'http://81.70.25.72:8080/video/docker.txt',
    filename: 'docker启动.txt', kind: 'file', ts: t,
  });
  const pdf = addMediaRow(e, {
    text: 'http://81.70.25.72:8080/video/CT00000233_33215.pdf',
    filename: 'CT00000233_33215.pdf', kind: 'pdf', ts: t + 1000,
  });
  const reply = addTextRow(e, {
    text: '> *Me*: 📄 docker启动.txt\n>\n111', ts: t + 2000,
  });

  e.eval(`document.getElementById('chatHistoryMessages').dataset.__x = '1'`);
  e.sandbox.__dockerRow = docker;
  e.sandbox.__pdfRow = pdf;
  e.sandbox.__replyRow = reply;

  e.eval(`jumpToQuotedMessage(__replyRow, 'Me: 📄 docker启动.txt', '')`);

  assert.ok(docker.classList.contains('chat-jump-target'),
    '应该跳到 docker启动.txt');
  assert.ok(!pdf.classList.contains('chat-jump-target'),
    '不能因为同为文件就跳到 PDF');
});

test('quoted_msgid 存在但目标未加载时，不能拿同名文件猜跳', async () => {
  const e = appEnv();
  const t = Date.now();
  const pdf = addMediaRow(e, {
    text: 'http://81.70.25.72:8080/video/new.pdf',
    filename: 'CT00000233_33215.pdf', kind: 'pdf', ts: t + 1000,
    msgId: 'true_new_pdf',
  });
  const reply = addTextRow(e, { text: '111', ts: t + 2000 });
  e.sandbox.__pdf = pdf;
  e.sandbox.__reply = reply;
  e.eval(`chatState.hasMoreLocal = false;`);
  e.eval(`window.showAiSwitchToast = function () {};`);

  await e.eval(`jumpToQuotedMessage(__reply, 'Me: 📄 CT00000233_33215.pdf', 'true_old_not_loaded')`);

  assert.ok(!pdf.classList.contains('chat-jump-target'),
    '有 quoted_msgid 时绝不能退回文件名匹配');
});

test('上一条引用同一文件的回复，不能被当成原消息', () => {
  const e = appEnv();
  const t = Date.now();
  const pdf = addMediaRow(e, {
    text: 'http://81.70.25.72:8080/video/CT00000233_33215.pdf',
    filename: 'CT00000233_33215.pdf', kind: 'pdf', ts: t,
  });
  const priorReply = addTextRow(e, {
    text: '> *Me*: 📄 CT00000233_33215.pdf\n>\n111', ts: t + 1000,
  });
  const latestReply = addTextRow(e, {
    text: '> *Me*: 📄 CT00000233_33215.pdf\n>\n111', ts: t + 2000,
  });
  e.sandbox.__pdf = pdf;
  e.sandbox.__prior = priorReply;
  e.sandbox.__latest = latestReply;

  e.eval(`jumpToQuotedMessage(__latest, 'Me: 📄 CT00000233_33215.pdf', '')`);

  assert.ok(pdf.classList.contains('chat-jump-target'),
    '必须跳到真正的 PDF 文件');
  assert.ok(!priorReply.classList.contains('chat-jump-target'),
    '不能跳到上一条“引用同一文件”的回复');
});

test('allLoaded 卡住时，引用跳转仍能强制翻页找到目标', async () => {
  const e = appEnv();
  const reply = addTextRow(e, { text: '111', ts: Date.now() });
  e.sandbox.__reply = reply;
  e.eval(`chatState.allLoaded = true; chatState.hasMoreLocal = false; __target = null;`);
  e.eval(`
    loadMoreChatHistory = async function () {
      var r = document.createElement('div');
      r.className = 'chat-bubble-row sent';
      r.dataset.role = 'ai';
      r.dataset.chatText = 'http://81.70.25.72:8080/video/old.txt';
      r.dataset.msgId = 'true_old_target';
      r.dataset.filename = 'docker启动.txt';
      __target = r;
      document.getElementById('chatHistoryMessages').appendChild(r);
    };
  `);

  await e.eval(`jumpToQuotedMessage(__reply, 'Me: 📄 docker启动.txt', 'true_old_target')`);

  const hit = e.eval(`__target && __target.classList.contains('chat-jump-target')`);
  assert.equal(hit, true, '即使 allLoaded=true，也必须强制翻页');
});

test('实时追加的引用行必须带 data-quoted-msgid（刷新前也能按 id 跳）', () => {
  const e = appEnv();
  e.eval(`selectedCustomer = { phone_number: '8618040853527@c.us' };`);
  e.eval(`chatState = { conversationId: '8618040853527@c.us+sam', pageSize: 30, hasMoreLocal: true, oldestTimestamp: null, loading: false, allLoaded: false };`);
  e.eval(`appendMessageToChat({
    id: 'true_new_quote', phone_number: '8618040853527@c.us',
    chat: '> *Me*: 📄 docker启动.txt\\n>\\n111', role: 'agent',
    time: new Date().toISOString(), msg_id: 'true_new_quote',
    client_id: 'crm_manual:test', quoted_msgid: 'true_old_target'
  })`);
  const html = e.eval(`document.querySelector('#chatHistoryMessages .chat-bubble-row').innerHTML`);
  assert.match(html, /data-quoted-msgid="true_old_target"/,
    '实时行必须把 quoted_msgid 写进引用条；否则刷新前只能按文件名猜');
});

test('同名文件有多条时，quoted_msgid 必须精确跳到被引用的那一条', () => {
  const e = appEnv();
  const t = Date.now();
  const oldPdf = addMediaRow(e, {
    text: 'http://81.70.25.72:8080/video/old.pdf',
    filename: 'CT00000233_33215.pdf', kind: 'pdf', ts: t,
    msgId: 'true_old_pdf',
  });
  const newPdf = addMediaRow(e, {
    text: 'http://81.70.25.72:8080/video/new.pdf',
    filename: 'CT00000233_33215.pdf', kind: 'pdf', ts: t + 1000,
    msgId: 'true_new_pdf',
  });
  const reply = addTextRow(e, { text: '111', ts: t + 2000 });
  e.sandbox.__oldPdf = oldPdf;
  e.sandbox.__newPdf = newPdf;
  e.sandbox.__reply = reply;

  e.eval(`jumpToQuotedMessage(__reply, 'Me: 📄 CT00000233_33215.pdf', 'true_old_pdf')`);

  assert.ok(oldPdf.classList.contains('chat-jump-target'),
    '必须按 quoted_msgid 跳到旧的那条');
  assert.ok(!newPdf.classList.contains('chat-jump-target'),
    '不能跳到最近的同名文件');
});
