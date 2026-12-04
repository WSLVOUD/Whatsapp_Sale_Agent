'use strict';

/**
 * Phase 35 · 全局聊天搜索：当前业务员名下所有客户。
 * 这里锁契约，避免以后只改单客户搜索、把全局入口/跨客户跳转改丢。
 */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const FRONTEND = path.resolve(__dirname, '..', '..', 'frontend');
const HTML = fs.readFileSync(path.join(FRONTEND, 'index.html'), 'utf8');
const JS = fs.readFileSync(path.join(FRONTEND, 'js', 'chat-search.js'), 'utf8');

test('全局搜索只放在搜索弹窗内，外部不再有单独按钮', () => {
  assert.doesNotMatch(HTML, /id="globalChatSearchBtn"/, '外部不应再保留全局搜索按钮');
  assert.match(HTML, /id="chatSearchBtn"/, '仍保留一个聊天搜索入口');
  assert.match(JS, /id="chatSearchAll"/, '弹窗内缺少全部客户开关');
});

test('没选客户时也能打开搜索，并自动进入全部客户模式', () => {
  assert.match(JS, /startGlobal = \!\!\(options && options\.global\) \|\| !phone/,
    '没有当前客户时应自动按全局模式打开');
});

test('全局搜索调用 /db/search_chat_all，且只传当前业务员 recipient', () => {
  assert.match(JS, /search_chat_all\?recipient=/);
  assert.match(JS, /encodeURIComponent\(RECIPIENT\)/);
});

test('全局结果点击会切到对应客户再跳转', () => {
  assert.match(JS, /switchToCustomer\(msg\.phone_number/);
  assert.match(JS, /selectCustomer\(target, phoneNumber\)/);
  assert.match(JS, /jumpToMsg\(/);
});
