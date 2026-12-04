'use strict';

/**
 * Phase 36 · 激活客户AI（前端静态契约）。
 *
 * 选择器里新增「⚡ 激活客户AI」：
 *  - 只在激活客户（state=1）可选；
 *  - 切换时不要求确认画像；
 *  - 版本号已提升，浏览器会加载新脚本。
 */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const { FRONTEND_DIR } = require('./harness/env');

function read(rel) {
  return fs.readFileSync(path.join(FRONTEND_DIR, rel), 'utf8');
}

test('左侧客户卡片显示「激活客户AI」，不再显示跟踪反馈AI', () => {
  const js = read('js/customer-list.js');
  assert.ok(js.includes("const _isActivation = _mode === 'activation'"),
    '卡片徽标必须识别 activation');
  assert.ok(js.includes("aiLabel = '激活客户AI'"), '卡片文案必须显示激活客户AI');
  assert.ok(js.includes("aiClass = 'is-activation'"), '卡片必须用独立样式类');
  // 顺序：activation 必须先于 followup 判断，否则 followup_state=1 会抢走
  const actAt = js.indexOf('_isActivation)');
  const folAt = js.indexOf('_followupOn) {', actAt);
  assert.ok(actAt > 0 && folAt > actAt, 'activation 分支必须在 followup 之前');

  const css = read('css/main.css');
  assert.ok(css.includes('.ai-state-badge.is-activation'),
    'main.css 必须有激活客户AI 徽标样式');
});

test('AI 状态轮询不能覆盖激活客户AI 徽标', () => {
  const js = read('js/customer-list.js');
  const paintAt = js.indexOf('function _paintAiBadge');
  assert.ok(paintAt > 0, '缺少 _paintAiBadge');
  assert.ok(js.slice(paintAt, paintAt + 400).includes("is-activation"),
    '_paintAiBadge 必须跳过激活客户徽标');
  const syncAt = js.indexOf('async function syncAiBadges');
  assert.ok(syncAt > 0 && js.slice(syncAt, syncAt + 2600).includes("is-activation"),
    'syncAiBadges 必须跳过激活客户徽标');
});

test('Agent 选择器有「激活客户AI」并带状态门槛', () => {
  const js = read('js/followup.js');
  assert.ok(js.includes("activation: '⚡ 激活客户AI'"), '缺少选项文案');
  assert.ok(js.includes('activationDisabled'), '缺少可选性判断');
  assert.ok(js.includes("mode === 'activation' && _customerStateFollow(phone) !== 1"),
    '切到激活客户AI 时必须校验 state=1');
});

test('AI 标签与计划刷新覆盖 activation', () => {
  const js = read('js/ai-switch.js');
  assert.ok(js.includes("activation: '激活客户AI'"), 'AI 开关标签缺少 activation');
  assert.ok(js.includes("_want === 'followup' || _want === 'activation'"),
    '激活客户AI 也要刷新跟进计划');
});

test('index.html 版本号已提升', () => {
  const html = read('index.html');
  assert.ok(html.includes('js/followup.js?v=20261130-3'), 'followup.js 版本未提升');
  assert.ok(html.includes('js/customer-list.js?v=20261130-2'), 'customer-list.js 版本未提升');
  assert.ok(html.includes('css/main.css?v=20261130-3'), 'main.css 版本未提升');
  assert.ok(html.includes('js/ai-switch.js?v=20261130-1'), 'ai-switch.js 版本未提升');
});
