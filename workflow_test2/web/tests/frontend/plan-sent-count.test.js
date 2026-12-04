'use strict';

/**
 * 计划面板：「已发送」只能算真的发出去的步骤。
 *
 * 生产现象（2026-11-30）：被 48h 额度拦下的步骤、因成交/接管取消的步骤，
 * 都被算进了「已发送 N 条」，业务看起来像发过了。
 *   · 已发送 组原来用「非 pending 即已发送」，cancelled / superseded 全被算进去
 *   · 现在：sent 单独一组；cancelled / superseded 单独一组「已取消」
 */
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const { createEnv } = require('./harness/env');

const PHONE = '8619926823167@c.us';

function makeEnv() {
  const env = createEnv({
    scripts: ['js/templates.js'],
    globals: {
      selectedCustomer: { phone_number: PHONE },
      stripLegacyPlanDetailFromAiBox: () => {},
    },
  });
  if (!env.dom.document.getElementById('aiPlanHost')) env.dom.document.mount('aiPlanHost');
  return env;
}

test('取消和作废的步骤不能算进「已发送」', () => {
  const env = makeEnv();
  const plan = [
    { at: '2026-11-30 11:20', status: 'sent', text: 'Hey Mike, hope your week is going okay', no: '1' },
    { at: '2026-11-30 17:40', status: 'cancelled', text: 'Mike, I want to say this straight', no: '2' },
    { at: '2026-12-01 11:00', status: 'superseded', text: 'No pressure on anything', no: '3' },
  ];
  env.eval('renderFollowupPlan(' + JSON.stringify(plan) + ', "", true)');
  const html = env.dom.document.getElementById('aiPlanHost').innerHTML;

  assert.match(html, /已发送 1 条/, '只有 1 条真的发出去了');
  assert.match(html, /已取消 2 条/, '被取消/作废的单独归到已取消');
  assert.doesNotMatch(html, /已发送 3 条/, '不能把取消的算成已发送');
});

test('待发送步骤仍然显示在待发送组', () => {
  const env = makeEnv();
  const plan = [
    { at: '2026-12-02 15:30', status: 'pending', text: 'Last note from me', no: '4' },
    { at: '2026-11-30 11:20', status: 'sent', text: 'Hey Mike', no: '1' },
  ];
  env.eval('renderFollowupPlan(' + JSON.stringify(plan) + ', "", true)');
  const html = env.dom.document.getElementById('aiPlanHost').innerHTML;
  assert.match(html, /待发送 1 条/);
  assert.match(html, /已发送 1 条/);
});
