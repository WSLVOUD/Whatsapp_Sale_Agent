'use strict';

/**
 * Phase 3 · 会话加载代次（旧请求失效）测试。
 *
 * 直接验证 ChatLoader 的语义：每次 begin 得到新 ticket，任何 await 之后
 * 只要 ticket 过期就不得再渲染。用可控 Promise 制造"旧请求后返回"。
 */
const test = require('node:test');
const assert = require('node:assert/strict');

const { createEnv } = require('./harness/env');

function defer() {
  let resolve, reject;
  const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

function loaderEnv() {
  const env = createEnv({ scripts: ['js/chat-loader.js'], dom: false, idb: false });
  return env;
}

test('缓存命中：直接渲染，不触发服务端拉取', async () => {
  const env = loaderEnv();
  const loader = env.sandbox.ChatLoader.createLoader();
  const session = loader.begin('a+u');
  const rendered = [];
  let pulled = false;

  const result = await loader.run(session, {
    getPage: async () => [{ id: '1' }, { id: '2' }],
    pull: async () => { pulled = true; },
    render: (msgs) => rendered.push(msgs.map((m) => m.id)),
  });

  assert.equal(result.status, 'rendered');
  assert.equal(pulled, false);
  assert.deepEqual(rendered, [['1', '2']]);
});

test('缓存为空：先拉服务端，再重新读取并渲染', async () => {
  const env = loaderEnv();
  const loader = env.sandbox.ChatLoader.createLoader();
  const session = loader.begin('b+u');
  let calls = 0;
  const rendered = [];

  const result = await loader.run(session, {
    getPage: async () => (++calls === 1 ? [] : [{ id: '9' }]),
    pull: async () => {},
    render: (msgs) => rendered.push(msgs.length),
  });

  assert.equal(result.status, 'rendered');
  assert.equal(calls, 2);
  assert.deepEqual(rendered, [1]);
});

test('拉取后仍为空：渲染空态', async () => {
  const env = loaderEnv();
  const loader = env.sandbox.ChatLoader.createLoader();
  const rendered = [];
  const result = await loader.run(loader.begin('c+u'), {
    getPage: async () => [],
    pull: async () => {},
    render: (msgs) => rendered.push(msgs.length),
  });
  assert.equal(result.status, 'empty');
  assert.deepEqual(rendered, [0]);
});

test('旧请求后返回：不得渲染，状态为 superseded', async () => {
  const env = loaderEnv();
  const loader = env.sandbox.ChatLoader.createLoader();

  const slow = defer();
  const sessionA = loader.begin('A+u');
  const renderedA = [];
  const runA = loader.run(sessionA, {
    getPage: () => slow.promise,
    render: (msgs) => renderedA.push(msgs),
  });

  // 用户在 A 还没返回时切到 B，B 很快完成
  const sessionB = loader.begin('B+u');
  const renderedB = [];
  const resB = await loader.run(sessionB, {
    getPage: async () => [{ id: 'b1' }],
    render: (msgs) => renderedB.push(msgs.map((m) => m.id)),
  });

  // 现在 A 的请求才返回
  slow.resolve([{ id: 'a1' }]);
  const resA = await runA;

  assert.equal(resB.status, 'rendered');
  assert.deepEqual(renderedB, [['b1']]);
  assert.equal(resA.status, 'superseded');
  assert.deepEqual(renderedA, [], '过期会话绝对不能写 DOM');
});

test('拉取过程中被新会话取代：也不得渲染', async () => {
  const env = loaderEnv();
  const loader = env.sandbox.ChatLoader.createLoader();

  const slowPull = defer();
  const sessionA = loader.begin('A+u');
  const renderedA = [];
  const runA = loader.run(sessionA, {
    getPage: async () => [],
    pull: () => slowPull.promise,
    render: (msgs) => renderedA.push(msgs.length),
  });

  const sessionB = loader.begin('B+u');
  await loader.run(sessionB, { getPage: async () => [{ id: 'b' }], render: () => {} });

  slowPull.resolve();
  const resA = await runA;
  assert.equal(resA.status, 'superseded');
  assert.deepEqual(renderedA, []);
});

test('reset() 作废当前会话', async () => {
  const env = loaderEnv();
  const loader = env.sandbox.ChatLoader.createLoader();
  const session = loader.begin('x+u');
  assert.equal(loader.isActive(session), true);
  loader.reset();
  assert.equal(loader.isActive(session), false);
  const result = await loader.run(session, { getPage: async () => [], render: () => {} });
  assert.equal(result.status, 'superseded');
});

test('ticket 单调递增且当前唯一', () => {
  const env = loaderEnv();
  const loader = env.sandbox.ChatLoader.createLoader();
  const a = loader.begin('a');
  const b = loader.begin('b');
  const c = loader.begin('c');
  assert.ok(a.ticket < b.ticket && b.ticket < c.ticket);
  assert.equal(loader.isActive(a), false);
  assert.equal(loader.isActive(b), false);
  assert.equal(loader.isActive(c), true);
});

test('render 抛错向上传播（由调用方决定 UI 降级）', async () => {
  const env = loaderEnv();
  const loader = env.sandbox.ChatLoader.createLoader();
  await assert.rejects(() => loader.run(loader.begin('e+u'), {
    getPage: async () => [{ id: '1' }],
    render: () => { throw new Error('render boom'); },
  }), /render boom/);
});

test('缺少 getPage/render 抛 TypeError', async () => {
  const env = loaderEnv();
  const loader = env.sandbox.ChatLoader.createLoader();
  await assert.rejects(() => loader.run(loader.begin('f+u'), {}), TypeError);
});
