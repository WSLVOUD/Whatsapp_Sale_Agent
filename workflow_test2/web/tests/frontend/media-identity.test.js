'use strict';

/**
 * 媒体去重身份规则。
 *
 * 真实故障：名片图片 10:26:56 发出，案例视频 10:27:24 发出；
 * 旧规则「S3 回显 ±15 分钟内存在任意 nginx 原图就删除」把名片删了。
 */
const test = require('node:test');
const assert = require('node:assert/strict');

const { createEnv } = require('./harness/env');

function env() {
  return createEnv({
    scripts: ['js/utils.js', 'js/media-viewer.js'],
    dom: false,
    idb: false,
  });
}

test('mediaKindOf：S3 无扩展名链接靠 filename 识别成图片', () => {
  const s = env().sandbox;
  assert.equal(
    s.mediaKindOf('https://s3.eu-central-1.amazonaws.com/ultramsgmedia/2026/11/195048/abc', 'sam_business.jpg'),
    'image');
  assert.equal(
    s.mediaKindOf('http://81.70.25.72:8080/video/sent_case.mp4', ''),
    'video');
  assert.equal(
    s.mediaKindOf('https://s3.eu-central-1.amazonaws.com/ultramsgmedia/2026/11/195048/abc', ''),
    'unknown');
});

test('isUltraMsgEchoUrl：只认无扩展名的 UltraMsg S3 链接', () => {
  const s = env().sandbox;
  assert.equal(s.isUltraMsgEchoUrl(
    'https://s3.eu-central-1.amazonaws.com/ultramsgmedia/2026/11/195048/abc'), true);
  assert.equal(s.isUltraMsgEchoUrl(
    'https://s3.eu-central-1.amazonaws.com/ultramsgmedia/2026/11/195048/abc.jpg'), false);
  assert.equal(s.isUltraMsgEchoUrl('http://81.70.25.72:8080/video/x.mp4'), false);
});

test('名片在视频之前发出：不能被视频的 S3 回显规则吞掉', () => {
  const s = env().sandbox;
  const t0 = 1000000;
  const card = {
    time: t0, role: 'ai', filename: 'sam_business.jpg', kind: 'image',
  };
  const video = {
    time: t0 + 28000, role: 'ai', filename: 'screen_case.mp4', kind: 'video',
  };
  const cardEcho = {
    time: t0 + 2000, role: 'ai', filename: '', kind: 'unknown',
  };
  const videoEcho = {
    time: t0 + 30000, role: 'ai', filename: '', kind: 'unknown',
  };
  // 名片回显前面只有名片原图 → 归属名片（允许删回显），但绝不能归到后面的视频。
  const cardOwner = s.nearestPrecedingMediaOriginal(cardEcho, [card, video], 60000);
  assert.equal(cardOwner && cardOwner.filename, 'sam_business.jpg');
  // 视频回显归属视频，而不是名片。
  const videoOwner = s.nearestPrecedingMediaOriginal(videoEcho, [card, video], 60000);
  assert.equal(videoOwner && videoOwner.filename, 'screen_case.mp4');
});

test('没有带 filename 的原始媒体时，S3 回显必须保留', () => {
  const s = env().sandbox;
  const echo = { time: 1000, role: 'ai', filename: '', kind: 'unknown' };
  assert.equal(s.nearestPrecedingMediaOriginal(echo, [], 60000), null);
  assert.equal(s.nearestPrecedingMediaOriginal(
    echo, [{ time: 900, role: 'ai', filename: '', kind: 'video' }], 60000), null);
});

test('超过 60 秒的原始媒体不再认领回显', () => {
  const s = env().sandbox;
  const echo = { time: 100000, role: 'ai', filename: '', kind: 'unknown' };
  const old = { time: 100000 - 61000, role: 'ai', filename: 'a.jpg', kind: 'image' };
  assert.equal(s.nearestPrecedingMediaOriginal(echo, [old], 60000), null);
});
