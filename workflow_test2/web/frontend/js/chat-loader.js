/* ChatLoader：会话加载的唯一入口，负责「旧请求失效」（Phase 33 · Phase 3）。
 *
 * 背景：切换客户时 loadChatHistory 会先 await IndexedDB，缓存为空还要再 await
 * 服务端全量拉取。如果用户在 await 期间点了另一个客户，旧请求返回后仍会写
 * DOM，把新客户的聊天窗口覆盖成旧客户的内容（串线）。
 *
 * 规则：
 *  - 每次打开会话调用 begin()，拿到该次加载的 ticket；新 ticket 立即作废旧 ticket；
 *  - 每个 await 之后由 run() 统一校验 ticket，过期就整体放弃，不渲染、不写状态；
 *  - 本模块不碰 DOM，也不认识客户/接口，只做代次控制与加载编排，便于单测。
 */
(function () {
  function createLoader() {
    var seq = 0;
    var active = 0;

    function begin(conversationId) {
      seq += 1;
      active = seq;
      return { ticket: seq, conversationId: conversationId || null };
    }

    function isActive(session) {
      return !!session && session.ticket === active;
    }

    function reset() {
      seq += 1;
      active = seq;
    }

    /**
     * @param {object} session begin() 的返回值
     * @param {object} steps
     * @param {function():Promise<Array>} steps.getPage   读取当前页缓存
     * @param {function():Promise<boolean>} [steps.pull]  缓存为空时从服务端补拉
     * @param {function(Array):void} steps.render         渲染（只有仍是最新会话才调用）
     * @returns {Promise<{status:'rendered'|'empty'|'superseded'}>}
     */
    async function run(session, steps) {
      if (!isActive(session)) return { status: 'superseded' };
      if (!steps || typeof steps.getPage !== 'function' || typeof steps.render !== 'function') {
        throw new TypeError('ChatLoader.run 需要 getPage 与 render');
      }

      var messages = await steps.getPage();
      if (!isActive(session)) return { status: 'superseded' };

      if ((!messages || messages.length === 0) && typeof steps.pull === 'function') {
        await steps.pull();
        if (!isActive(session)) return { status: 'superseded' };
        messages = await steps.getPage();
        if (!isActive(session)) return { status: 'superseded' };
      }

      if (!isActive(session)) return { status: 'superseded' };
      steps.render(messages || []);
      return { status: (messages && messages.length) ? 'rendered' : 'empty' };
    }

    return {
      begin: begin,
      isActive: isActive,
      reset: reset,
      run: run,
      get activeTicket() { return active; },
    };
  }

  window.ChatLoader = { createLoader: createLoader };
})();
