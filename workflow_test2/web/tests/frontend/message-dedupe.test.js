'use strict';

/**
 * Phase 35 · 实时追加的消息去重。
 *
 * 锁定的 Bug（生产 6003，客户 kkkk，12:06）：
 *   只发了一条消息，聊天里出现两条一样的；刷新后只剩一条（库里确实只有一条）。
 *
 * 触发链路（n8n → /agents/send）：
 *   ① 发送成功后 `notify_sent` 推送一条 `msg_id=''` 的 WS 消息 → 画一条气泡；
 *   ② UltraMsg 回显经 6001 再推一条带真实 `msg_id=true_...` 的消息 → 又画一条。
 *   两条其实是同一条消息，按设计应该合并。
 */
const test = require('node:test');
const assert = require('node:assert/strict');

const { createEnv } = require('./harness/env');

const PHONE = '8618040853527@c.us';
const TEXT = 'Hi, Sam here. Just checking in, has the screen arrived and gone in alright on your side?';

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
      // websocket.js 运行时会调到这些 UI 函数（各自的模块未在本测试加载）
      renderCustomerList: function () {},
      updateTabUnreadBadges: function () {},
      saveUnread: function () {},
      moveCustomerToTop: function () {},
      loadCustomerProfile: function () {},
    },
  });
  env.dom.document.mount('chatHistoryMessages');
  env.eval(`selectedCustomer = { phone_number: ${JSON.stringify(PHONE)} };`);
  return env;
}

function rowCount(env) {
  return env.eval(`document.querySelectorAll('#chatHistoryMessages .chat-bubble-row').length`);
}

test('先收到「无 msg_id 的确认推送」，再收到「带真实 msg_id 的回显」→ 只保留一条', () => {
  const e = setup();

  // ① notify_sent：发送成功后的确认推送，没有 WhatsApp msg_id
  e.eval(`handleNewMessage({
    phone: ${JSON.stringify(PHONE)}, role: 'Sam', chat: ${JSON.stringify(TEXT)},
    time: '2026-11-27T12:06:45', msg_id: ''
  });`);
  assert.equal(rowCount(e), 1, '第一条应该正常显示');

  // ② UltraMsg 回显：同一条消息，带真实 msg_id
  e.eval(`handleNewMessage({
    phone: ${JSON.stringify(PHONE)}, role: 'Sam', chat: ${JSON.stringify(TEXT)},
    time: '2026-11-27T12:06:48', msg_id: 'true_151875093532875@lid_3EB0877'
  });`);

  assert.equal(rowCount(e), 1, '回显是同一条消息，不能再画一条');
  assert.equal(
    e.eval(`document.querySelector('#chatHistoryMessages .chat-bubble-row').dataset.msgId`),
    'true_151875093532875@lid_3EB0877',
    '合并后要保留真实 msg_id');
});

test('顺序反过来（回显先到，确认推送后到）也只保留一条', () => {
  const e = setup();

  e.eval(`handleNewMessage({
    phone: ${JSON.stringify(PHONE)}, role: 'Sam', chat: ${JSON.stringify(TEXT)},
    time: '2026-11-27T12:06:48', msg_id: 'true_xyz'
  });`);
  e.eval(`handleNewMessage({
    phone: ${JSON.stringify(PHONE)}, role: 'Sam', chat: ${JSON.stringify(TEXT)},
    time: '2026-11-27T12:06:45', msg_id: ''
  });`);

  assert.equal(rowCount(e), 1);
});

test('真正两条同内容的消息（各自有不同真实 msg_id）必须都保留', () => {
  const e = setup();

  e.eval(`handleNewMessage({
    phone: ${JSON.stringify(PHONE)}, role: 'Sam', chat: ${JSON.stringify(TEXT)},
    time: '2026-11-27T12:06:48', msg_id: 'true_a'
  });`);
  e.eval(`handleNewMessage({
    phone: ${JSON.stringify(PHONE)}, role: 'Sam', chat: ${JSON.stringify(TEXT)},
    time: '2026-11-27T12:07:10', msg_id: 'true_b'
  });`);

  assert.equal(rowCount(e), 2, '两条独立消息不能被误合并');
});

test('客户发的两条同内容消息也必须都保留', () => {
  const e = setup();

  e.eval(`handleNewMessage({
    phone: ${JSON.stringify(PHONE)}, role: 'user', chat: '1',
    time: '2026-11-27T12:07:00', msg_id: 'true_c'
  });`);
  e.eval(`handleNewMessage({
    phone: ${JSON.stringify(PHONE)}, role: 'user', chat: '1',
    time: '2026-11-27T12:07:20', msg_id: 'true_d'
  });`);

  assert.equal(rowCount(e), 2);
});
