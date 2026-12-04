'use strict';

/**
 * Phase 6 · IndexedDB 缓存一致性 / 账号隔离测试。
 *
 * 用内存 IndexedDB 替身加载真实的 chatdb.js，验证：
 *  - 写入字段完整（saveMessages 不再丢 recipient/quoted_*）
 *  - 按会话隔离读取
 *  - 话术缓存按账号隔离，并兼容旧的无命名空间记录
 *  - 连接可关闭并重开
 *  - 未读时间戳统计按账号过滤
 */
const test = require('node:test');
const assert = require('node:assert/strict');

const { createEnv } = require('./harness/env');

function dbEnv(recipient = 'elian.zhu') {
  return createEnv({
    scripts: ['js/task-registry.js', 'js/chatdb.js'],
    globals: { RECIPIENT: recipient },
  });
}

/** 直接写入一条“整改前”的无 owner 记录，模拟历史数据。 */
async function putLegacyScript(env, phone, state) {
  const ChatDB = env.eval('ChatDB');
  await ChatDB.getScriptState('__init__');   // 触发建表
  const db = await new Promise((res, rej) => {
    const r = env.sandbox.indexedDB.open('WhatsAppChatCache', 3);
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

function msg(over = {}) {
  return Object.assign({
    id: 'm1',
    conversation_id: '111+elian.zhu',
    phone_number: '111',
    chat: 'hello',
    role: 'user',
    time: '2026-11-25 10:00:00',
    timestamp: 1000,
    msg_id: 'wamid.1',
    recipient: 'elian.zhu',
  }, over);
}

test('saveMessage/getMessages 按会话往返', async () => {
  const env = dbEnv();
  const ChatDB = env.eval('ChatDB');
  const now = Date.now();
  await ChatDB.saveMessage(msg({ timestamp: now }));
  await ChatDB.saveMessage(msg({ id: 'm2', conversation_id: '222+elian.zhu', phone_number: '222', timestamp: now + 1000 }));

  const rows = await ChatDB.getMessages('111+elian.zhu', 30);
  assert.equal(rows.length, 1);
  assert.equal(rows[0].id, 'm1');
});

test('saveMessages 保留 recipient 与 quoted_* 字段', async () => {
  const env = dbEnv();
  const ChatDB = env.eval('ChatDB');
  await ChatDB.saveMessages([msg({
    id: 'm3',
    recipient: 'elian.zhu',
    quoted_sender: 'Customer',
    quoted_text: 'original',
    quoted_msgid: 'q1',
  })]);
  const rows = await ChatDB.getAllMessages('111+elian.zhu');
  assert.equal(rows.length, 1);
  assert.equal(rows[0].recipient, 'elian.zhu');
  assert.equal(rows[0].quoted_sender, 'Customer');
  assert.equal(rows[0].quoted_text, 'original');
  assert.equal(rows[0].quoted_msgid, 'q1');
});

test('话术缓存按账号隔离', async () => {
  const env = dbEnv('elian.zhu');
  const ChatDB = env.eval('ChatDB');
  await ChatDB.saveScriptState('111', { aiText: 'elian 的稿子' });
  assert.equal((await ChatDB.getScriptState('111')).aiText, 'elian 的稿子');

  env.sandbox.RECIPIENT = 'johnny';
  assert.equal(await ChatDB.getScriptState('111'), null, '不能读到别人的话术');

  await ChatDB.saveScriptState('111', { aiText: 'johnny 的稿子' });
  assert.equal((await ChatDB.getScriptState('111')).aiText, 'johnny 的稿子');

  env.sandbox.RECIPIENT = 'elian.zhu';
  assert.equal((await ChatDB.getScriptState('111')).aiText, 'elian 的稿子');
});

test('整改前的无命名空间话术记录不会被自动恢复（Phase 34.1）', async () => {
  const env = dbEnv('elian.zhu');
  const ChatDB = env.eval('ChatDB');
  await putLegacyScript(env, '999', { aiText: 'legacy' });

  assert.equal(await ChatDB.getScriptState('999'), null,
    '无法确认归属的旧缓存不得回退给当前账号');

  // 显式隔离：标记为 __unowned__，内容保留但不再被任何账号读取
  const marked = await ChatDB.quarantineLegacyScriptStates();
  assert.ok(marked >= 1);
  assert.equal(await ChatDB.getScriptState('999'), null);
  const again = await ChatDB.quarantineLegacyScriptStates();
  assert.equal(again, 0, '隔离必须幂等');
});

test('close() 后可以重新打开并继续读写', async () => {
  const env = dbEnv();
  const ChatDB = env.eval('ChatDB');
  await ChatDB.saveMessage(msg());
  await ChatDB.close();
  await ChatDB.saveMessage(msg({ id: 'm4', timestamp: 3000 }));
  const rows = await ChatDB.getAllMessages('111+elian.zhu');
  assert.equal(rows.length, 2);
});

test('getLatestTimestampsByPhone 只统计当前账号的消息', async () => {
  const env = dbEnv('elian.zhu');
  const ChatDB = env.eval('ChatDB');
  await ChatDB.saveMessages([
    msg({ id: 'a', phone_number: '111', timestamp: 1000, recipient: 'elian.zhu' }),
    msg({ id: 'b', phone_number: '222', timestamp: 5000, recipient: 'johnny' }),
    msg({ id: 'c', phone_number: '333', timestamp: 3000, recipient: '' }), // 旧记录，视为当前账号
  ]);
  const map = await ChatDB.getLatestTimestampsByPhone('elian.zhu');
  assert.equal(map['111'], 1000);
  assert.equal(map['222'], undefined, '别的业务员的会话不能算进来');
  assert.equal(map['333'], 3000);
});

test('deleteByConversation 只删指定会话', async () => {
  const env = dbEnv();
  const ChatDB = env.eval('ChatDB');
  await ChatDB.saveMessages([
    msg({ id: 'x1' }),
    msg({ id: 'x2', conversation_id: '222+elian.zhu', phone_number: '222' }),
  ]);
  await ChatDB.deleteByConversation('111+elian.zhu');
  assert.equal((await ChatDB.getAllMessages('111+elian.zhu')).length, 0);
  assert.equal((await ChatDB.getAllMessages('222+elian.zhu')).length, 1);
});

test('cleanExpired 删除超过 4 个月的记录', async () => {
  const env = dbEnv();
  const ChatDB = env.eval('ChatDB');
  const old = Date.now() - 5 * 30 * 24 * 3600 * 1000;
  await ChatDB.saveMessages([
    msg({ id: 'old', timestamp: old }),
    msg({ id: 'new', timestamp: Date.now() }),
  ]);
  const deleted = await ChatDB.cleanExpired();
  assert.equal(deleted, 1);
  const rows = await ChatDB.getAllMessages('111+elian.zhu');
  assert.equal(rows.length, 1);
  assert.equal(rows[0].id, 'new');
});
