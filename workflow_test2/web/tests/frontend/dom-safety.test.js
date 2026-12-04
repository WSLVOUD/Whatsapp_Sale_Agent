'use strict';

/**
 * Phase 7 · DOM 安全策略测试。
 *
 * 覆盖：完整 HTML 转义（含引号）、URL 协议白名单、textContent 写入、
 *       以及"转义后不可能再形成标签/属性逃逸"的性质断言。
 */
const test = require('node:test');
const assert = require('node:assert/strict');

const { createEnv } = require('./harness/env');

function safeEnv() {
  return createEnv({
    scripts: ['js/dom-safe.js', 'js/utils.js'],
    idb: false,
  });
}

test('escapeHtml 转义 & < > " \'', () => {
  const env = safeEnv();
  const out = env.sandbox.DomSafe.escapeHtml('<a href="x" \'y\'>&</a>');
  assert.equal(out, '&lt;a href=&quot;x&quot; &#39;y&#39;&gt;&amp;&lt;/a&gt;');
  assert.doesNotMatch(out, /[<>"']/);
});

test('escapeHtml 容忍 null/undefined/数字，不再抛错', () => {
  const env = safeEnv();
  const e = env.sandbox.DomSafe.escapeHtml;
  assert.equal(e(null), '');
  assert.equal(e(undefined), '');
  assert.equal(e(0), '0');
  assert.equal(e(42), '42');
});

test('攻击载荷转义后不包含可执行标签', () => {
  const env = safeEnv();
  const e = env.sandbox.DomSafe.escapeHtml;
  const payload = '<img src=x onerror="alert(document.cookie)">';
  const out = e(payload);
  assert.doesNotMatch(out, /<img/i);
  assert.doesNotMatch(out, /onerror="/i, '引号必须被转义，不能形成属性');
});

test('引号逃逸载荷被封闭在属性内', () => {
  const env = safeEnv();
  const e = env.sandbox.DomSafe.escapeHtml;
  const name = 'x" onmouseover="alert(1)';
  const html = `<span title="${e(name)}">${e(name)}</span>`;
  // 只应存在 title 这一对引号
  assert.equal((html.match(/"/g) || []).length, 2);
  assert.match(html, /title="x&quot; onmouseover=&quot;alert\(1\)"/);
});

test('utils.escapeHtml 与 DomSafe 行为一致（统一转义实现）', () => {
  const env = safeEnv();
  const payload = `<b>"x"&'y'</b>`;
  assert.equal(env.sandbox.escapeHtml(payload), env.sandbox.DomSafe.escapeHtml(payload));
});

test('safeUrl 只放行 http(s)/相对/mailto/tel', () => {
  const env = safeEnv();
  const u = env.sandbox.DomSafe.safeUrl;
  assert.equal(u('https://example.com/a?b=1'), 'https://example.com/a?b=1');
  assert.equal(u('http://example.com'), 'http://example.com');
  assert.equal(u('//cdn.example.com/x.png'), '//cdn.example.com/x.png');
  assert.equal(u('/images/a.jpg'), '/images/a.jpg');
  assert.equal(u('./a.jpg'), './a.jpg');
  assert.equal(u('mailto:a@b.com'), 'mailto:a@b.com');
  assert.equal(u('tel:+861'),
    'tel:+861');
  assert.equal(u('  https://a/b  '), 'https://a/b');
});

test('safeUrl 拒绝脚本类协议', () => {
  const env = safeEnv();
  const u = env.sandbox.DomSafe.safeUrl;
  for (const bad of [
    'javascript:alert(1)',
    ' JavaScript:alert(1)',
    'data:text/html;base64,PHNjcmlwdD4=',
    'vbscript:msgbox(1)',
    'file:///etc/passwd',
    'chrome://settings',
    '',
    null,
    undefined,
  ]) {
    assert.equal(u(bad), '', `必须拒绝：${bad}`);
  }
});

test('isHttpUrl 判定', () => {
  const env = safeEnv();
  const f = env.sandbox.DomSafe.isHttpUrl;
  assert.equal(f('https://a'), true);
  assert.equal(f('http://a'), true);
  assert.equal(f('//a'), false);
  assert.equal(f('javascript:x'), false);
  assert.equal(f(''), false);
});

test('text() 只写 textContent，不解析 HTML', () => {
  const env = safeEnv();
  const el = env.dom.document.createElement('div');
  env.sandbox.DomSafe.text(el, '<img src=x onerror=alert(1)>');
  assert.equal(el.textContent, '<img src=x onerror=alert(1)>');
  assert.equal(el.innerHTML, '');
});
