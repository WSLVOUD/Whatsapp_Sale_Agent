'use strict';

/** Phase 35 · 聊天身份 chatIdOf：@c.us/@lid/@g.us/@newsletter 不能混为一谈。 */
const test = require('node:test');
const assert = require('node:assert/strict');
const { createEnv } = require('./harness/env');

function setup() {
  return createEnv({ scripts: ['js/config.js', 'js/utils.js'], storage: { auth_token: JSON.stringify({ token: 't', user: 'sam', expires: Date.now() + 3600000 }) } });
}

test('真实手机号：保留 @c.us，裸号补 @c.us', () => {
  const e = setup();
  assert.equal(e.eval(`chatIdOf('8613800000000@c.us')`), '8613800000000@c.us');
  assert.equal(e.eval(`chatIdOf('+86 138-0000-0000')`), '8613800000000@c.us');
});

test('@lid 保留会话身份，不转成 @c.us', () => {
  const e = setup();
  assert.equal(e.eval(`chatIdOf('160198035554506@lid')`), '160198035554506@lid');
});

test('@g.us 保留群号', () => {
  const e = setup();
  assert.equal(e.eval(`chatIdOf('120363432714716469@g.us')`), '120363432714716469@g.us');
});

test('@newsletter 原样保留（发送由后端拒绝）', () => {
  const e = setup();
  assert.equal(e.eval(`chatIdOf('120363161854316501@newsletter')`), '120363161854316501@newsletter');
});

test('未知后缀不猜测、不补 @c.us', () => {
  const e = setup();
  assert.equal(e.eval(`chatIdOf('123@something')`), '123@something');
});
