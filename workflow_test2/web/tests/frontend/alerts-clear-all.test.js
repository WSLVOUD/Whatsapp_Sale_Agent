'use strict';

/** AI 提醒「一键清除」：按钮出现在下拉头部，点击走批量接口。 */
const test = require('node:test');
const assert = require('node:assert/strict');
const { createEnv } = require('./harness/env');

function setup() {
  const calls = [];
  const auth = JSON.stringify({ token: 't', user: 'sam', expires: Date.now() + 3600000 });
  const env = createEnv({
    scripts: ['js/config.js', 'js/alerts.js'],
    storage: { auth_token: auth },
    globals: {
      apiFetch: async (url, opts) => {
        calls.push({ url, method: (opts && opts.method) || 'GET' });
        if (String(url).includes('/agents/alerts/resolve_all')) {
          return { ok: true, status: 200, json: async () => ({ status: 'success', resolved: 2 }) };
        }
        return {
          ok: true, status: 200,
          json: async () => ({
            status: 'success',
            data: [
              { id: 1, phone_number: '861@c.us', question: 'great..', created_at: '2026-11-27 13:24:12' },
              { id: 2, phone_number: '861@c.us', question: 'bracket?', created_at: '2026-11-27 13:20:00' },
            ],
          }),
        };
      },
      confirm: () => true,
      alert: () => {},
      renderCustomerList: () => {},
    },
  });
  env.dom.document.mount('aiAlertBtn');
  env.dom.document.mount('aiAlertBadge');
  env.dom.document.mount('aiAlertDropdown');
  return { env, calls };
}

test('下拉头部有一键清除按钮，点击 POST 批量清除接口', async () => {
  const { env, calls } = setup();
  await env.flush(12);

  env.eval('AIAlerts.toggle()');
  await env.flush(12);
  const html = env.eval(`document.getElementById('aiAlertDropdown').innerHTML`);
  assert.match(html, /一键清除/);

  await env.eval('AIAlerts.clearAll()');
  const post = calls.find(c => c.method === 'POST' && c.url.includes('/agents/alerts/resolve_all'));
  assert.ok(post, '必须调用 /agents/alerts/resolve_all');
  assert.match(post.url, /recipient=sam/);
});
