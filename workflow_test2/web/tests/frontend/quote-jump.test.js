'use strict';

/**
 * Phase 35 · 点击引用条跳转。
 *
 * 锁定的 Bug：引用**自己发出的**消息时跳不过去，只弹
 * 「引用的原消息不在当前聊天记录里」，而引用客户的消息正常。
 *
 * 根因：`jumpToQuotedMessage()` 看到引用条带前缀（"Me: ..." / "客户名: ..."）
 * 就一律假设引的是**对方**的消息（role 取反），所以 "Me:" 永远找不到。
 */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const { createEnv, FRONTEND_DIR } = require('./harness/env');

function load() {
  return createEnv({ scripts: ['js/customer-state.js', 'js/utils.js'], idb: false, globals: {} });
}

test('引用条前缀能判断是哪一侧说的', () => {
  const e = load();
  assert.equal(e.eval(`quotePrefixSide('Me: Appreciate it, Mike')`), 'ai');
  assert.equal(e.eval(`quotePrefixSide('我: 收到')`), 'ai');
  assert.equal(e.eval(`quotePrefixSide('Customer: 多少钱')`), 'user');
  assert.equal(e.eval(`quotePrefixSide('客户: 多少钱')`), 'user');
  assert.equal(e.eval(`quotePrefixSide('MIKE: shadow test')`), 'user');
});

test('没有前缀时返回空（交给原来的"取相反一侧"逻辑）', () => {
  const e = load();
  assert.equal(e.eval(`quotePrefixSide('Just a plain quoted text')`), '');
  assert.equal(e.eval(`quotePrefixSide('')`), '');
});

test('客户端引用条经过本地化后仍然是 "Me:"，不会退化', () => {
  const e = load();
  // localizeQuoteLabel 把 "Me:" 保留为 "Me:"，这就是点击时看到的前缀
  assert.equal(e.eval(`localizeQuoteLabel('Me: hi there', '861@c.us')`), 'Me: hi there');
  assert.equal(e.eval(`quotePrefixSide(localizeQuoteLabel('Me: hi there', '861@c.us'))`), 'ai');
});

test('静态检查：跳转逻辑使用 quotePrefixSide，而不是一律取反', () => {
  const text = fs.readFileSync(path.join(FRONTEND_DIR, 'js/app.js'), 'utf8');
  assert.ok(text.includes('quotePrefixSide(target)'),
    'app.js 的 jumpToQuotedMessage 必须用 quotePrefixSide 判断引用的是哪一侧');
});
