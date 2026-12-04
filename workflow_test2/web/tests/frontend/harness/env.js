/**
 * Phase 33 · 6003 前端离线测试环境（零依赖）。
 *
 * 目标：在 Node 内置 test runner 下加载真实的前端脚本，用确定性替身替换
 * 浏览器能力（fetch / AbortController / localStorage / document / indexedDB），
 * 从而在完全隔离、无网络、无数据库的条件下验证前端行为。
 *
 * 设计约束：
 *  - 不修改被测脚本源码；通过 vm 沙箱注入全局；
 *  - 时间完全由假时钟驱动，测试不受真实延迟影响；
 *  - 只实现被测代码实际使用的 API 表面。
 */
'use strict';

const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const FRONTEND_DIR = path.resolve(__dirname, '..', '..', '..', 'frontend');

/** 确定性时钟：所有 setTimeout/setInterval 都由测试推进。 */
function createClock() {
  let now = 0;
  let seq = 1;
  const timers = new Map(); // id -> {fn, due, interval, args}

  function schedule(fn, ms, args, interval) {
    const id = seq++;
    const delay = Math.max(0, Number(ms) || 0);
    timers.set(id, { id, fn, due: now + delay, interval: interval ? delay : 0, args });
    return id;
  }

  function clear(id) {
    timers.delete(id);
  }

  function dueTimers(until) {
    return [...timers.values()]
      .filter((t) => t.due <= until)
      .sort((a, b) => (a.due - b.due) || (a.id - b.id));
  }

  function runTimer(t) {
    if (t.interval) {
      t.due = now + Math.max(1, t.interval);
    } else {
      timers.delete(t.id);
    }
    t.fn(...(t.args || []));
  }

  /** 同步推进时间；回调里的 Promise 不会在这里被 await。 */
  function advance(ms) {
    const target = now + Math.max(0, Number(ms) || 0);
    for (;;) {
      const t = dueTimers(target)[0];
      if (!t) break;
      now = t.due;
      runTimer(t);
    }
    now = target;
  }

  /** 推进时间并让出事件循环，使回调里的 async 代码继续执行。 */
  async function advanceAsync(ms, steps = 8) {
    const target = now + Math.max(0, Number(ms) || 0);
    for (;;) {
      const t = dueTimers(target)[0];
      if (!t) break;
      now = t.due;
      runTimer(t);
      for (let i = 0; i < steps; i++) await Promise.resolve();
    }
    now = target;
    for (let i = 0; i < steps; i++) await Promise.resolve();
  }

  return {
    get now() { return now; },
    setTimeout: (fn, ms, ...args) => schedule(fn, ms, args, false),
    setInterval: (fn, ms, ...args) => schedule(fn, ms, args, true),
    clearTimeout: clear,
    clearInterval: clear,
    advance,
    advanceAsync,
    pending: () => [...timers.values()],
    pendingCount: () => timers.size,
    reset() { timers.clear(); now = 0; },
  };
}

/** 可编程 fetch 替身；记录每次调用，返回队列中的响应或挂起。 */
function createFetch() {
  const calls = [];
  let handler = null;

  async function fakeFetch(input, init) {
    const url = typeof input === 'string' ? input : (input && input.url) || '';
    const opts = init || {};
    const call = {
      url,
      method: (opts.method || 'GET').toUpperCase(),
      headers: opts.headers || {},
      body: opts.body,
      signal: opts.signal,
      at: calls.length,
    };
    calls.push(call);

    if (handler) return handler(call);

    // 默认：立刻返回 200 JSON
    return makeResponse({ ok: true });
  }

  return {
    fetch: fakeFetch,
    calls,
    setHandler(fn) { handler = fn; },
    reset() { calls.length = 0; handler = null; },
  };
}

function makeResponse({ ok = true, status = ok ? 200 : 500, json = {}, text = '', headers = {} } = {}) {
  const headerMap = new Map(Object.entries(headers).map(([k, v]) => [k.toLowerCase(), v]));
  return {
    ok,
    status,
    statusText: ok ? 'OK' : 'ERR',
    headers: { get: (k) => headerMap.get(String(k).toLowerCase()) ?? null },
    json: async () => json,
    text: async () => text,
  };
}

/** localStorage 替身（每个 env 独立）。 */
function createStorage(initial = {}) {
  const data = new Map(Object.entries(initial));
  return {
    getItem: (k) => (data.has(String(k)) ? data.get(String(k)) : null),
    setItem: (k, v) => { data.set(String(k), String(v)); },
    removeItem: (k) => { data.delete(String(k)); },
    clear: () => data.clear(),
    key: (i) => [...data.keys()][i] ?? null,
    get length() { return data.size; },
    _dump: () => Object.fromEntries(data),
  };
}

/**
 * 创建沙箱并加载指定脚本。
 * @param {object} opts
 * @param {string[]} opts.scripts  相对 frontend/ 的脚本路径，按顺序加载
 * @param {object} opts.globals    追加/覆盖的全局
 * @param {object} opts.storage    初始 localStorage
 * @param {boolean} opts.dom       是否创建 DOM 替身（默认 true）
 */
function createEnv(opts = {}) {
  const clock = createClock();
  const fetchStub = createFetch();
  const storage = createStorage(opts.storage || {});
  const errors = [];

  const dom = opts.dom === false ? null : require('./dom').createDocument(clock);
  const idb = opts.idb === false ? null : require('./idb').createIndexedDB(clock);

  const sandbox = {
    console: {
      log: () => {},
      warn: () => {},
      error: (...a) => { errors.push(a.map(String).join(' ')); },
      debug: () => {},
      info: () => {},
    },
    setTimeout: clock.setTimeout,
    clearTimeout: clock.clearTimeout,
    setInterval: clock.setInterval,
    clearInterval: clock.clearInterval,
    AbortController,
    AbortSignal,
    Promise,
    JSON,
    Math,
    Date,
    URL,
    URLSearchParams,
    Map,
    Set,
    WeakMap,
    Object,
    Array,
    String,
    Number,
    Boolean,
    RegExp,
    Error,
    TypeError,
    isNaN,
    parseInt,
    parseFloat,
    encodeURIComponent,
    decodeURIComponent,
    crypto: { randomUUID: () => `uuid-${Math.random().toString(16).slice(2)}` },
    performance: { now: () => clock.now },
    localStorage: storage,
    fetch: fetchStub.fetch,
  };
  sandbox.window = sandbox;
  sandbox.globalThis = sandbox;
  sandbox.self = sandbox;

  // window 级事件（focus / blur / scroll 等）的最小实现
  const winListeners = new Map();
  sandbox.addEventListener = (type, fn) => {
    if (!winListeners.has(type)) winListeners.set(type, []);
    winListeners.get(type).push(fn);
  };
  sandbox.removeEventListener = (type, fn) => {
    const list = winListeners.get(type);
    if (!list) return;
    const i = list.indexOf(fn);
    if (i >= 0) list.splice(i, 1);
  };
  sandbox.dispatchEvent = (event) => {
    const ev = Object.assign({ type: '', preventDefault() {}, stopPropagation() {} }, event || {});
    for (const fn of (winListeners.get(ev.type) || []).slice()) fn(ev);
    return true;
  };

  if (dom) {
    sandbox.document = dom.document;
    sandbox.navigator = { userAgent: 'node-test' };
  }
  if (idb) {
    sandbox.indexedDB = idb;
    sandbox.IDBKeyRange = require('./idb').IDBKeyRange;
  }
  sandbox.location = Object.assign({
    origin: 'http://127.0.0.1:6103',
    protocol: 'http:',
    hostname: '127.0.0.1',
    host: '127.0.0.1:6103',
    port: '6103',
    pathname: '/index.html',
    search: '',
    href: 'http://127.0.0.1:6103/index.html',
  }, opts.location || {});
  Object.assign(sandbox, opts.globals || {});

  const context = vm.createContext(sandbox);

  const loaded = [];
  for (const rel of opts.scripts || []) {
    const file = path.join(FRONTEND_DIR, rel);
    if (!fs.existsSync(file)) throw new Error(`script not found: ${rel}`);
    const code = fs.readFileSync(file, 'utf8');
    try {
      vm.runInContext(code, context, { filename: rel });
    } catch (err) {
      err.message = `[load ${rel}] ${err.message}`;
      throw err;
    }
    loaded.push(rel);
  }

  return {
    sandbox,
    context,
    clock,
    fetch: fetchStub,
    storage,
    dom,
    idb,
    errors,
    loaded,
    /** 在沙箱内执行一段代码，便于测试内部函数。 */
    eval(code) { return vm.runInContext(code, context); },
    async flush(steps = 8) {
      for (let i = 0; i < steps; i++) await Promise.resolve();
    },
  };
}

module.exports = {
  FRONTEND_DIR,
  createClock,
  createFetch,
  createStorage,
  makeResponse,
  createEnv,
};
