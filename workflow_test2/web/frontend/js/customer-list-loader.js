/* 客户列表加载编排（Phase 36）：缓存优先渲染 + 后台校准 + 丢弃过期响应。
 *
 * 背景：`preloadAllStateMaps()` 在页面初始化时已经把 state 1/2/3/5/6 的列表取回来了，
 * 但 `switchTab()` 每次仍然重新请求 `/follower/customer`，并且**等响应回来才换列表**
 * （实测一次切换 100~500ms；网络差或服务忙时就是用户看到的「等好几秒」）。
 *
 * 规则：
 *  - 只有标签切换（`{ useCache: true }`）才先用缓存渲染，其它调用保持原行为；
 *  - 缓存渲染后仍然在后台拉一次真实数据；数据没变不重绘（避免闪烁/滚动跳动）；
 *  - 响应回来时如果用户已经切到别的标签，只更新缓存，绝不覆盖当前列表；
 *  - 有缓存时请求失败不清空列表。
 */
(function () {
  'use strict';

  /**
   * 列表内容指纹：只用于判断「服务端数据与缓存是否一致」。
   * 全量 JSON 比较对 100 条客户也不算慢，但字符串拼接更稳定（字段顺序固定）。
   */
  function customerListSignature(list) {
    if (!Array.isArray(list)) return '';
    var parts = new Array(list.length);
    for (var i = 0; i < list.length; i++) {
      var c = list[i] || {};
      parts[i] = (c.phone_number || '') + ':' +
        (c.state_follow === undefined || c.state_follow === null ? '' : c.state_follow) + ':' +
        (c.last_msg_time || '') + ':' +
        (c.agent_mode || '') + ':' +
        (c.ai_state === undefined || c.ai_state === null ? '' : c.ai_state) + ':' +
        (c.followup_state === undefined || c.followup_state === null ? '' : c.followup_state);
    }
    return parts.join('|');
  }

  /**
   * 把一份列表应用到页面状态。
   * @param {number} state 跟进状态
   * @param {Array} list 客户列表
   * @param {boolean} render 是否重绘列表/详情
   */
  function applyCustomerList(state, list, render) {
    var arr = Array.isArray(list) ? list : [];
    customers = arr;

    if (typeof updatePhoneStateMap === 'function') updatePhoneStateMap(state, arr);
    if (typeof globalCustomersCache === 'object' && globalCustomersCache) {
      globalCustomersCache[state] = arr;
    }

    if (render) {
      if (typeof renderCustomerList === 'function') renderCustomerList();
      if (typeof updateCountBadge === 'function') updateCountBadge(state, arr.length);
      if (typeof updateTabUnreadBadges === 'function') updateTabUnreadBadges();
    }

    // 列表里已经没有当前选中的客户 → 收起详情（与原 loadCustomers 行为一致）
    if (selectedCustomer &&
        !arr.some(function (c) { return c.phone_number === selectedCustomer.phone_number; })) {
      if (typeof saveCurrentScriptState === 'function') saveCurrentScriptState();
      selectedCustomer = null;
      aiGeneratedText = '';
      generatedImageUrl = '';
    }

    if (render && typeof renderDetailPanel === 'function') renderDetailPanel();
  }

  /**
   * 加载客户列表。
   * options.silent   —— 后台刷新：失败只记日志，不弹窗（原行为）
   * options.useCache —— 标签切换：先用已有缓存瞬时渲染，再后台校准
   */
  async function loadCustomers(state, options) {
    var silent = !!(options && options.silent);
    var useCache = !!(options && options.useCache);
    var cached = (useCache && typeof globalCustomersCache === 'object' && globalCustomersCache &&
      Array.isArray(globalCustomersCache[state])) ? globalCustomersCache[state] : null;

    // ① 有缓存：立刻渲染，切换标签不再等网络。
    if (cached) applyCustomerList(state, cached, true);

    var fresh;
    try {
      fresh = await fetchCustomersFromServer(state);
    } catch (err) {
      console.error('[DEBUG] 加载客户列表失败:', err);
      if (silent || state !== currentState) return;
      if (cached) return;  // 有缓存就保留旧列表，不清空、不打断业务员
      customers = [];
      renderCustomerList();
      alert('获取客户列表失败，请检查后端服务。\n\n错误信息: ' + err.message + '\n请打开浏览器控制台查看详细日志');
      return;
    }

    // ② 响应回来时用户可能已经切走：只更新缓存，绝不覆盖当前标签的列表。
    if (state !== currentState) {
      if (typeof globalCustomersCache === 'object' && globalCustomersCache) {
        globalCustomersCache[state] = fresh;
      }
      if (typeof updatePhoneStateMap === 'function') updatePhoneStateMap(state, fresh);
      if (typeof updateCountBadge === 'function') updateCountBadge(state, fresh.length);
      return;
    }

    // ③ 数据没变就不重绘；变了才重绘（缓存渲染后的一次校准）。
    var changed = !cached || customerListSignature(cached) !== customerListSignature(fresh);
    applyCustomerList(state, fresh, changed);
  }

  window.customerListSignature = customerListSignature;
  window.applyCustomerList = applyCustomerList;
  window.loadCustomers = loadCustomers;
})();
