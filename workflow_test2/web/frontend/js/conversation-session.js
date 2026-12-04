/* ConversationSession：当前聊天会话的唯一所有者（Phase 34.3）。
 *
 * 解决：多个异步入口共享全局 chatState，旧请求返回后覆盖新客户的聊天窗口。
 *
 * 规则：
 *  - 每次切换客户调用 begin()，生成新的 generation，并 abort 上一个会话的请求；
 *  - 所有异步入口在 await 之后必须用 isCurrent(session) 校验；
 *  - 所有写 DOM / 写消息状态 / 写分页状态之前再校验一次；
 *  - 旧会话的代次失效后，即使请求最终返回，也不得更新任何状态。
 *
 * 兼容：chatState 仍保留为对外快照，但内部以本模块为准。
 */
(function () {
  var seq = 0;
  var current = null;

  function makeAbort() {
    try {
      return (typeof AbortController !== 'undefined') ? new AbortController() : null;
    } catch (e) {
      return null;
    }
  }

  function begin(opts) {
    opts = opts || {};
    var phone = String(opts.phone || '');
    var recipient = String(opts.recipient || '');
    seq += 1;
    if (current && current.abort) {
      try { current.abort.abort(); } catch (e) { /* ignore */ }
    }
    current = {
      generation: seq,
      customerId: opts.customerId || phone,
      phone: phone,
      recipient: recipient,
      conversationId: opts.conversationId || (phone ? phone + '+' + recipient : ''),
      abort: makeAbort(),
      loading: false,
      pageSize: Number(opts.pageSize) || 30,
      oldestTimestamp: null,
      hasMoreLocal: false,
      allLoaded: false,
      startedAt: Date.now()
    };
    return current;
  }

  function get() { return current; }

  function isCurrent(session) {
    return !!session && !!current && session.generation === current.generation;
  }

  function matchesPhone(phone) {
    return !!current && String(current.phone) === String(phone);
  }

  function update(session, patch) {
    if (!isCurrent(session) || !patch) return false;
    Object.assign(current, patch);
    return true;
  }

  /** 清空会话：中止在途请求并让所有代次失效（登出/离开页面）。 */
  function clear() {
    if (current && current.abort) {
      try { current.abort.abort(); } catch (e) { /* ignore */ }
    }
    current = null;
    seq += 1;
  }

  function signal(session) {
    return (session && session.abort) ? session.abort.signal : undefined;
  }

  window.ConversationSession = {
    begin: begin,
    get: get,
    isCurrent: isCurrent,
    matchesPhone: matchesPhone,
    update: update,
    clear: clear,
    signal: signal,
    get generation() { return current ? current.generation : 0; }
  };
})();
