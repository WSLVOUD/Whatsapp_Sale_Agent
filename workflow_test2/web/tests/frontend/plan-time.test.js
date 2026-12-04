'use strict';

/**
 * 计划面板：待发送步骤只展示第一条的时间（下一步发送时间），
 * 其余待发送步骤不逐条显示系统排期时间。
 */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const { FRONTEND_DIR } = require('./harness/env');

const js = fs.readFileSync(path.join(FRONTEND_DIR, 'js', 'templates.js'), 'utf8');

test('计划条目支持隐藏时间参数', () => {
  assert.ok(js.includes('function _planItemHtml(p, idx, openByDefault, planKey, showWhen)'),
    '缺少 showWhen 参数');
  assert.ok(js.includes("showWhen === false ? '' :"), 'showWhen=false 时不应输出时间');
});

test('待发送只给第一条传时间，其余隐藏', () => {
  assert.ok(js.includes('pendingSorted'), '待发送应按时间升序排列');
  assert.ok(js.includes('_planItemHtml(p, i, open, k, i === 0)'),
    '只有第一条待发送步骤展示时间');
  const sortedAt = js.indexOf('pendingSorted.map');
  assert.ok(sortedAt > 0, '待发送分组必须使用排序后的列表');
});

test('待发送标题行显示剩余额度，与待发送同字号', () => {
  assert.ok(js.includes('ai-plan-quota'), '缺少剩余额度元素');
  assert.ok(js.includes("'剩余额度 ' + Number(quotaLeft) + ' 条</span>'"), '缺少剩余额度文案');
  assert.ok(js.includes('data.quota_left'), '加载计划时要使用后端返回的额度');

  const css = fs.readFileSync(path.join(FRONTEND_DIR, 'css', 'main.css'), 'utf8');
  assert.ok(css.includes('.ai-plan-quota'), '缺少额度样式');
  assert.ok(/\.ai-plan-quota\s*\{[^}]*font-size:\s*11px/.test(css),
    '额度文字必须与「待发送 N 条」同字号（11px）');
});

test('index.html 版本号已提升', () => {
  const html = fs.readFileSync(path.join(FRONTEND_DIR, 'index.html'), 'utf8');
  assert.ok(html.includes('js/templates.js?v=20261130-3'), 'templates.js 版本未提升');
  assert.ok(html.includes('js/customer-list-loader.js?v=20261130-2'),
    'customer-list-loader.js 版本未提升');
});
