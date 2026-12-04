/* 原生前端统一请求入口（Phase 33 · Phase 2 整改）。
 *
 * 约定（保持不变）：
 *  - 相对路径自动拼 BASE_URL；
 *  - 通过 window.fetch 调用，兼容 config.js 的全局 token 注入与滑窗续期；
 *  - 返回原始 Response，调用方继续用 .json()/.text() 解析，不改业务语义。
 *
 * 本次修复：
 *  1. 内部超时控制器与外部 AbortSignal 组合：两者任一触发都能中止请求；
 *     以前外部 signal 直接覆盖内部 signal，导致默认 30s 超时完全失效。
 *  2. 超时抛出可识别错误（name=TimeoutError, code=TIMEOUT），与用户主动取消
 *     （AbortError）区分，避免把"用户取消"误报成"网络超时"。
 *  3. 计时器与事件监听在成功、失败、超时、取消四条路径上都会清理。
 *  4. 新增 describeApiError() 统一分类：timeout/canceled/network/http/auth/parse。
 *  5. timeout 选项透传后从 fetch init 中移除，避免污染原生 fetch。
 */
(function () {
  var DEFAULT_TIMEOUT = 30000;

  function resolveUrl(input) {
    var url = (typeof input === 'string') ? input : (input && input.url) || '';
    if (!/^https?:\/\//i.test(url)) {
      var base = (typeof BASE_URL !== 'undefined' && BASE_URL) ? BASE_URL : '';
      if (base && url.indexOf('/') !== 0) url = '/' + url;
      url = base + url;
    }
    return url;
  }

  function timeoutError(url, ms) {
    var err = new Error('请求超时（' + ms + 'ms）：' + url);
    err.name = 'TimeoutError';
    err.code = 'TIMEOUT';
    err.url = url;
    err.timeoutMs = ms;
    return err;
  }

  /**
   * 统一错误分类。只做归类，不吞掉原始错误。
   * @returns {'timeout'|'canceled'|'network'|'auth'|'http'|'parse'|'unknown'}
   */
  function describeApiError(err) {
    if (!err) return 'unknown';
    if (err.code === 'TIMEOUT' || err.name === 'TimeoutError') return 'timeout';
    if (err.name === 'AbortError') return 'canceled';
    if (typeof err.status === 'number' && err.status) {
      return (err.status === 401 || err.status === 403) ? 'auth' : 'http';
    }
    if (err.name === 'SyntaxError') return 'parse';
    if (err.name === 'TypeError') return 'network';
    return 'unknown';
  }

  /** 给用户看的统一文案（业务代码可继续覆盖）。 */
  function apiErrorMessage(err) {
    switch (describeApiError(err)) {
      case 'timeout': return '请求超时，请检查网络后重试';
      case 'canceled': return '请求已取消';
      case 'network': return '网络连接失败';
      case 'auth': return '登录已失效，请重新登录';
      case 'http': return '服务返回错误：' + (err.status || '');
      case 'parse': return '服务返回数据格式异常';
      default: return '请求失败';
    }
  }

  window.describeApiError = describeApiError;
  window.apiErrorMessage = apiErrorMessage;

  window.apiFetch = async function (input, init) {
    init = init || {};
    var url = resolveUrl(input);

    var rawTimeout = init.timeout;
    var timeout = (rawTimeout === undefined || rawTimeout === null || rawTimeout === '')
      ? DEFAULT_TIMEOUT
      : Number(rawTimeout);
    if (!isFinite(timeout) || timeout < 0) timeout = DEFAULT_TIMEOUT;

    var controller = new AbortController();
    var external = init.signal || null;
    var timedOut = false;
    var onExternalAbort = null;

    if (external) {
      if (external.aborted) {
        controller.abort();
      } else if (typeof external.addEventListener === 'function') {
        onExternalAbort = function () { controller.abort(); };
        external.addEventListener('abort', onExternalAbort, { once: true });
      }
    }

    var timer = null;
    if (timeout > 0) {
      timer = setTimeout(function () {
        timedOut = true;
        controller.abort();
      }, timeout);
    }

    var opts = Object.assign({}, init, { signal: controller.signal });
    delete opts.timeout;

    try {
      return await window.fetch(url, opts);
    } catch (err) {
      if (timedOut) throw timeoutError(url, timeout);
      throw err;
    } finally {
      if (timer) clearTimeout(timer);
      if (external && onExternalAbort) {
        external.removeEventListener('abort', onExternalAbort);
      }
    }
  };
})();
