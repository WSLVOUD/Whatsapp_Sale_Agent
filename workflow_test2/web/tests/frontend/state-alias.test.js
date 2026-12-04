'use strict';

/**
 * Phase 33 追加 · 状态对象 window 别名回归测试。
 *
 * 背景：followup.js 用 `window.AI_SWITCH` 判断后立刻更新按钮状态，
 * ai-switch.js 用 `window.FOLLOWUP` 判断“已生效的 Agent”。
 * 这两个对象以前只声明了词法常量，window 上不存在，导致分支永远走不到。
 * 本测试锁定：window 别名必须存在，且与词法变量是同一个对象（互相修改可见）。
 */
const test = require('node:test');
const assert = require('node:assert/strict');

const { createEnv } = require('./harness/env');

function load() {
  return createEnv({
    scripts: ['js/ai-switch.js', 'js/followup.js'],
    idb: false,
    globals: { BASE_URL: 'http://127.0.0.1:6103', RECIPIENT: 'elian.zhu' },
  });
}

test('window.AI_SWITCH 指向同一个 AI_SWITCH 对象', () => {
  const env = load();
  assert.equal(typeof env.sandbox.AI_SWITCH, 'object');
  assert.equal(env.sandbox.AI_SWITCH, env.eval('AI_SWITCH'));
});

test('window.FOLLOWUP 指向同一个 FOLLOWUP 对象', () => {
  const env = load();
  assert.equal(typeof env.sandbox.FOLLOWUP, 'object');
  assert.equal(env.sandbox.FOLLOWUP, env.eval('FOLLOWUP'));
});

test('通过词法变量改状态，window 别名可见（反之亦然）', () => {
  const env = load();
  env.eval('AI_SWITCH.on = true; AI_SWITCH.phone = "111";');
  assert.equal(env.sandbox.AI_SWITCH.on, true);
  assert.equal(env.sandbox.AI_SWITCH.phone, '111');

  env.sandbox.FOLLOWUP.mode = 'followup';
  assert.equal(env.eval('FOLLOWUP.mode'), 'followup');
});

test('followup.js 的 window.AI_SWITCH 判断现在为真', () => {
  const env = load();
  // 模拟 followup.js 切换 Agent 成功后的分支条件
  env.sandbox.AI_SWITCH.on = false;
  assert.equal(!!env.sandbox.AI_SWITCH, true);
  env.sandbox.AI_SWITCH.on = true;
  assert.equal(env.eval('AI_SWITCH.on'), true);
});

test('ai-switch.js 的 window.FOLLOWUP 判断现在为真', () => {
  const env = load();
  env.sandbox.FOLLOWUP.mode = 'post_deal';
  assert.equal(env.sandbox.FOLLOWUP.mode, 'post_deal');
});
