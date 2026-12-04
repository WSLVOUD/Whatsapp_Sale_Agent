'use strict';

/**
 * Phase 36 v2 · 自动捞起开关（前端）。
 *
 * 契约：
 *  - 数量只接受 1–20 的整数；
 *  - 按钮文案随开关变化：「开（下次 MM-DD HH:MM）」/「关」；
 *  - index.html 顶部有按钮、脚本版本号已提升。
 */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const { createEnv, FRONTEND_DIR } = require('./harness/env');

function makeEnv() {
  const env = createEnv({
    scripts: ['js/auto-claim.js'],
    dom: true,
    idb: false,
    globals: {
      RECIPIENT: 'ethan.dai',
      apiFetch: async () => ({ ok: true, json: async () => ({}) }),
    },
  });
  env.sandbox.document.mount('autoClaimBtn', { tag: 'button', html: '🎣 自动捞起：关' });
  return env;
}

test('数量必须是 1–20 的整数', () => {
  const parse = makeEnv().sandbox.AutoClaimHelpers.parseCount;

  assert.equal(parse('5', 20).ok, true);
  assert.equal(parse('5', 20).value, 5);
  assert.equal(parse(' 7 ', 20).value, 7);
  assert.equal(parse('20', 20).ok, true);

  for (const bad of ['', '0', '21', '-1', 'abc', '3.5', null, undefined]) {
    const out = parse(bad, 20);
    assert.equal(out.ok, false, `${String(bad)} 应该被拒绝`);
    assert.ok(out.error, '拒绝时必须带原因');
  }
});

test('下次执行时间去掉年份', () => {
  const fmt = makeEnv().sandbox.AutoClaimHelpers.formatNext;
  assert.equal(fmt('2026-12-01 16:25'), '12-01 16:25');
  assert.equal(fmt(''), '');
  assert.equal(fmt(null), '');
});

test('按钮文案：开启显示下次时间，关闭显示「关」', () => {
  const label = makeEnv().sandbox.AutoClaimHelpers.buttonLabel;
  const on = label({ enabled: true, next_at: '2026-12-01 16:25' });
  assert.match(on, /自动捞起：开/);
  assert.match(on, /下次 12-01 16:25/);
  assert.match(label({ enabled: false, next_at: '2026-12-01 16:25' }), /自动捞起：关/);
});

test('applySettings 更新按钮样式与文案', () => {
  const env = makeEnv();
  env.eval(`AutoClaim.applySettings({enabled: true, next_at: '2026-12-01 16:25', count: 5})`);
  const btn = env.sandbox.document.getElementById('autoClaimBtn');
  assert.match(btn.textContent, /自动捞起：开/);
  assert.match(btn.textContent, /12-01 16:25/);

  env.eval(`AutoClaim.applySettings({enabled: false, count: 5})`);
  assert.match(btn.textContent, /自动捞起：关/);
});

test('受限账号（allowed=false）隐藏按钮', () => {
  const env = makeEnv();
  env.eval(`AutoClaim.applySettings({allowed: false, enabled: false, count: 5})`);
  const btn = env.sandbox.document.getElementById('autoClaimBtn');
  assert.equal(btn.style.display, 'none', 'sam 这类账号不能留可点入口');

  env.eval(`AutoClaim.applySettings({allowed: true, enabled: false, count: 5})`);
  assert.equal(btn.style.display, '', '允许的账号要恢复显示');
  assert.match(btn.textContent, /自动捞起：关/);
});

test('静态检查：按钮在顶部、脚本已引入且版本已提升', () => {
  const html = fs.readFileSync(path.join(FRONTEND_DIR, 'index.html'), 'utf8');
  assert.ok(html.includes('id="autoClaimBtn"'), '顶部必须有自动捞起按钮');
  const btnAt = html.indexOf('id="autoClaimBtn"');
  const aiAt = html.indexOf('id="aiAlertBtn"');
  assert.ok(btnAt > 0 && aiAt > btnAt, '按钮应在 AI 提醒左侧');
  assert.match(html.slice(btnAt, btnAt + 260), /display:\s*none/,
    '按钮默认隐藏，等接口确认 allowed 后再显示（避免 sam 先看到一闪）');

  const tag = 'js/auto-claim.js?v=20261130-6';
  assert.ok(html.includes(tag), 'index.html 必须引入新版 auto-claim.js');
  const scriptAt = html.indexOf(tag);
  const appAt = html.indexOf('js/app.js?v=20261130-1');
  assert.ok(appAt > 0 && scriptAt > appAt, 'auto-claim.js 应在 app.js 之后加载');
});

test('弹窗里有「自动开启激活客户AI」开关，并随保存提交', () => {
  const js = fs.readFileSync(path.join(FRONTEND_DIR, 'js', 'auto-claim.js'), 'utf8');
  assert.ok(js.includes('id="autoActivationEnabled"'), '缺少激活客户AI 开关');
  assert.ok(js.includes('id="autoActivationToggle"'), '缺少激活客户AI 卡片');
  assert.ok(js.includes('自动开启激活客户AI'), '缺少开关文案');
  assert.ok(js.includes('auto_activation: !!(activationBox'), '保存时必须提交勾选值');
  assert.ok(js.includes("settings.auto_activation"), '打开弹窗时要回显已保存状态');
});

test('静态检查：开关是滑动开关（有样式与结构）', () => {
  const js = fs.readFileSync(path.join(FRONTEND_DIR, 'js', 'auto-claim.js'), 'utf8');
  for (const marker of ['ac-toggle', 'ac-toggle-track', 'ac-toggle-knob',
                        'ac-toggle-input']) {
    assert.ok(js.includes(marker), `弹窗必须使用 ${marker} 结构`);
  }

  const css = fs.readFileSync(path.join(FRONTEND_DIR, 'css', 'main.css'), 'utf8');
  for (const marker of ['.ac-toggle-track', '.ac-toggle-knob',
                        '.ac-toggle-input:checked + .ac-toggle-track']) {
    assert.ok(css.includes(marker), `main.css 必须有 ${marker} 样式`);
  }

  const html = fs.readFileSync(path.join(FRONTEND_DIR, 'index.html'), 'utf8');
  assert.ok(html.includes('css/main.css?v=20261130-3'),
    '改了 main.css 必须提升 index.html 的版本号');
});

