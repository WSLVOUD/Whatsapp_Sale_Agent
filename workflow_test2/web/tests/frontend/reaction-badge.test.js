'use strict';

/**
 * Phase 35 · 客户对业务消息发表情（reaction）要显示在对应气泡上。
 * 锁契约：历史渲染、实时渲染、WS 更新三处都不能丢。
 */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const JS = path.resolve(__dirname, '..', '..', 'frontend', 'js');
const APP = fs.readFileSync(path.join(JS, 'app.js'), 'utf8');
const WS = fs.readFileSync(path.join(JS, 'websocket.js'), 'utf8');
const DB = fs.readFileSync(path.join(JS, 'chatdb.js'), 'utf8');

test('历史渲染显示 chat-reaction', () => {
  assert.match(APP, /msg\.reaction/);
  assert.match(APP, /class="chat-reaction"/);
});

test('实时渲染/WS 更新显示 reaction', () => {
  assert.match(WS, /msg\.reaction/);
  assert.match(WS, /message_reaction/);
  assert.match(WS, /function handleMessageReaction/);
  assert.match(WS, /chat-reaction/);
});

test('缓存保留 reaction，刷新后不丢', () => {
  assert.match(DB, /reaction: msg\.reaction/);
});
