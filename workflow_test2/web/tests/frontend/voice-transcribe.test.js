'use strict';

/**
 * Phase 35 · 语音转文字：把「上游音频地址」交给后端。
 *
 * 锁定的 Bug（生产 6003）：
 *   语音气泡点「转文字」→ 提示「（下载语音失败 HTTP 422）」。
 *
 * 原因：前端把**我们自己的媒体代理地址**（/media/proxy?url=...）当音频地址交给后端，
 * 后端 `impl_voice_to_text` 又把它按 "?" 截断成 /media/proxy，
 * 代理少一个必填参数 → FastAPI 直接 422。
 */
const test = require('node:test');
const assert = require('node:assert/strict');

const { createEnv } = require('./harness/env');

const S3 = 'https://s3.eu-central-1.amazonaws.com/ultramsgmedia/2026/11/195048/abc123';
const PROXY = 'http://127.0.0.1:6003/media/proxy?url=' + encodeURIComponent(S3);

function setup() {
  const calls = [];
  const env = createEnv({
    scripts: ['js/utils.js', 'js/media-viewer.js'],
    idb: false,
    globals: {
      BASE_URL: 'http://127.0.0.1:6003',
      apiFetch: (url) => {
        calls.push(String(url));
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => ({ state: 'failed', message: 'x' }),
        });
      },
      MutationObserver: class {
        observe() {}
        disconnect() {}
      },
    },
  });
  env.calls = calls;
  return env;
}

test('转文字请求带的是上游音频地址，而不是我们自己的媒体代理地址', async () => {
  const env = setup();
  env.eval(`window.__audio = _buildAudioBox(${JSON.stringify(PROXY)}, '语音')`);

  // 点「转文字」
  env.eval(`
    var btns = __audio.querySelectorAll('button');
    for (var i = 0; i < btns.length; i++) {
      if (btns[i].textContent.indexOf('转文字') >= 0) { btns[i].click(); break; }
    }
  `);
  await env.flush(20);

  const call = env.calls.find((u) => u.indexOf('/follower/voice_text') >= 0);
  assert.ok(call, '必须发起语音识别请求');

  const sent = decodeURIComponent(call.split('url=')[1] || '');
  assert.equal(sent, S3, '应该把 S3 原始地址交给后端，后端才能自己下载');
  assert.equal(sent.indexOf('/media/proxy'), -1, '不能把媒体代理地址当音频地址发过去');
});
