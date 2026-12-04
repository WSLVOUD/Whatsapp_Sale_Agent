/* MessageModel：消息的统一身份与字段映射（Phase 34.4）。
 *
 * 目的：WebSocket 推送、cursor 补拉、全量历史拉取、本地乐观消息
 * 四条路径产出的消息字段不一致，导致去重/归属/主键判断各写一套。
 *
 * 统一模型：
 *   id               本地持久化主键（IndexedDB key）
 *   msg_id           服务端真实消息 ID（可能为空）
 *   conversation_id  phone + '+' + recipient
 *   recipient        业务员归属（必须可确定）
 *   local_action_id  本地动作关联 ID（仅本地乐观消息）
 *   timestamp        毫秒时间戳
 *   source           ws | cursor | pull | reconcile | local
 *   status           pending | sent | received | failed
 */
(function () {
  function ownerOf(raw) {
    if (!raw) return '';
    if (raw.recipient) return String(raw.recipient);
    const cid = String(raw.conversation_id || '');
    const i = cid.lastIndexOf('+');
    return i >= 0 ? cid.slice(i + 1) : '';
  }

  function toMs(value) {
    if (value === null || value === undefined || value === '') return Date.now();
    if (typeof value === 'number') return value;
    const n = Number(value);
    if (isFinite(n) && n > 0) return n;
    const parsed = new Date(String(value).replace(' ', 'T')).getTime();
    return isNaN(parsed) ? Date.now() : parsed;
  }

  function genId(prefix) {
    return (prefix || 'msg') + '_' + Date.now() + '_' +
      Math.random().toString(36).slice(2, 8);
  }

  function statusOf(raw) {
    if (raw.status) return String(raw.status);
    if (raw.local) return 'pending';
    return String(raw.role || '').toLowerCase() === 'user' ? 'received' : 'sent';
  }

  /**
   * @param {object} raw 任意来源的原始消息
   * @param {object} ctx { source, phone, recipient, conversationId }
   */
  function normalize(raw, ctx) {
    raw = raw || {};
    ctx = ctx || {};
    const recipient = ownerOf(raw) || String(ctx.recipient || '');
    const phone = String(raw.phone_number || ctx.phone || '');
    const conversationId = String(raw.conversation_id || ctx.conversationId
      || (phone && recipient ? phone + '+' + recipient : ''));
    const msgId = String(raw.msg_id || raw.msgid || '');
    // 发送方稳定身份：同一条消息的多路推送（即时推送 / 回显 / 历史拉取）靠它精确合并
    const clientId = String(raw.client_id || raw.clientId || '');
    // 主键优先用真实 msg_id（与 WebSocket / cursor / 全量拉取保持一致），
    // 没有 msg_id 时才用调用方给的主键或生成一个。
    const id = String(msgId || raw.id || genId(ctx.source === 'local' ? 'local' : 'srv'));
    return {
      id: id,
      msg_id: msgId,
      client_id: clientId,
      conversation_id: conversationId,
      phone_number: phone,
      recipient: recipient,
      local_action_id: String(raw.local_action_id || (raw.local ? id : '')),
      chat: raw.chat === undefined || raw.chat === null ? '' : raw.chat,
      role: raw.role || 'user',
      time: raw.time || raw.message_time || '',
      timestamp: toMs(raw.timestamp !== undefined ? raw.timestamp : (raw.time || raw.message_time)),
      filename: raw.filename || '',
      sender_name: raw.sender_name || '',
      quoted_sender: raw.quoted_sender || '',
      quoted_text: raw.quoted_text || '',
      quoted_msgid: raw.quoted_msgid || '',
      reaction: raw.reaction || '',
      revoked: !!raw.revoked,
      local: !!raw.local,
      source: String(raw.source || ctx.source || 'unknown'),
      status: statusOf(raw)
    };
  }

  /** 去重身份：优先真实 msg_id，其次本地主键。 */
  function identityOf(msg) {
    if (!msg) return '';
    return String(msg.msg_id || msg.id || '');
  }

  /**
   * 服务端归档行的唯一主键（cursor / 全量拉取 / 对账三条读取路径必须用同一个）。
   *
   * archive 行有真实 WhatsApp msgid 时用它；没有 msgid（例如 UltraMsg 回显
   * 还没到、发送方记录仍是待确认）时，以前 cursor 用 `srv-<id>`、全量拉取用
   * `<id>`，同一条 DB 行在 IndexedDB 里落成两个主键 → 重绘时画成两条气泡。
   */
  function archiveKey(raw) {
    raw = raw || {};
    const msgId = String(raw.msg_id || raw.msgid || '');
    if (msgId) return msgId;
    const rowId = raw.id === undefined || raw.id === null ? '' : String(raw.id);
    return rowId ? ('srv-' + rowId) : '';
  }

  /** 只有能证明关联时才合并：同 msg_id，或本地乐观消息与真实回显（同侧+正文+5分钟）。 */
  function canMerge(localMsg, serverMsg) {
    if (!localMsg || !serverMsg) return false;
    const a = identityOf(localMsg);
    const b = identityOf(serverMsg);
    if (a && b && String(localMsg.msg_id || '') && String(localMsg.msg_id) === String(serverMsg.msg_id)) {
      return true;
    }
    if (!localMsg.local && !serverMsg.local) return false;
    const local = localMsg.local ? localMsg : serverMsg;
    const server = localMsg.local ? serverMsg : localMsg;
    if (!server.msg_id) return false;
    if (String(local.chat || '').trim() !== String(server.chat || '').trim()) return false;
    const side = (m) => (String(m.role || '').toLowerCase() === 'user' ? 'user' : 'out');
    if (side(local) !== side(server)) return false;
    const gap = Math.abs(Number(local.timestamp || 0) - Number(server.timestamp || 0));
    return gap <= 5 * 60 * 1000;
  }

  window.MessageModel = {
    normalize: normalize,
    ownerOf: ownerOf,
    identityOf: identityOf,
    archiveKey: archiveKey,
    canMerge: canMerge,
    toMs: toMs
  };
})();
