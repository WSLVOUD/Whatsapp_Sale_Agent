'use strict';

/**
 * Phase 34.1 · 多账号缓存隔离与归属校验测试。
 *
 * 覆盖计划要求的 8 个场景：
 *  1 A 写话术 / B 读不到
 *  2 B 不能读 A 缓存
 *  3 A/B 切换后消息列表正确
 *  4 无 owner 旧缓存不自动恢复
 *  5 conversation_id 归属不匹配时拒绝读取
 *  6 recipient 不匹配时拒绝写入
 *  7 历史隔离（quarantine）不污染新账号数据
 *  8 所有写入记录最终都带明确 recipient
 */
const test = require('node:test');
const assert = require('node:assert/strict');

const { createEnv } = require('./harness/env');

function env(recipient = 'elian.zhu') {
  return createEnv({
    scripts: ['js/task-registry.js', 'js/chatdb.js'],
    globals: { RECIPIENT: recipient },
  });
}

function msg(over) {
  return Object.assign({
    id: 'm1',
    conversation_id: '111+elian.zhu',
    phone_number: '111',
    chat: 'hello',
    role: 'user',
    time: '2026-11-25 10:00:00',
    timestamp: Date.now(),
    msg_id: 'wamid.1',
    recipient: 'elian.zhu',
  }, over || {});
}

/** 直接写入一条“整改前”的无 owner 记录，模拟历史数据。 */
async function putLegacyScript(e, phone, state) {
  const ChatDB = e.eval('ChatDB');
  await ChatDB.getScriptState('__init__');
  const db = await new Promise((res, rej) => {
    const r = e.sandbox.indexedDB.open('WhatsAppChatCache', 3);
    r.onsuccess = () => res(r.result);
    r.onerror = () => rej(r.error);
  });
  await new Promise((res, rej) => {
    const tx = db.transaction('script_cache', 'readwrite');
    tx.objectStore('script_cache').put(Object.assign({ phone }, state));
    tx.oncomplete = res;
    tx.onerror = () => rej(tx.error);
  });
  db.close();
}

test('1/2. A 写话术缓存，B 读不到', async () => {
  const e = env('elian.zhu');
  const ChatDB = e.eval('ChatDB');
  await ChatDB.saveScriptState('111', { aiText: 'A 的话术' });
  assert.equal((await ChatDB.getScriptState('111')).aiText, 'A 的话术');

  e.sandbox.RECIPIENT = 'johnny';
  assert.equal(await ChatDB.getScriptState('111'), null, 'B 不得读取 A 的话术');
});

test('3. A/B 切换后消息列表各自正确', async () => {
  const e = env('elian.zhu');
  const ChatDB = e.eval('ChatDB');
  await ChatDB.saveMessages([
    msg({ id: 'a1', conversation_id: '111+elian.zhu', recipient: 'elian.zhu' }),
    msg({ id: 'a2', msg_id: 'w2', conversation_id: '111+elian.zhu', recipient: 'elian.zhu' }),
  ]);

  e.sandbox.RECIPIENT = 'johnny';
  await ChatDB.saveMessages([
    msg({ id: 'j1', chat: 'johnny', conversation_id: '111+johnny', recipient: 'johnny' }),
  ]);

  let rows = await ChatDB.getAllMessages('111+johnny');
  assert.equal(rows.length, 1);
  assert.equal(rows[0].id, 'j1');

  e.sandbox.RECIPIENT = 'elian.zhu';
  rows = await ChatDB.getAllMessages('111+elian.zhu');
  assert.equal(rows.length, 2);
  assert.ok(rows.every((r) => r.recipient === 'elian.zhu'));
});

test('4. 无 owner 的旧话术记录不自动恢复', async () => {
  const e = env('elian.zhu');
  const ChatDB = e.eval('ChatDB');
  await putLegacyScript(e, '999', { aiText: 'legacy' });
  assert.equal(await ChatDB.getScriptState('999'), null);
  const marked = await ChatDB.quarantineLegacyScriptStates();
  assert.ok(marked >= 1);
  assert.equal(await ChatDB.getScriptState('999'), null);
});

test('5. conversation_id 归属不匹配时拒绝读取与删除', async () => {
  const e = env('elian.zhu');
  const ChatDB = e.eval('ChatDB');
  await ChatDB.saveMessages([msg({ id: 'x' })]);
  assert.equal((await ChatDB.getAllMessages('111+johnny')).length, 0);
  assert.equal((await ChatDB.getMessages('111+johnny', 30)).length, 0);
  await ChatDB.deleteByConversation('111+johnny');
  assert.equal((await ChatDB.getAllMessages('111+elian.zhu')).length, 1, '别人的删除请求不得影响本账号');
  assert.ok(ChatDB.diagnostics().rejectedReads >= 2);
});

test('6. recipient 不匹配时拒绝写入，记录不落库', async () => {
  const e = env('elian.zhu');
  const ChatDB = e.eval('ChatDB');
  await ChatDB.saveMessage(msg({ id: 'foreign', recipient: 'johnny', conversation_id: '111+johnny' }));
  assert.equal((await ChatDB.getAllMessages('111+johnny')).length, 0);
  assert.equal((await ChatDB.getAllMessages('111+elian.zhu')).length, 0);
  assert.ok(ChatDB.diagnostics().rejectedWrites >= 1);

  // 批量写入同样过滤
  await ChatDB.saveMessages([
    msg({ id: 'ok' }),
    msg({ id: 'bad', recipient: 'johnny', conversation_id: '111+johnny' }),
  ]);
  const rows = await ChatDB.getAllMessages('111+elian.zhu');
  assert.equal(rows.length, 1);
  assert.equal(rows[0].id, 'ok');
});

test('7. 历史隔离不污染新账号已有数据', async () => {
  const e = env('elian.zhu');
  const ChatDB = e.eval('ChatDB');
  await ChatDB.saveMessages([msg({ id: 'keep' })]);
  await putLegacyScript(e, '888', { aiText: 'legacy2' });

  await ChatDB.quarantineLegacyScriptStates();
  const rows = await ChatDB.getAllMessages('111+elian.zhu');
  assert.equal(rows.length, 1);
  assert.equal(rows[0].id, 'keep');
  assert.equal(await ChatDB.getScriptState('888'), null);
});

test('8. 写入记录最终一定带明确 recipient（可从 conversation_id 推导）', async () => {
  const e = env('elian.zhu');
  const ChatDB = e.eval('ChatDB');
  await ChatDB.saveMessage(msg({ id: 'derive', recipient: undefined }));
  const rows = await ChatDB.getAllMessages('111+elian.zhu');
  assert.equal(rows.length, 1);
  assert.equal(rows[0].recipient, 'elian.zhu');

  // 完全无法确定归属 → 拒绝
  await ChatDB.saveMessage({ id: 'ghost', chat: 'x', role: 'user', time: '2026-11-25 10:00:00' });
  const diag = ChatDB.diagnostics();
  assert.ok(diag.rejectedWrites >= 1);
});

test('没有登录账号时拒绝一切读取', async () => {
  const e = env('elian.zhu');
  const ChatDB = e.eval('ChatDB');
  await ChatDB.saveMessages([msg({ id: 'a' })]);
  e.sandbox.RECIPIENT = '';
  assert.equal((await ChatDB.getAllMessages('111+elian.zhu')).length, 0);
  assert.equal(await ChatDB.getScriptState('111'), null);
});
