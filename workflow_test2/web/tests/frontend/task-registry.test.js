'use strict';

/**
 * Phase 4 · 定时任务登记与调度测试。
 *
 * 验证：幂等注册/启动、in-flight 保护、隐藏页暂停与恢复补跑、
 *       停止后不再触发、错误隔离、快照可查。
 */
const test = require('node:test');
const assert = require('node:assert/strict');

const { createEnv } = require('./harness/env');

function defer() {
  let resolve;
  const promise = new Promise((res) => { resolve = res; });
  return { promise, resolve };
}

function envWithRegistry() {
  return createEnv({ scripts: ['js/task-registry.js'], idb: false });
}

test('注册幂等：同名只登记一次', () => {
  const env = envWithRegistry();
  const tasks = env.sandbox.TaskRegistry.create(env.dom.document, env.sandbox);
  tasks.register('a', { intervalMs: 1000, run: () => {} });
  tasks.register('a', { intervalMs: 5000, run: () => {} });
  assert.equal(tasks.size, 1);
  assert.equal(tasks.snapshot()[0].intervalMs, 1000);
});

test('startAll 幂等：重复启动不叠加定时器', async () => {
  const env = envWithRegistry();
  const tasks = env.sandbox.TaskRegistry.create(env.dom.document, env.sandbox);
  let runs = 0;
  tasks.register('a', { intervalMs: 1000, run: () => { runs++; } });
  tasks.startAll();
  tasks.startAll();
  await env.clock.advanceAsync(3000);
  assert.equal(runs, 3, '3 秒内应恰好触发 3 次，叠加启动会超过 3 次');
  assert.equal(env.clock.pendingCount(), 1);
});

test('in-flight 保护：上一次没跑完不会重入', async () => {
  const env = envWithRegistry();
  const tasks = env.sandbox.TaskRegistry.create(env.dom.document, env.sandbox);
  const d = defer();
  let runs = 0;
  tasks.register('slow', { intervalMs: 1000, run: () => { runs++; return d.promise; } });
  tasks.startAll();

  const p1 = tasks.trigger('slow');
  const p2 = tasks.trigger('slow');
  assert.equal(await p2, 'skipped');
  await env.flush();
  assert.equal(runs, 1);
  d.resolve();
  await p1;
  assert.equal(tasks.snapshot()[0].skippedBusy, 1);
});

test('隐藏页暂停；恢复可见时立即补跑', async () => {
  const env = envWithRegistry();
  const tasks = env.sandbox.TaskRegistry.create(env.dom.document, env.sandbox);
  let runs = 0;
  tasks.register('poll', { intervalMs: 1000, run: () => { runs++; } });
  tasks.startAll();

  env.dom.document.setHidden(true);
  env.clock.advance(3000);
  assert.equal(runs, 0, '隐藏时不得轮询');
  assert.equal(tasks.snapshot()[0].skippedHidden >= 1, true);

  env.dom.document.setHidden(false);
  await env.flush();
  assert.equal(runs, 1, '恢复可见应立即补跑一次，不等下一个周期');
});

test('pauseWhenHidden=false 时隐藏页仍轮询', async () => {
  const env = envWithRegistry();
  const tasks = env.sandbox.TaskRegistry.create(env.dom.document, env.sandbox);
  let runs = 0;
  tasks.register('always', { intervalMs: 1000, pauseWhenHidden: false, run: () => { runs++; } });
  tasks.startAll();
  env.dom.document.setHidden(true);
  await env.clock.advanceAsync(2000);
  assert.equal(runs, 2);
});

test('stopAll 后不再触发，且可再次启动', async () => {
  const env = envWithRegistry();
  const tasks = env.sandbox.TaskRegistry.create(env.dom.document, env.sandbox);
  let runs = 0;
  tasks.register('a', { intervalMs: 1000, run: () => { runs++; } });
  tasks.startAll();
  await env.clock.advanceAsync(1000);
  assert.equal(runs, 1);
  tasks.stopAll();
  await env.clock.advanceAsync(5000);
  assert.equal(runs, 1);
  assert.equal(env.clock.pendingCount(), 0, '停止后不得残留定时器');
  tasks.startAll();
  await env.clock.advanceAsync(1000);
  assert.equal(runs, 2);
});

test('单个任务抛错不影响其它任务，并记录错误', () => {
  const env = envWithRegistry();
  const tasks = env.sandbox.TaskRegistry.create(env.dom.document, env.sandbox);
  let ok = 0;
  tasks.register('bad', { intervalMs: 1000, run: () => { throw new Error('boom'); } });
  tasks.register('good', { intervalMs: 1000, run: () => { ok++; } });
  tasks.startAll();
  env.clock.advance(1000);
  assert.equal(ok, 1);
  const bad = tasks.snapshot().find((t) => t.name === 'bad');
  assert.equal(bad.errors, 1);
  assert.equal(bad.lastError, 'boom');
});

test('异步任务 rejection 被吞掉并计数，不产生未处理拒绝', async () => {
  const env = envWithRegistry();
  const tasks = env.sandbox.TaskRegistry.create(env.dom.document, env.sandbox);
  tasks.register('bad', { intervalMs: 1000, run: async () => { throw new Error('async boom'); } });
  tasks.startAll();
  await tasks.trigger('bad');
  const bad = tasks.snapshot().find((t) => t.name === 'bad');
  assert.equal(bad.errors, 1);
  assert.equal(bad.running, false);
});

test('未 startAll 时 trigger 不执行', async () => {
  const env = envWithRegistry();
  const tasks = env.sandbox.TaskRegistry.create(env.dom.document, env.sandbox);
  let runs = 0;
  tasks.register('a', { intervalMs: 1000, run: () => { runs++; } });
  assert.equal(await tasks.trigger('a'), 'not-started');
  assert.equal(runs, 0);
});

test('start/stop 单个任务', () => {
  const env = envWithRegistry();
  const tasks = env.sandbox.TaskRegistry.create(env.dom.document, env.sandbox);
  let runs = 0;
  tasks.register('a', { intervalMs: 1000, run: () => { runs++; } });
  tasks.register('b', { intervalMs: 1000, run: () => {} });
  tasks.startAll();
  assert.equal(tasks.stop('a'), true);
  env.clock.advance(1000);
  assert.equal(runs, 0);
  assert.equal(tasks.start('a'), true);
  env.clock.advance(1000);
  assert.equal(runs, 1);
});
