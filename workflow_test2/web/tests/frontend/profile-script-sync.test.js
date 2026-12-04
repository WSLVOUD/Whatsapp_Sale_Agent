'use strict';

/**
 * Phase 35 · 画像自动更新后，右侧「生成话术」要跟着同步。
 * 锁契约：画像内容（type/stage/concern/risk/next_action/confidence）变化时，
 * 已有话术自动重新生成；首次加载/只更新时间不触发。
 */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const FILE = path.resolve(__dirname, '..', '..', 'frontend', 'js', 'customer-detail.js');
const SRC = fs.readFileSync(FILE, 'utf8');

test('画像同步比较内容签名，而不是只看 updated_at', () => {
  assert.match(SRC, /profileSig/);
  assert.match(SRC, /p\.stage/);
  assert.match(SRC, /p\.concern/);
  assert.match(SRC, /p\.risk/);
  assert.match(SRC, /p\.next_action/);
});

test('画像内容变化且已有话术时自动重新生成', () => {
  assert.match(SRC, /contentChanged/);
  assert.match(SRC, /hasExistingScript/);
  assert.match(SRC, /doGenerateAiScript\(null, null, cn/);
});

test('调用方把完整画像传进来', () => {
  assert.match(SRC, /applyProfileTypeToScript\(cn, phone, p\.profile_type, p\)/);
});
