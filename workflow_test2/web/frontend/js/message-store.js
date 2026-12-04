/* MessageStore: one merge/filter pass for every history source.
 * Rules:
 *  - never show a message whose recipient belongs to another salesperson
 *  - same real msg_id => one row
 *  - distinct real msg_ids => keep both, even if text/time are identical
 *  - local optimistic row + server echo => prefer the server row
 *  - rows without ids are kept unless they are a local echo duplicate
 */
(function () {
  function norm(v) {
    return String(v || '').replace(/\s+/g, ' ').trim();
  }
  function idOf(m) {
    return String(m.msg_id || m.msgid || '').trim();
  }
  function isLocal(m) {
    const id = String(m.id || m.msg_id || '');
    return m.local === true || /^(local_|img_|file_|ws_)/.test(id);
  }
  function tOf(m) {
    const t = Date.parse(m.time || m.message_time || m.timestamp || '');
    return Number.isFinite(t) ? t : (Number(m.timestamp) || 0);
  }

  function ownerOf(m) {
    if (!m) return '';
    if (m.recipient) return String(m.recipient);
    const cid = String(m.conversation_id || '');
    const i = cid.lastIndexOf('+');
    return i >= 0 ? cid.slice(i + 1) : '';
  }

  function mergeFields(prev, m) {
    if (!idOf(prev) && idOf(m)) prev.msg_id = m.msg_id;
    if (!prev.filename && m.filename) prev.filename = m.filename;
    if (!prev.quoted_text && m.quoted_text) prev.quoted_text = m.quoted_text;
    if (!prev.quoted_msgid && m.quoted_msgid) prev.quoted_msgid = m.quoted_msgid;
    if (!prev.reaction && m.reaction) prev.reaction = m.reaction;
  }

  function merge(list, currentRecipient) {
    const out = [];
    const byMsgId = new Map();
    const byClientId = new Map();
    (list || []).forEach(function (m) {
      if (!m) return;
      // Phase 34.1：归属必须可确定且等于当前账号，否则不得进入当前会话。
      const owner = ownerOf(m);
      if (currentRecipient) {
        if (!owner || String(owner) !== String(currentRecipient)) return;
      }
      const mid = idOf(m);
      const cid = String(m.client_id || '').trim();

      // ① 同一个真实 msg_id → 同一条。
      if (mid && byMsgId.has(mid)) {
        mergeFields(byMsgId.get(mid), m);
        return;
      }
      // ② 同一个 client_id → 同一条（推送/回显/历史拉取共享的发送身份）。
      //    只有两边都带真实 msgid 且不同时，才按两条独立消息保留。
      if (cid && byClientId.has(cid)) {
        const prev = byClientId.get(cid);
        const prevMid = idOf(prev);
        if (!prevMid || !mid || prevMid === mid) {
          mergeFields(prev, m);
          if (mid && !byMsgId.has(mid)) byMsgId.set(mid, prev);
          return;
        }
      }
      if (mid) byMsgId.set(mid, m);
      if (cid && !byClientId.has(cid)) byClientId.set(cid, m);
      out.push(m);
    });

    // Drop local optimistic rows when a real row with same text/time exists.
    const result = [];
    out.forEach(function (m) {
      const mid = idOf(m);
      if (mid || !isLocal(m)) { result.push(m); return; }
      const txt = norm(m.chat);
      const t = tOf(m);
      const echoed = out.some(function (r) {
        if (r === m || !idOf(r)) return false;
        if (norm(r.chat) !== txt) return false;
        const rt = tOf(r);
        return !t || !rt || Math.abs(rt - t) <= 5 * 60 * 1000;
      });
      if (!echoed) result.push(m);
    });
    return result;
  }

  window.MessageStore = { merge: merge, idOf: idOf, isLocal: isLocal, ownerOf: ownerOf };
})();
