'use strict';

/**
 * Phase 35 · 媒体文件名与类型推导。
 *
 * 锁定的 Bug（生产 6003）：
 *   1. 我方发出的 PDF 卡片只显示「文件」，点开不能预览、下载也失败；
 *   2. 客户发来的文件看不到名字；
 *   3. 很多文件都没有名字。
 *
 * 根因：文件名其实写在消息正文第二行（发送时的说明文字 / n8n 拼的 caption），
 * 但前端只认 `chat_history_archive.filename`，而该字段绝大多数记录为空。
 */
const test = require('node:test');
const assert = require('node:assert/strict');

const { createEnv } = require('./harness/env');

function load() {
  return createEnv({
    scripts: ['js/utils.js', 'js/media-viewer.js'],
    idb: false,
    globals: {
      // 弹窗打开时会监听 DOM 变化做自适应；测试里只需要这个接口存在
      MutationObserver: class {
        observe() {}
        disconnect() {}
      },
    },
  });
}

test('库里没有 filename 时，用说明文字里的文件名', () => {
  const e = load();
  // 客户发来的真实数据（chat_history_archive id=63738 / 63401）
  assert.equal(e.eval(`mediaDisplayName('', 'CCTV MODEL.pdf')`), 'CCTV MODEL.pdf');
  assert.equal(
    e.eval(`mediaDisplayName('', '75 inch Interactive Flat Panel (CVTE9679) catalogue .pdf')`),
    '75 inch Interactive Flat Panel (CVTE9679) catalogue .pdf');
  // n8n 给文档加的 [document] 前缀不是文件名的一部分
  assert.equal(
    e.eval(`mediaDisplayName('', '[document] IEP Minutes 06.05.2025.pdf')`),
    'IEP Minutes 06.05.2025.pdf');
});

test('filename 有值时优先用它，说明文字不参与', () => {
  const e = load();
  assert.equal(e.eval(`mediaDisplayName('real.pdf', '随便一句话')`), 'real.pdf');
});

test('说明文字不像文件名时不当成名字（避免把一句话当文件名）', () => {
  const e = load();
  assert.equal(e.eval(`mediaDisplayName('', '')`), '');
  assert.equal(e.eval(`mediaDisplayName('', '好的，我看一下')`), '');
  assert.equal(e.eval(`mediaDisplayName('', 'here is the price list')`), '');
  assert.equal(e.eval(`mediaDisplayName('', 'https://s3.example.com/x.pdf')`), '');
});

test('说明文字被当成文件名时，不再重复当说明显示（防止同一名字出现两遍）', () => {
  const e = load();
  assert.equal(e.eval(`mediaCaptionIsName('', 'CCTV MODEL.pdf')`), true);
  assert.equal(e.eval(`mediaCaptionIsName('', '[document] IEP Minutes.pdf')`), true);
  // 回填历史数据后 filename 有值、说明文字还是同一串 → 仍不能显示两遍
  assert.equal(e.eval(`mediaCaptionIsName('CCTV MODEL.pdf', 'CCTV MODEL.pdf')`), true);
  // 真正的说明文字（不是文件名）要保留在气泡里
  assert.equal(e.eval(`mediaCaptionIsName('', 'This is our showroom in Shenzhen')`), false);
  assert.equal(e.eval(`mediaCaptionIsName('', '这就是您要的资料，请看下')`), false);
  // filename 与说明文字是两回事时，说明照常显示
  assert.equal(e.eval(`mediaCaptionIsName('real.pdf', 'CCTV MODEL.pdf')`), false);
});

test('可信的名字（同一条消息的说明文字）可直接决定类型：PDF 出 PDF 卡片', () => {
  const e = load();
  e.eval(`
    window.__box = buildMediaBubble(
      'http://127.0.0.1:6003/media/proxy?url=https%3A%2F%2Fs3.example.com%2Fabc',
      'Smart WhiteBoard Omni-T3&T3C_55 to 98_V3.5.pdf',
      { trustName: true });
  `);
  const hasCard = e.eval(`!!__box.querySelector('.media-card')`);
  assert.equal(hasCard, true, 'PDF 必须直接是文件卡片，而不是先当图片/视频试错');
  assert.equal(
    e.eval(`__box.querySelector('.media-card-name').textContent`),
    'Smart WhiteBoard Omni-T3&T3C_55 to 98_V3.5.pdf');
  assert.equal(
    e.eval(`__box.querySelector('.media-card-hint').textContent`),
    '点击预览', 'PDF 卡片要能直接预览');
});

test('不可信的名字（来自别的字段）不改变类型判定，仍走探测', () => {
  const e = load();
  // 老代码的教训：S3 链接可能被挂上别的消息的文件名（视频被画成文件卡片）
  e.eval(`
    window.__box2 = buildMediaBubble(
      'http://127.0.0.1:6003/media/proxy?url=https%3A%2F%2Fs3.example.com%2Fabc',
      'Smart WhiteBoard.pdf');
  `);
  assert.equal(e.eval(`!!__box2.querySelector('.media-card')`), false);
  assert.equal(e.eval(`__box2.className.indexOf('media-type-unknown') >= 0`), true);
});

test('下载时用真实文件名，而不是代理地址里的 S3 哈希', () => {
  const e = load();
  e.eval(`
    openMediaViewer({
      type: 'pdf',
      url: 'http://127.0.0.1:6003/media/proxy?url=https%3A%2F%2Fs3.example.com%2Fb9c72ba5',
      title: 'Smart WhiteBoard Omni-T3&T3C_55 to 98_V3.5.pdf'
    });
  `);
  const hrefs = e.eval(`
    [...document.querySelectorAll('.media-viewer-overlay a')].map(function (a) {
      return { download: a.download, text: a.textContent };
    })
  `);
  const dl = Array.from(hrefs).filter(h => String(h.text).indexOf('下载') >= 0);
  assert.ok(dl.length >= 1, '必须有下载入口');
  assert.equal(dl[0].download, 'Smart WhiteBoard Omni-T3&T3C_55 to 98_V3.5.pdf');
});

test('没有扩展名的名字不写进 download 属性（交给服务端按 Content-Type 补，否则打开是乱码）', () => {
  const e = load();
  e.eval(`
    openMediaViewer({
      type: 'file',
      url: 'http://127.0.0.1:6003/media/proxy?url=https%3A%2F%2Fs3.example.com%2F0feb7550a7bd',
      title: '文件'
    });
  `);
  const downloads = e.eval(`
    [...document.querySelectorAll('.media-viewer-overlay a')]
      .filter(function (a) { return a.textContent.indexOf('下载') >= 0 && a.download !== undefined; })
      .map(function (a) { return a.download; })
  `);
  assert.ok(downloads.length >= 1);
  assert.equal(downloads.every(d => d === ''), true,
    '没有扩展名时不能把「文件」当文件名，否则系统无法判断类型');
});

test('有扩展名的名字仍然写进 download 属性', () => {
  const e = load();
  assert.equal(e.eval(`_downloadName('CCTV MODEL.pdf')`), 'CCTV MODEL.pdf');
  assert.equal(e.eval(`_downloadName('文件')`), '');
  assert.equal(e.eval(`_downloadName('')`), '');
});
