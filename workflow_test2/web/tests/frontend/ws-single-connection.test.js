'use strict';

/**
 * Phase 35 · 单页只允许一条 WebSocket 连接。
 *
 * 生产实证（14:09）：
 *   [DEBUG-DUP] connect sam conns=1
 *   [DEBUG-DUP] connect sam conns=2      ← 同一页面开了两条连接
 * 服务端会把每条推送广播给该业务员的所有连接，所以同一页面收到的每条消息都是两份，
 * 这是"重复气泡"最直接的放大器。
 */
const test = require('node:test');
const assert = require('node:assert/strict');

const { createEnv } = require('./harness/env');

function setup() {
  const auth = JSON.stringify({ token: 't0k', user: 'sam', expires: Date.now() + 3600 * 1000 });
  const sockets = [];
  class FakeWebSocket {
    static OPEN = 1;
    static CONNECTING = 0;
    static CLOSED = 3;
    static CLOSING = 2;
    constructor(url) {
      this.url = url;
      this.readyState = FakeWebSocket.CONNECTING;
      sockets.push(this);
    }
    close() { this.readyState = FakeWebSocket.CLOSED; }
    send() {}
    addEventListener() {}
    removeEventListener() {}
  }
  const env = createEnv({
    scripts: [
      'js/config.js', 'js/customer-state.js', 'js/utils.js', 'js/media-viewer.js',
      'js/ws-policy.js', 'js/message-model.js', 'js/websocket.js',
    ],
    idb: false,
    storage: { auth_token: auth },
    globals: {
      WebSocket: FakeWebSocket,
      ChatDB: { saveMessage: () => Promise.resolve() },
      unreadMessages: {},
      currentState: 0,
      MutationObserver: class { observe() {} disconnect() {} },
      renderCustomerList: function () {},
      updateTabUnreadBadges: function () {},
      saveUnread: function () {},
      moveCustomerToTop: function () {},
      loadCustomerProfile: function () {},
    },
  });
  env.dom.document.mount('chatHistoryMessages');
  return { env, sockets };
}

test('连接还在 CONNECTING 时再次调用，不会创建第二条连接', () => {
  const { env, sockets } = setup();
  const before = sockets.length;

  env.eval('connectWebSocket(); connectWebSocket(); connectWebSocket();');

  assert.equal(sockets.length - before, 1,
    '连接进行中应直接复用，不能再 new 一条（否则服务端会重复推送）');
});

test('已有 OPEN 连接时再调用，同样不新建', () => {
  const { env, sockets } = setup();
  const before = sockets.length;
  env.eval('connectWebSocket();');
  const sock = sockets[sockets.length - 1];
  sock.readyState = 1;  // OPEN

  env.eval('connectWebSocket(); connectWebSocket();');
  assert.equal(sockets.length - before, 1);
});

test('连接已关闭时允许重连（不能因为去重而永不重连）', () => {
  const { env, sockets } = setup();
  const before = sockets.length;
  env.eval('connectWebSocket();');
  sockets[sockets.length - 1].readyState = 3;  // CLOSED

  env.eval('connectWebSocket();');
  assert.equal(sockets.length - before, 2, '旧连接已关闭时应新建一条');
});
