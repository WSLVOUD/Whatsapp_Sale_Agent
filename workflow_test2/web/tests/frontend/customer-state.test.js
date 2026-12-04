'use strict';

/**
 * Phase 34.5 · CustomerState 所有权测试。
 *
 * 锁定三件事：
 *  1. `selectedCustomer` / `customers` 只有 CustomerState 一个所有者；
 *  2. 旧代码的裸变量读写必须经过所有者（window 访问器别名），行为不变；
 *  3. 代次只在引用变化时递增，订阅者可感知且异常不影响写入。
 */
const test = require('node:test');
const assert = require('node:assert/strict');

const { createEnv } = require('./harness/env');

function load() {
  return createEnv({
    scripts: ['js/customer-state.js'],
    idb: false,
    globals: {},
  });
}

test('初始状态：未选中、列表为空、代次为 0', () => {
  const e = load();
  assert.equal(e.sandbox.CustomerState.getSelected(), null);
  assert.equal(e.sandbox.CustomerState.getList().length, 0);
  assert.equal(e.sandbox.CustomerState.selectedGeneration, 0);
  assert.equal(e.sandbox.CustomerState.listGeneration, 0);
});

test('裸变量读写走所有者：selectedCustomer 赋值后 getSelected 可见', () => {
  const e = load();
  e.eval('selectedCustomer = { phone_number: "861" };');
  assert.deepEqual(
    JSON.parse(JSON.stringify(e.sandbox.CustomerState.getSelected())),
    { phone_number: '861' });
  assert.equal(e.sandbox.CustomerState.selectedGeneration, 1);
  assert.equal(e.eval('selectedCustomer.phone_number'), '861');
});

test('customers 列表赋值走所有者，getList 返回同一引用', () => {
  const e = load();
  e.eval('customers = [{ phone_number: "a" }, { phone_number: "b" }];');
  const list = e.sandbox.CustomerState.getList();
  assert.equal(list.length, 2);
  assert.equal(e.sandbox.CustomerState.listGeneration, 1);
  assert.equal(e.eval('customers'), list, '裸变量必须是同一个数组引用');
});

test('引用不变时不递增代次、不广播', () => {
  const e = load();
  const seen = [];
  e.eval('window.__seen = []; CustomerState.subscribe(function (k) { __seen.push(k); });');

  const c = { phone_number: '861' };
  e.sandbox.CustomerState.setSelected(c);
  e.sandbox.CustomerState.setSelected(c);
  assert.equal(e.sandbox.CustomerState.selectedGeneration, 1);
  assert.deepEqual(Array.from(e.eval('__seen')), ['selected']);

  const list = [c];
  e.sandbox.CustomerState.setList(list);
  e.sandbox.CustomerState.setList(list);
  assert.equal(e.sandbox.CustomerState.listGeneration, 1);
  assert.deepEqual(Array.from(e.eval('__seen')), ['selected', 'list']);
});

test('订阅者可退订，且异常订阅者不影响其他订阅者', () => {
  const e = load();
  e.eval(`
    window.__hits = [];
    var bad = CustomerState.subscribe(function () { throw new Error('boom'); });
    var good = CustomerState.subscribe(function (k) { __hits.push(k); });
  `);
  e.sandbox.CustomerState.setSelected({ phone_number: '861' });
  assert.deepEqual(Array.from(e.eval('__hits')), ['selected'], '一个订阅者抛错不能吞掉另一个');

  e.eval('good();');
  e.sandbox.CustomerState.setSelected({ phone_number: '862' });
  assert.deepEqual(Array.from(e.eval('__hits')), ['selected'], '退订后不再收到通知');
});

test('reset 清空并归零（页面重载/登出）', () => {
  const e = load();
  e.eval('selectedCustomer = { phone_number: "861" }; customers = [1, 2];');
  e.sandbox.CustomerState.reset();
  assert.equal(e.sandbox.CustomerState.getSelected(), null);
  assert.equal(e.sandbox.CustomerState.getList().length, 0);
  assert.equal(e.eval('selectedCustomer'), null);
  assert.equal(e.eval('customers').length, 0);
});

test('设置 null / 非数组时保持类型安全', () => {
  const e = load();
  e.eval('selectedCustomer = { phone_number: "861" };');
  e.eval('selectedCustomer = null;');
  assert.equal(e.sandbox.CustomerState.getSelected(), null);

  e.sandbox.CustomerState.setList('not-an-array');
  assert.equal(e.sandbox.CustomerState.getList().length, 0);
});

test('静态检查：前端源码里不得再出现这两个名字的词法声明', () => {
  const fs = require('node:fs');
  const path = require('node:path');
  const { FRONTEND_DIR } = require('./harness/env');
  const offenders = [];
  for (const name of fs.readdirSync(path.join(FRONTEND_DIR, 'js'))) {
    if (!name.endsWith('.js')) continue;
    const text = fs.readFileSync(path.join(FRONTEND_DIR, 'js', name), 'utf8');
    const re = /^\s*(?:let|var|const)\s+(selectedCustomer|customers)\b/m;
    if (re.test(text)) offenders.push(name);
  }
  assert.deepEqual(offenders, [], `这些文件仍有第二个所有者: ${offenders.join(', ')}`);
});

test('静态检查：index.html 必须先加载 customer-state.js', () => {
  const fs = require('node:fs');
  const path = require('node:path');
  const { FRONTEND_DIR } = require('./harness/env');
  const html = fs.readFileSync(path.join(FRONTEND_DIR, 'index.html'), 'utf8');
  const order = [...html.matchAll(/<script src="([^"]+)"/g)].map((m) => m[1].split('?')[0]);
  const at = order.indexOf('js/customer-state.js');
  assert.ok(at >= 0, 'index.html 必须引入 customer-state.js');
  for (const later of ['js/app.js', 'js/customer-detail.js', 'js/alerts.js', 'js/customer-list.js']) {
    const i = order.indexOf(later);
    if (i >= 0) assert.ok(at < i, `customer-state.js 必须先于 ${later}`);
  }
});
