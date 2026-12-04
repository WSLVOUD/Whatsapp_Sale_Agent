'use strict';

/**
 * Phase 5 · WebSocket 重连策略与 cursor 单调性测试。
 *
 * 覆盖：指数退避与封顶、旧连接迟到事件不触发重连、cursor 只前进、
 *       连接成功后重试计数复位。
 */
const test = require('node:test');
const assert = require('node:assert/strict');

const { createEnv } = require('./harness/env');

class FakeWebSocket {
  constructor(url) {
    this.url = url;
    this.readyState = FakeWebSocket.CONNECTING;
    this.onopen = null;
    this.onmessage = null;
    this.onclose = null;
    this.onerror = null;
    FakeWebSocket.instances.push(this);
  }
  close() { this.readyState = FakeWebSocket.CLOSED; }
  static reset() { FakeWebSocket.instances = []; }
}
FakeWebSocket.CONNECTING = 0;
FakeWebSocket.OPEN = 1;
FakeWebSocket.CLOSING = 2;
FakeWebSocket.CLOSED = 3;
FakeWebSocket.instances = [];

function wsEnv() {
  FakeWebSocket.reset();
  return createEnv({
    scripts: ['js/task-registry.js', 'js/ws-policy.js', 'js/websocket.js'],
    idb: false,
    globals: {
      RECIPIENT: 'elian.zhu',
      __AUTH_TOKEN__: 'tok',
      WebSocket: FakeWebSocket,
    },
  });
}

test('退避序列：3s 起、1.6 倍、30s 封顶', () => {
  const env = createEnv({ scripts: ['js/ws-policy.js'], dom: false, idb: false });
  const p = env.sandbox.WsPolicy;
  assert.deepEqual(
    [1, 2, 3, 4, 5, 6, 7].map((n) => p.reconnectDelay(n)),
    [3000, 4800, 7680, 12288, 19661, 30000, 30000]
  );
});

test('attempt < 1 按第一次处理；jitter 可控', () => {
  const env = createEnv({ scripts: ['js/ws-policy.js'], dom: false, idb: false });
  const p = env.sandbox.WsPolicy;
  assert.equal(p.reconnectDelay(0), 3000);
  assert.equal(p.reconnectDelay(-5), 3000);
  assert.equal(p.reconnectDelay(3, { factor: 2, baseMs: 1000, maxMs: 10000 }), 4000);
});

test('shouldRetry 依据上限', () => {
  const env = createEnv({ scripts: ['js/ws-policy.js'], dom: false, idb: false });
  const p = env.sandbox.WsPolicy;
  assert.equal(p.shouldRetry(1, 5), true);
  assert.equal(p.shouldRetry(5, 5), true);
  assert.equal(p.shouldRetry(6, 5), false);
});

test('cursor 只允许前进', () => {
  const env = createEnv({ scripts: ['js/ws-policy.js'], dom: false, idb: false });
  const p = env.sandbox.WsPolicy;
  assert.equal(p.shouldAdvanceCursor(10, 11), true);
  assert.equal(p.shouldAdvanceCursor(10, 10), false);
  assert.equal(p.shouldAdvanceCursor(10, 9), false);
  assert.equal(p.shouldAdvanceCursor(null, 5), true);
  assert.equal(p.shouldAdvanceCursor('abc', 5), true);
  assert.equal(p.shouldAdvanceCursor(10, 'abc'), false);
  assert.equal(p.shouldAdvanceCursor(10, null), false);
});

test('isStale 按代次比较', () => {
  const env = createEnv({ scripts: ['js/ws-policy.js'], dom: false, idb: false });
  const p = env.sandbox.WsPolicy;
  assert.equal(p.isStale(1, 1), false);
  assert.equal(p.isStale(1, 2), true);
});

test('旧连接迟到的 onclose 不会安排重连', () => {
  const env = wsEnv();
  env.eval('connectWebSocket()');
  const s1 = FakeWebSocket.instances[0];
  assert.ok(s1, '应创建第一条连接');
  s1.readyState = FakeWebSocket.OPEN;
  s1.onopen();

  // 老连接变成 CLOSED 后，重新连接（生成新代次）
  s1.readyState = FakeWebSocket.CLOSED;
  env.eval('connectWebSocket()');
  const s2 = FakeWebSocket.instances[1];
  assert.ok(s2, '应创建第二条连接');
  assert.equal(env.clock.pendingCount(), 0);

  // 旧连接的 onclose 迟到 → 必须忽略
  s1.onclose();
  assert.equal(env.clock.pendingCount(), 0, '旧连接不能安排重连');

  // 当前连接断开 → 安排一次退避重连
  s2.onclose();
  assert.equal(env.clock.pendingCount(), 1);

  env.clock.advance(3000);
  assert.equal(FakeWebSocket.instances.length, 3, '第一次重连应在 3 秒后发生');
});

test('连续失败按退避增长，连接成功后复位为 3 秒', () => {
  const env = wsEnv();
  env.eval('connectWebSocket()');
  FakeWebSocket.instances[0].onclose();          // attempt=1 → 3000
  env.clock.advance(3000);
  FakeWebSocket.instances[1].onclose();          // attempt=2 → 4800
  assert.equal(env.clock.pending().length, 1);
  const due = env.clock.pending()[0].due - env.clock.now;
  assert.equal(due, 4800);

  env.clock.advance(4800);
  const s3 = FakeWebSocket.instances[2];
  s3.readyState = FakeWebSocket.OPEN;
  s3.onopen();                                   // 成功 → 计数复位
  s3.readyState = FakeWebSocket.CLOSED;
  s3.onclose();
  const due2 = env.clock.pending()[0].due - env.clock.now;
  assert.equal(due2, 3000);
});
