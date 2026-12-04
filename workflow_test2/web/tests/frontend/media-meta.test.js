'use strict';

/**
 * Phase 35 · 无扩展名媒体的真实类型（服务端权威）。
 *
 * 锁定的 Bug：5MB 的 mp4 下载下来是 .mp4，聊天里却显示成「文件」卡片。
 * 根因：前端只靠「6 秒内能不能拿到图片/视频元数据」猜类型，慢速大文件永远猜不出来。
 * 修复：向 6003 媒体代理发 HEAD，按 Content-Type 拿到真实类型后直接渲染。
 */
const test = require('node:test');
const assert = require('node:assert/strict');

const { createEnv } = require('./harness/env');

function makeFetch(meta) {
  const calls = [];
  const fn = (url, init) => {
    calls.push({ url: String(url), method: (init && init.method) || 'GET' });
    return Promise.resolve({
      ok: !!meta,
      status: meta ? 200 : 404,
      headers: {
        get(name) {
          const k = String(name).toLowerCase();
          if (!meta) return null;
          if (k === 'x-media-type') return meta.type;
          if (k === 'x-media-name') return encodeURIComponent(meta.name || '');
          return null;
        },
      },
    });
  };
  return { fn, calls };
}

function load(fetchFn) {
  return createEnv({
    scripts: ['js/utils.js', 'js/media-viewer.js'],
    idb: false,
    globals: {
      fetch: fetchFn,
      MutationObserver: class {
        observe() {}
        disconnect() {}
      },
    },
  });
}

const URL_HASH = 'http://127.0.0.1:6003/media/proxy?url=https%3A%2F%2Fs3.example.com%2F300bd6ca';

test('服务端说是 video → 渲染成视频播放器，不再是「文件」卡片', async () => {
  const f = makeFetch({ type: 'video', name: '300bd6ca.mp4' });
  const e = load(f.fn);
  e.eval(`window.__box = buildMediaBubble(${JSON.stringify(URL_HASH)}, '')`);
  await e.flush(20);

  assert.equal(e.eval(`__box.className`), 'media-bubble media-type-video');
  assert.equal(e.eval(`!!__box.querySelector('video')`), true, '必须是视频元素');
  assert.equal(e.eval(`!!__box.querySelector('.media-card')`), false, '不能是文件卡片');
  assert.equal(f.calls[0].method, 'HEAD', '只取类型，不下载正文');
});

test('服务端说是 pdf → PDF 卡片（可点开预览）', async () => {
  const f = makeFetch({ type: 'pdf', name: 'abc.pdf' });
  const e = load(f.fn);
  e.eval(`window.__box2 = buildMediaBubble(${JSON.stringify(URL_HASH)}, '')`);
  await e.flush(20);

  assert.equal(e.eval(`__box2.className`), 'media-bubble media-type-pdf');
  assert.equal(e.eval(`__box2.querySelector('.media-card-hint').textContent`), '点击预览');
});

test('服务端说是 file → 文件卡片可下载（不再试图当图片/视频）', async () => {
  const f = makeFetch({ type: 'file', name: 'abc.zip' });
  const e = load(f.fn);
  e.eval(`window.__box3 = buildMediaBubble(${JSON.stringify(URL_HASH)}, '')`);
  await e.flush(20);

  assert.equal(e.eval(`__box3.className`), 'media-bubble media-type-file');
  assert.equal(e.eval(`__box3.querySelector('.media-card-name').textContent`), 'abc.zip');
});

test('探测失败（404 / 网络错误）时保持原来的超时兜底，不会崩', async () => {
  const f = makeFetch(null);
  const e = load(f.fn);
  e.eval(`window.__box4 = buildMediaBubble(${JSON.stringify(URL_HASH)}, '')`);
  await e.flush(20);

  assert.equal(e.eval(`__box4.className`), 'media-bubble media-type-unknown');
  assert.equal(e.eval(`!!__box4.querySelector('img')`), true);
});

test('同一 URL 只探测一次（结果缓存）', async () => {
  const f = makeFetch({ type: 'video', name: 'x.mp4' });
  const e = load(f.fn);
  e.eval(`probeMediaMeta(${JSON.stringify(URL_HASH)})`);
  e.eval(`probeMediaMeta(${JSON.stringify(URL_HASH)})`);
  await e.flush(20);
  e.eval(`probeMediaMeta(${JSON.stringify(URL_HASH)})`);
  await e.flush(20);

  assert.equal(f.calls.length, 1, '同一 URL 不应重复请求');
});
