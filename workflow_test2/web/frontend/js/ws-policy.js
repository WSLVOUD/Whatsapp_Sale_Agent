/* WsPolicy：WebSocket 重连与 cursor 的纯策略函数（Phase 33 · Phase 5）。
 *
 * 抽成纯函数的原因：重连退避和 cursor 单调性是最容易出错、也最需要回归保护的部分，
 * 放在 DOM/网络之外才能确定性测试。
 */
(function () {
  var DEFAULTS = {
    baseMs: 3000,
    factor: 1.6,
    maxMs: 30000,
    jitter: 0,        // 0 = 确定性（测试/生产都可关）
  };

  /**
   * 第 attempt 次重连的等待时间（attempt 从 1 开始）。
   * 指数退避，封顶 maxMs；不会返回 0，避免同步忙等。
   */
  function reconnectDelay(attempt, options) {
    var o = Object.assign({}, DEFAULTS, options || {});
    var n = Math.max(1, Math.floor(Number(attempt) || 1));
    var raw = o.baseMs * Math.pow(o.factor, n - 1);
    var delay = Math.min(o.maxMs, Math.max(1000, Math.round(raw)));
    if (o.jitter > 0) {
      delay = Math.round(delay * (1 + (Math.random() * 2 - 1) * o.jitter));
    }
    return delay;
  }

  /** 重连是否应继续（超过上限后仍按最大间隔重试，但调用方可据此降频/告警）。 */
  function shouldRetry(attempt, maxAttempts) {
    return (Number(attempt) || 0) <= (Number(maxAttempts) || Infinity);
  }

  /** cursor 只允许单调前进；相等或后退都不写。 */
  function shouldAdvanceCursor(previous, next) {
    var p = parseInt(previous, 10);
    var n = parseInt(next, 10);
    if (!isFinite(p)) p = 0;
    if (!isFinite(n)) return false;
    return n > p;
  }

  /** 旧连接的迟到事件必须丢弃：generation 不等于当前值即为 stale。 */
  function isStale(generation, currentGeneration) {
    return Number(generation) !== Number(currentGeneration);
  }

  window.WsPolicy = {
    reconnectDelay: reconnectDelay,
    shouldRetry: shouldRetry,
    shouldAdvanceCursor: shouldAdvanceCursor,
    isStale: isStale,
    defaults: DEFAULTS
  };
})();
