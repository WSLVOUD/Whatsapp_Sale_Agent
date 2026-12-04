'use strict';

/**
 * Phase 34.2 · TaskRegistry 生命周期加固测试（enabled / generation）。
 *
 * 覆盖计划要求的 9 个场景：stop 后隐藏恢复、stop 后手动 trigger、
 * start 恢复、stopAll 后恢复页面、快速 stop/start、同名多次注册、
 * 异步未完成再次触发、页面销毁后异步返回、catchUpOnVisible × pauseWhenHidden。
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

test('stop 后页面隐藏再恢复：任务不会被复活', async () => {
  const env = envWithRegistry();
  const tasks = env.sandbox.TaskRegistry.create(env.dom.document, env.sandbox);
  let runs = 0;
  tasks.register('a', { intervalMs: 1000, run: () => { runs++; } });
  tasks.startAll();
  await env.clock.advanceAsync(1000);
  assert.equal(runs, 1);

  tasks.stop('a');
  env.dom.document.setHidden(true);
  env.dom.document.setHidden(false);
  await env.clock.advanceAsync(3000);
  assert.equal(runs, 1, 'stop 之后恢复可见不得重新触发');
  assert.equal(tasks.snapshot()[0].enabled, false);
});

test('stop 后手动 trigger 被拒绝，且不执行 run', async () => {
  const env = envWithRegistry();
  const tasks = env.sandbox.TaskRegistry.create(env.dom.document, env.sandbox);
  let runs = 0;
  tasks.register('a', { intervalMs: 1000, run: () => { runs++; } });
  tasks.startAll();
  tasks.stop('a');
  assert.equal(await tasks.trigger('a'), 'disabled');
  assert.equal(runs, 0);
  assert.equal(tasks.snapshot()[0].skippedDisabled >= 1, true);
});

test('triggerForced 可显式绕过 disabled（独立接口表达意图）', async () => {
  const env = envWithRegistry();
  const tasks = env.sandbox.TaskRegistry.create(env.dom.document, env.sandbox);
  let runs = 0;
  tasks.register('a', { intervalMs: 1000, run: () => { runs++; } });
  tasks.startAll();
  await env.clock.advanceAsync(1000);
  tasks.stop('a');
  const result = await tasks.triggerForced('a');
  assert.equal(result, 'done');
  assert.equal(runs, 2);
});

test('start 后恢复正常调度', async () => {
  const env = envWithRegistry();
  const tasks = env.sandbox.TaskRegistry.create(env.dom.document, env.sandbox);
  let runs = 0;
  tasks.register('a', { intervalMs: 1000, run: () => { runs++; } });
  tasks.startAll();
  tasks.stop('a');
  tasks.start('a');
  await env.clock.advanceAsync(2000);
  assert.equal(runs, 2);
  assert.equal(tasks.isEnabled('a'), true);
});

test('stopAll 后恢复页面：不重新启动任何任务', async () => {
  const env = envWithRegistry();
  const tasks = env.sandbox.TaskRegistry.create(env.dom.document, env.sandbox);
  let runs = 0;
  tasks.register('a', { intervalMs: 1000, catchUpOnVisible: true, run: () => { runs++; } });
  tasks.startAll();
  await env.clock.advanceAsync(1000);
  tasks.stopAll();
  env.dom.document.setHidden(true);
  env.dom.document.setHidden(false);
  await env.clock.advanceAsync(3000);
  assert.equal(runs, 1);
  assert.equal(env.clock.pendingCount(), 0);
});

test('快速 stop/start 不产生重复定时器', async () => {
  const env = envWithRegistry();
  const tasks = env.sandbox.TaskRegistry.create(env.dom.document, env.sandbox);
  let runs = 0;
  tasks.register('a', { intervalMs: 1000, run: () => { runs++; } });
  tasks.startAll();
  for (let i = 0; i < 5; i++) { tasks.stop('a'); tasks.start('a'); }
  assert.equal(env.clock.pendingCount(), 1, '只允许一个 interval');
  await env.clock.advanceAsync(2000);
  assert.equal(runs, 2);
});

test('多次注册同名任务只保留第一个定义', () => {
  const env = envWithRegistry();
  const tasks = env.sandbox.TaskRegistry.create(env.dom.document, env.sandbox);
  tasks.register('a', { intervalMs: 1000, run: () => {} });
  tasks.register('a', { intervalMs: 9999, run: () => {} });
  assert.equal(tasks.size, 1);
  assert.equal(tasks.snapshot()[0].intervalMs, 1000);
});

test('异步任务未完成时再次触发被跳过', async () => {
  const env = envWithRegistry();
  const tasks = env.sandbox.TaskRegistry.create(env.dom.document, env.sandbox);
  const d = defer();
  let runs = 0;
  tasks.register('a', { intervalMs: 1000, run: () => { runs++; return d.promise; } });
  tasks.startAll();
  const first = tasks.trigger('a');
  assert.equal(await tasks.trigger('a'), 'skipped');
  d.resolve();
  await first;
  assert.equal(runs, 1);
});

test('页面销毁后异步任务返回：结果标记为 stale', async () => {
  const env = envWithRegistry();
  const tasks = env.sandbox.TaskRegistry.create(env.dom.document, env.sandbox);
  const d = defer();
  let ctxRef = null;
  tasks.register('a', { intervalMs: 1000, run: (ctx) => { ctxRef = ctx; return d.promise; } });
  tasks.startAll();
  const p = tasks.trigger('a');
  assert.equal(ctxRef.isCurrent(), true);
  tasks.stopAll();                          // 模拟页面销毁
  assert.equal(ctxRef.isCurrent(), false, '销毁后运行中的任务不再是 current');
  d.resolve();
  const result = await p;
  assert.equal(result, 'stale');
  assert.equal(tasks.snapshot()[0].staleResults, 1);
});

test('catchUpOnVisible 与 pauseWhenHidden 组合', async () => {
  const env = envWithRegistry();
  const tasks = env.sandbox.TaskRegistry.create(env.dom.document, env.sandbox);
  let hiddenRuns = 0;
  let fullRuns = 0;
  tasks.register('paused', {
    intervalMs: 1000, pauseWhenHidden: true, catchUpOnVisible: true,
    run: () => { hiddenRuns++; },
  });
  tasks.register('always', {
    intervalMs: 1000, pauseWhenHidden: false, catchUpOnVisible: false,
    run: () => { fullRuns++; },
  });
  tasks.startAll();

  env.dom.document.setHidden(true);
  await env.clock.advanceAsync(2000);
  assert.equal(hiddenRuns, 0, '暂停型隐藏时不应运行');
  assert.equal(fullRuns, 2, '非暂停型隐藏时照常运行');

  env.dom.document.setHidden(false);
  await env.flush();
  assert.equal(hiddenRuns, 1, '恢复可见立即补跑一次（catchUpOnVisible）');
});
