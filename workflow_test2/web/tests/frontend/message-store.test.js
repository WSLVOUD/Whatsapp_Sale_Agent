'use strict';

/**
 * Phase 8 · 消息合并/去重回归测试（MessageStore）。
 *
 * 这些规则直接决定"会不会重复显示 / 会不会把两条真实消息误合并"，
 * 属于业务可见行为，整改期间必须保持。
 */
const test = require('node:test');
const assert = require('node:assert/strict');

const { createEnv } = require('./harness/env');

function store() {
  const env = createEnv({ scripts: ['js/message-store.js'], dom: false, idb: false });
  return { env, ms: env.sandbox.MessageStore };
}

function m(over) {
  return Object.assign({
    id: 'm1',
    msg_id: 'wamid.1',
    chat: 'hello',
    role: 'user',
    time: '2026-11-25 10:00:00',
    recipient: 'elian.zhu',
  }, over || {});
}

test('同一真实 msg_id 只保留一条', () => {
  const { ms } = store();
  const out = ms.merge([m(), m({ id: 'dup', chat: 'hello' })], 'elian.zhu');
  assert.equal(out.length, 1);
});

test('两个不同的真实 msg_id 即使正文相同也保留两条', () => {
  const { ms } = store();
  const out = ms.merge([
    m({ id: 'a', msg_id: 'w1', chat: '1' }),
    m({ id: 'b', msg_id: 'w2', chat: '1' }),
  ], 'elian.zhu');
  assert.equal(out.length, 2, '客户连发两条 "1" 必须都显示');
});

test('属于其它业务员的消息不会串进当前会话', () => {
  const { ms } = store();
  const out = ms.merge([
    m({ id: 'a', recipient: 'elian.zhu' }),
    m({ id: 'b', msg_id: 'w2', recipient: 'johnny' }),
  ], 'elian.zhu');
  assert.equal(out.length, 1);
  assert.equal(out[0].id, 'a');
});

test('本地乐观消息在服务端回显到达后被替换', () => {
  const { ms } = store();
  const out = ms.merge([
    { id: 'local_1', chat: 'hi', role: 'ai', time: '2026-11-25 10:00:00', local: true, recipient: 'elian.zhu' },
    { id: 'srv_1', msg_id: 'w9', chat: 'hi', role: 'ai', time: '2026-11-25 10:00:02', recipient: 'elian.zhu' },
  ], 'elian.zhu');
  assert.equal(out.length, 1);
  assert.equal(out[0].msg_id, 'w9');
});

test('本地乐观消息没有回显时保留', () => {
  const { ms } = store();
  const out = ms.merge([
    { id: 'local_1', chat: 'pending', role: 'ai', time: '2026-11-25 10:00:00', local: true, recipient: 'elian.zhu' },
    { id: 'srv_1', msg_id: 'w9', chat: 'other', role: 'ai', time: '2026-11-25 10:00:00', recipient: 'elian.zhu' },
  ], 'elian.zhu');
  assert.equal(out.length, 2);
});

test('无 id 且非本地回显的行保留（不静默合并真实消息）', () => {
  const { ms } = store();
  const out = ms.merge([
    { id: '', chat: 'a', role: 'user', time: '2026-11-25 10:00:00', recipient: 'elian.zhu' },
    { id: '', chat: 'a', role: 'user', time: '2026-11-25 10:00:00', recipient: 'elian.zhu' },
  ], 'elian.zhu');
  assert.equal(out.length, 2);
});

test('重复行合并时保留更完整的文件名/引用字段', () => {
  const { ms } = store();
  const out = ms.merge([
    m({ id: 'a', msg_id: 'w1', filename: '' }),
    m({ id: 'b', msg_id: 'w1', filename: 'report.pdf', quoted_text: 'q' }),
  ], 'elian.zhu');
  assert.equal(out.length, 1);
  assert.equal(out[0].filename, 'report.pdf');
  assert.equal(out[0].quoted_text, 'q');
});

test('空输入安全', () => {
  const { ms } = store();
  assert.equal(ms.merge(null, 'elian.zhu').length, 0);
  assert.equal(ms.merge([], 'elian.zhu').length, 0);
  assert.equal(ms.merge([null, undefined], 'elian.zhu').length, 0);
});
