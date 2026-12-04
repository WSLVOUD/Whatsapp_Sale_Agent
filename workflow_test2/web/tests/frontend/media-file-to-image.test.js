'use strict';

/**
 * 图片气泡退化成「文件」后，查到真实文件名要能自己恢复成图片。
 *
 * 生产现象（2026-11-30）：客户发图，先显示成「文件 / 点击预览」，
 * 刷新页面再打开就正常显示了。原因：
 *   · 实时推送的消息没有文件名，S3 链接又没有扩展名 → 先按图片渲染，
 *     6 秒没加载出来或探测失败 → 退化成文件卡片；
 *   · 之后按 URL 查到了真实文件名（xxx.jpg），旧代码只把卡片上的文字改掉，
 *     **不会把卡片重画成图片**，所以一直卡在「文件」；
 *   · 刷新后走历史记录，直接按 filename 渲染，所以看起来“刷新就好了”。
 */
const test = require('node:test');
const assert = require('node:assert/strict');
const { createEnv } = require('./harness/env');

const S3_URL = 'https://s3.eu-central-1.amazonaws.com/ultramsgmedia/2026/11/163251/abc123hash';

function makeEnv() {
  return createEnv({
    scripts: ['js/media-viewer.js'],
    globals: {
      splitMediaChat: (s) => ({ url: String(s || '') }),
      isMediaUrl: () => true,
      ChatDB: { saveMessage: async () => {} },
    },
  });
}

function fileCardBubble(env) {
  const d = env.dom.document;
  const bubble = d.createElement('div');
  bubble.className = 'chat-bubble';
  const card = d.createElement('div');
  card.className = 'media-card';
  const icon = d.createElement('div');
  icon.className = 'media-card-icon';
  icon.textContent = '📎';
  const nameEl = d.createElement('div');
  nameEl.className = 'media-card-name';
  nameEl.textContent = '文件';
  card.appendChild(icon);
  card.appendChild(nameEl);
  bubble.appendChild(card);
  d.body.appendChild(bubble);
  d.body.__testBubble = bubble;   // 供 env.eval 里按引用取到
  return bubble;
}

test('查到 .jpg 文件名后，文件卡片要重画成图片', () => {
  const env = makeEnv();
  const bubble = fileCardBubble(env);
  env.eval('_applyResolvedName(document.body.__testBubble, "photo_2026.jpg", ' + JSON.stringify(S3_URL) + ')');
  assert.equal(bubble.querySelector('img') !== null, true, '应该渲染成 <img>');
  assert.equal(bubble.querySelector('.media-card'), null, '文件卡片应该被替换掉');
});

test('真实文件名是 pdf 时仍然渲染成文件卡片', () => {
  const env = makeEnv();
  const bubble = fileCardBubble(env);
  env.eval('_applyResolvedName(document.body.__testBubble, "quote.pdf", ' + JSON.stringify(S3_URL) + ')');
  assert.equal(bubble.querySelector('.media-card') !== null, true);
  const nameEl = bubble.querySelector('.media-card-name');
  assert.equal(nameEl.textContent, 'quote.pdf');
});

test('链接本身带扩展名时，不因文件名而重建（避免串号误判）', () => {
  const env = makeEnv();
  const bubble = fileCardBubble(env);
  env.eval('_applyResolvedName(document.body.__testBubble, "photo.jpg", "https://x.test/a/video.mp4")');
  assert.equal(bubble.querySelector('video') === null, true);
  assert.equal(bubble.querySelector('.media-card') !== null, true);
});
