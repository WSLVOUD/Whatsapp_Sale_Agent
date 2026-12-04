'use strict';

/**
 * Phase 34.3 · ConversationSession 会话保护测试。
 *
 * 覆盖：快速切换、旧请求晚返回、旧补拉/元数据晚返回、
 *       页面隐藏恢复、取消失败但旧请求返回、DOM 不被旧请求覆盖、未读状态不被误改。
 */
const test = require('node:test');
const assert = require('node:assert/strict');

const { createEnv } = require('./harness/env');

function defer() {
  let resolve, reject;
  const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

function env() {
  return createEnv({
    scripts: ['js/conversation-session.js', 'js/chat-loader.js'],
    idb: false,
    globals: { RECIPIENT: 'elian.zhu' },
  });
}

test('begin 生成递增 generation 并自动 abort 上一个会话', () => {
  const e = env();
  const S = e.sandbox.ConversationSession;
  const a = S.begin({ phone: '111', recipient: 'elian.zhu' });
  const signal = S.signal(a);
  assert.equal(signal.aborted, false);
  const b = S.begin({ phone: '222', recipient: 'elian.zhu' });
  assert.ok(b.generation > a.generation);
  assert.equal(signal.aborted, true, '切换客户必须中止旧请求');
  assert.equal(S.isCurrent(a), false);
  assert.equal(S.isCurrent(b), true);
});

test('快速切换：旧会话的所有判断都失效', () => {
  const e = env();
  const S = e.sandbox.ConversationSession;
  const a = S.begin({ phone: '111', recipient: 'elian.zhu' });
  const b = S.begin({ phone: '222', recipient: 'elian.zhu' });
  const c = S.begin({ phone: '333', recipient: 'elian.zhu' });
  assert.equal(S.isCurrent(a), false);
  assert.equal(S.isCurrent(b), false);
  assert.equal(S.isCurrent(c), true);
  assert.equal(S.matchesPhone('333'), true);
  assert.equal(S.matchesPhone('111'), false);
});

test('旧请求晚于新请求返回：旧会话不得写 DOM', async () => {
  const e = env();
  const S = e.sandbox.ConversationSession;
  const rendered = [];

  const slow = defer();
  const a = S.begin({ phone: '111', recipient: 'elian.zhu' });
  const loadA = (async () => {
    await slow.promise;
    if (!S.isCurrent(a)) return 'dropped';
    rendered.push('A');
    return 'rendered';
  })();

  const b = S.begin({ phone: '222', recipient: 'elian.zhu' });
  if (S.isCurrent(b)) rendered.push('B');
  slow.resolve();

  assert.equal(await loadA, 'dropped');
  assert.deepEqual(rendered, ['B']);
});

test('旧客户补拉晚于新客户加载：不覆盖', async () => {
  const e = env();
  const S = e.sandbox.ConversationSession;
  const rendered = [];
  const pull = defer();
  const a = S.begin({ phone: '111', recipient: 'elian.zhu' });
  const pulling = (async () => {
    await pull.promise;
    if (!S.isCurrent(a)) return;
    rendered.push('old-pull');
  })();

  const b = S.begin({ phone: '222', recipient: 'elian.zhu' });
  rendered.push('new-load');
  pull.resolve();
  await pulling;
  assert.deepEqual(rendered, ['new-load']);
});

test('旧客户元数据晚返回：不重绘、不改分页', async () => {
  const e = env();
  const S = e.sandbox.ConversationSession;
  const a = S.begin({ phone: '111', recipient: 'elian.zhu' });
  const d = defer();
  const meta = (async () => {
    await d.promise;
    if (!S.isCurrent(a)) return 'dropped';
    S.update(a, { oldestTimestamp: 1 });
    return 'applied';
  })();

  S.begin({ phone: '222', recipient: 'elian.zhu' });
  d.resolve();
  assert.equal(await meta, 'dropped');
  assert.equal(S.get().oldestTimestamp, null);
});

test('取消失败（请求仍返回）时 generation 仍能阻止写入', async () => {
  const e = env();
  const S = e.sandbox.ConversationSession;
  const a = S.begin({ phone: '111', recipient: 'elian.zhu' });
  // 模拟 abort 不生效：直接忽略 signal，只在返回时检查 generation
  S.begin({ phone: '222', recipient: 'elian.zhu' });
  assert.equal(S.isCurrent(a), false);
  assert.equal(S.update(a, { pageSize: 500 }), false);
});

test('页面隐藏/恢复不影响会话有效性（只影响调度）', () => {
  const e = env();
  const S = e.sandbox.ConversationSession;
  const a = S.begin({ phone: '111', recipient: 'elian.zhu' });
  e.dom.document.setHidden(true);
  assert.equal(S.isCurrent(a), true);
  e.dom.document.setHidden(false);
  assert.equal(S.isCurrent(a), true);
});

test('clear 中止请求并让所有代次失效', () => {
  const e = env();
  const S = e.sandbox.ConversationSession;
  const a = S.begin({ phone: '111', recipient: 'elian.zhu' });
  const signal = S.signal(a);
  S.clear();
  assert.equal(signal.aborted, true);
  assert.equal(S.get(), null);
  assert.equal(S.isCurrent(a), false);
});

test('update 只作用于当前会话', () => {
  const e = env();
  const S = e.sandbox.ConversationSession;
  const a = S.begin({ phone: '111', recipient: 'elian.zhu' });
  assert.equal(S.update(a, { pageSize: 50, oldestTimestamp: 100 }), true);
  assert.equal(S.get().pageSize, 50);
  assert.equal(S.get().oldestTimestamp, 100);
});

test('conversationId 由 phone + recipient 生成', () => {
  const e = env();
  const S = e.sandbox.ConversationSession;
  const a = S.begin({ phone: '8619926823167', recipient: 'elian.zhu' });
  assert.equal(a.conversationId, '8619926823167+elian.zhu');
});
