/* CustomerActivity（Phase 35）：客户「最后聊天时间」的唯一实时写入点。
 *
 * 背景：`customers[].last_msg_time` 是列表接口 `GET /follower/customer`
 * 返回的快照（后端按 chat_history_archive 里该业务员的最后一条消息算出）。
 * 页面打开后，实时消息只走 WebSocket `new_message` → 消息面板 / 未读计数，
 * 从来没有回写这个字段。于是：
 *   · 卡片上的时间停在打开页面那一刻（和聊天面板对不上）；
 *   · 列表排序读的也是这个字段，新消息客户排不到最上面
 *     （`moveCustomerToTop` 只改 localStorage 顺序，排序键相同时才生效，补偿不了）。
 *
 * 职责：把「某客户刚有一条消息，时间是 X」这件事实合并进列表模型。
 * 规则：
 *  - 只接受比当前值更新的时间：乱序/重复推送不会让时间倒退；
 *  - 客户不在当前列表（属于别的 state 标签）时返回 false，不凭空建条目；
 *  - 只改数据，不渲染：由调用方（websocket.js）统一决定何时重绘。
 */
(function () {
  'use strict';

  /** 把后端/WS 的时间值解析成毫秒；无法解析返回 0。 */
  function toMillis(value) {
    if (value === null || value === undefined || value === '') return 0;
    if (value instanceof Date) {
      var d = value.getTime();
      return isNaN(d) ? 0 : d;
    }
    var t = new Date(String(value).replace(' ', 'T')).getTime();
    return isNaN(t) ? 0 : t;
  }

  /** 统一成前端已经能解析的形式（DB 的 "YYYY-MM-DD HH:MM:SS" → ISO）。 */
  function normalize(value) {
    if (value === null || value === undefined) return '';
    return String(value).replace(' ', 'T');
  }

  function currentList() {
    if (window.CustomerState && typeof window.CustomerState.getList === 'function') {
      return window.CustomerState.getList();
    }
    return null;
  }

  function findCustomer(list, phone) {
    for (var i = 0; i < list.length; i++) {
      if (list[i] && list[i].phone_number === phone) return list[i];
    }
    return null;
  }

  /**
   * 记录该客户最后一条消息的时间。
   * @param {string} phone 客户号码（与列表 phone_number 同构，如 861...@c.us / @lid）
   * @param {string|Date} time 该消息的时间
   * @returns {boolean} 是否真的推进了最后聊天时间（调用方可据此决定重绘）
   */
  function applyIncoming(phone, time) {
    if (!phone) return false;
    var list = currentList();
    if (!Array.isArray(list) || !list.length) return false;

    var nextMs = toMillis(time);
    if (!nextMs) return false;

    var customer = findCustomer(list, phone);
    if (!customer) return false;
    if (nextMs <= toMillis(customer.last_msg_time)) return false;

    customer.last_msg_time = normalize(time);
    return true;
  }

  window.CustomerActivity = {
    applyIncoming: applyIncoming,
    toMillis: toMillis,
    normalize: normalize
  };
})();
