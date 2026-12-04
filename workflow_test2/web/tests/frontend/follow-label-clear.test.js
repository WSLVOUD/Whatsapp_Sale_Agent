'use strict';

/**
 * Phase 35 · 清除客户标签/星级/备注必须真的写进数据库。
 *
 * 生产现象：下拉里点「✕ 清除」后界面立刻变空，刷新一次标签又回来了
 * （业务员说“清了两次，一刷新又出现”）。
 *
 * 根因：清除时前端把值编码成 JSON null 发出去，而写库链路
 * （6003 → 6001 customer_stars_batch2 → SQL）把 null 解释成
 * “这个字段没传，别动它”，于是 SQL 一条都没执行，接口照样返回成功。
 */
const test = require('node:test');
const assert = require('node:assert/strict');

const { createEnv } = require('./harness/env');

function load() {
  const e = createEnv({
    scripts: ['js/customer-state.js', 'js/utils.js'],
    idb: false,
    storage: { auth_token: JSON.stringify({ token: 't', user: 'sam', expires: Date.now() + 3600000 }) },
    globals: {},
  });
  e.eval(`
    customers = [{ phone_number: '861@c.us', follow_lable: '重复询盘',
                   star_rating: '2星', remarks: 'old' }];
    window.__sent = [];
    updateCustomerStars = async function (phone, data) {
      __sent.push(data);
      return { state: 'success' };
    };
  `);
  return e;
}

test('清除标签发送空字符串（null 会被后端当成“不修改”）', async () => {
  const e = load();
  await e.eval(`setFollowStatus('861@c.us', '')`);
  const sent = e.sandbox.__sent[0];
  assert.equal(sent.follow_lable, '', '清除必须发 ""；发 null 会被写库链路跳过');
});

test('设置标签仍然发送正常的标签值', async () => {
  const e = load();
  await e.eval(`setFollowStatus('861@c.us', '发送报价')`);
  assert.equal(e.sandbox.__sent[0].follow_lable, '发送报价');
});

test('清除星级 / 备注同样发送空字符串', async () => {
  const e = load();
  await e.eval(`setStarRating('861@c.us', '')`);
  await e.eval(`setCustomerRemarks('861@c.us', '')`);
  assert.equal(e.sandbox.__sent[0].star_rating, '');
  assert.equal(e.sandbox.__sent[1].remarks, '');
});

test('服务端返回空标签时，不能被浏览器本地备份复活', () => {
  const e = load();
  e.eval(`customers = [{ phone_number: '861@c.us', follow_lable: '', remarks: '' }];`);
  e.eval(`localStorage.setItem('star_data_861@c.us',
    JSON.stringify({ follow_lable: '重复询盘', remarks: 'old' }))`);
  assert.equal(e.eval(`getFollowStatus('861@c.us')`), '',
    '服务端已经清空，本地备份不能再把标签顶回来');
  assert.equal(e.eval(`getCustomerRemarks('861@c.us')`), '');
});
