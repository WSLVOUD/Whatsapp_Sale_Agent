'use strict';

/**
 * Phase 34.4 · 统一消息模型测试。
 *
 * 覆盖：四条来源的字段映射、主键与 msg_id 关系、归属推导、
 *       去重/合并的安全边界（不同真实 msg_id 永不合并）。
 */
const test = require('node:test');
const assert = require('node:assert/strict');

const { createEnv } = require('./harness/env');

function model() {
  const env = createEnv({ scripts: ['js/message-model.js'], dom: false, idb: false });
  return env.sandbox.MessageModel;
}

test('normalize：WS 来源字段完整且 recipient 明确', () => {
  const M = model();
  const m = M.normalize({ msg_id: 'w1', chat: 'hi', role: 'agent', time: '2026-11-26 10:00:00' },
    { source: 'ws', phone: '111', recipient: 'elian.zhu' });
  assert.equal(m.id, 'w1');
  assert.equal(m.msg_id, 'w1');
  assert.equal(m.conversation_id, '111+elian.zhu');
  assert.equal(m.recipient, 'elian.zhu');
  assert.equal(m.source, 'ws');
  assert.equal(m.status, 'sent');
  assert.equal(m.local, false);
  assert.ok(m.timestamp > 0);
});

test('normalize：Cursor 来源优先用 msgid 作主键（与 WS 一致）', () => {
  const M = model();
  const m = M.normalize({ id: 'srv-9', msg_id: 'w9', chat: 'x', role: 'user' },
    { source: 'cursor', phone: '111', recipient: 'elian.zhu' });
  assert.equal(m.id, 'w9');
  assert.equal(m.msg_id, 'w9');
  assert.equal(m.status, 'received');
});

test('normalize：无 msg_id 时生成稳定结构并保留来源', () => {
  const M = model();
  const m = M.normalize({ chat: 'x', role: 'user', time: '2026-11-26 10:00:00' },
    { source: 'pull', phone: '111', recipient: 'elian.zhu' });
  assert.ok(m.id.startsWith('srv_'));
  assert.equal(m.msg_id, '');
  assert.equal(m.recipient, 'elian.zhu');
});

test('normalize：本地乐观消息带 local_action_id 和 pending 状态', () => {
  const M = model();
  const m = M.normalize({ id: 'local_1', chat: 'hi', role: 'agent', local: true },
    { source: 'local', phone: '111', recipient: 'elian.zhu' });
  assert.equal(m.local, true);
  assert.equal(m.local_action_id, 'local_1');
  assert.equal(m.status, 'pending');
  assert.equal(m.id, 'local_1');
});

test('normalize：归属可从 conversation_id 推导', () => {
  const M = model();
  const m = M.normalize({ chat: 'x', role: 'user', conversation_id: '111+johnny' },
    { source: 'pull', phone: '111' });
  assert.equal(m.recipient, 'johnny');
});

test('identityOf：优先 msg_id', () => {
  const M = model();
  assert.equal(M.identityOf({ msg_id: 'w1', id: 'local_1' }), 'w1');
  assert.equal(M.identityOf({ msg_id: '', id: 'local_1' }), 'local_1');
  assert.equal(M.identityOf(null), '');
});

test('canMerge：同一 msg_id 才允许合并', () => {
  const M = model();
  const a = M.normalize({ msg_id: 'w1', chat: 'x', role: 'agent' }, { source: 'ws', phone: '1', recipient: 'r' });
  const b = M.normalize({ msg_id: 'w1', chat: 'x', role: 'agent' }, { source: 'pull', phone: '1', recipient: 'r' });
  assert.equal(M.canMerge(a, b), true);
});

test('canMerge：不同真实 msg_id 即使正文相同也绝不合并', () => {
  const M = model();
  const a = M.normalize({ msg_id: 'w1', chat: '1', role: 'user' }, { source: 'ws', phone: '1', recipient: 'r' });
  const b = M.normalize({ msg_id: 'w2', chat: '1', role: 'user' }, { source: 'ws', phone: '1', recipient: 'r' });
  assert.equal(M.canMerge(a, b), false);
});

test('canMerge：本地乐观消息与可证明的回显可合并', () => {
  const M = model();
  const local = M.normalize({ id: 'local_1', chat: 'hi', role: 'agent', local: true, time: '2026-11-26 10:00:00' },
    { source: 'local', phone: '1', recipient: 'r' });
  const echo = M.normalize({ msg_id: 'w1', chat: 'hi', role: 'agent', time: '2026-11-26 10:00:03' },
    { source: 'ws', phone: '1', recipient: 'r' });
  assert.equal(M.canMerge(local, echo), true);
});

test('canMerge：时间差超过 5 分钟不合并（无法证明关联）', () => {
  const M = model();
  const local = M.normalize({ id: 'local_1', chat: 'hi', role: 'agent', local: true, time: '2026-11-26 09:00:00' },
    { source: 'local', phone: '1', recipient: 'r' });
  const echo = M.normalize({ msg_id: 'w1', chat: 'hi', role: 'agent', time: '2026-11-26 10:00:00' },
    { source: 'ws', phone: '1', recipient: 'r' });
  assert.equal(M.canMerge(local, echo), false);
});

test('canMerge：两条真实无 msg_id 消息不合并', () => {
  const M = model();
  const a = M.normalize({ id: 'a', chat: 'same', role: 'user', time: '2026-11-26 10:00:00' },
    { source: 'pull', phone: '1', recipient: 'r' });
  const b = M.normalize({ id: 'b', chat: 'same', role: 'user', time: '2026-11-26 10:00:00' },
    { source: 'pull', phone: '1', recipient: 'r' });
  assert.equal(M.canMerge(a, b), false);
});

test('toMs 兼容秒/毫秒/字符串', () => {
  const M = model();
  assert.equal(M.toMs(1700000000000), 1700000000000);
  assert.equal(M.toMs(1700000000), 1700000000);
  assert.ok(M.toMs('2026-11-26 10:00:00') > 0);
  assert.ok(M.toMs(null) > 0);
});
