'use strict';

/**
 * Phase 35 · 聊天气泡头像文字。
 *
 * 需求（2026-11-27）：
 *   1. 群消息用发送者 WhatsApp 名字的首字母当头像；
 *   2. 每个客户都要有标记：有名字用名字，没名字用手机号。
 *
 * 原来的实现只对「有 sender_name 的群成员」生效，单聊与没有发送者名字的频道
 * 一律退化成 👤，所以客户看起来"没有头像"。
 */
const test = require('node:test');
const assert = require('node:assert/strict');

const { createEnv } = require('./harness/env');

function setup(customers) {
  const env = createEnv({
    scripts: ['js/customer-state.js', 'js/utils.js'],
    idb: false,
    globals: { currentState: 0 },
  });
  if (customers) env.eval(`customers = ${JSON.stringify(customers)};`);
  return env;
}

test('群消息：用发送者名字首字母（名字尾部的号码不影响）', () => {
  const e = setup();
  assert.equal(e.eval(`getAvatarLabel('120363@newsletter', 'Mary Jane (8613800000000)')`), 'Mary Jane');
  assert.equal(e.eval(`getAvatarChar('120363@newsletter', 'Mary Jane (8613800000000)')`), 'M');
});

test('单聊：用客户名字（别名 → pushname）', () => {
  const e = setup([{ phone_number: '8613800000001@c.us', pushname: 'Chef Gopi' }]);
  assert.equal(e.eval(`getAvatarLabel('8613800000001@c.us', '')`), 'Chef Gopi');
  assert.equal(e.eval(`getAvatarChar('8613800000001@c.us', '')`), 'C');

  e.eval(`localStorage.setItem('alias_8613800000001@c.us', '老张');`);
  assert.equal(e.eval(`getAvatarChar('8613800000001@c.us', '')`), '老');
});

test('没有名字：标记手机号（并去掉 @c.us / @lid / @newsletter 后缀）', () => {
  const e = setup();
  assert.equal(e.eval(`formatPhoneForDisplay('8619926823167@c.us')`), '8619926823167');
  assert.equal(e.eval(`formatPhoneForDisplay('160198035554506@lid')`), '160198035554506');
  assert.equal(e.eval(`formatPhoneForDisplay('120363169975121665@newsletter')`), '120363169975121665');

  assert.equal(e.eval(`getAvatarLabel('120363169975121665@newsletter', '')`), '120363169975121665');
  assert.equal(e.eval(`getAvatarChar('120363169975121665@newsletter', '')`), '1');
});

test('中文与 emoji 名字不会被截断成半个字符', () => {
  const e = setup([{ phone_number: 'a@c.us', pushname: '张伟' }]);
  assert.equal(e.eval(`getAvatarChar('a@c.us', '')`), '张');

  const e2 = setup([{ phone_number: 'b@c.us', pushname: '🍀 Lucky' }]);
  assert.equal(e2.eval(`getAvatarChar('b@c.us', '')`), '🍀');
});

test('完全没有信息时兜底成 ?，不会渲染空白头像', () => {
  const e = setup();
  assert.equal(e.eval(`getAvatarLabel('', '')`), '');
  assert.equal(e.eval(`getAvatarChar('', '')`), '?');
});

test('静态检查：两个渲染入口都走统一的头像规则', () => {
  const fs = require('node:fs');
  const path = require('node:path');
  const { FRONTEND_DIR } = require('./harness/env');
  for (const file of ['js/app.js', 'js/websocket.js']) {
    const text = fs.readFileSync(path.join(FRONTEND_DIR, file), 'utf8');
    assert.ok(text.includes('getAvatarChar('), `${file} 必须调用 getAvatarChar()`);
    assert.ok(text.includes('getAvatarLabel('), `${file} 必须调用 getAvatarLabel()`);
  }
});
