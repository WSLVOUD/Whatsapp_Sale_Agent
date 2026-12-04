// ===== WebSocket 连接/重连/消息处理/未读计数 =====

// WebSocket 实例
let ws = null;
let wsReconnectTimer = null;

// 未读消息计数: key=phone, value=count
let unreadMessages = {};

// 初始化未读消息（从 localStorage 加载）
try {
  unreadMessages = JSON.parse(localStorage.getItem(`unread_${RECIPIENT}`) || '{}');
} catch (e) {
  unreadMessages = {};
}

/**
 * 保存未读消息到 localStorage
 */
function saveUnread() {
  localStorage.setItem(`unread_${RECIPIENT}`, JSON.stringify(unreadMessages));
}

// 客户电话 → 所属 state 映射（用于跨标签显示未读计数）
const phoneStateMap = {};

/**
 * 批量更新 phone → state 映射
 */
function updatePhoneStateMap(state, customerList) {
  customerList.forEach(c => {
    if (c.phone_number) {
      phoneStateMap[c.phone_number] = state;
    }
  });
}

/**
 * 清除指定电话的状态映射（客户状态变更时）
 */
function clearPhoneState(phone) {
  delete phoneStateMap[phone];
}

/**
 * 计算指定 state 的未读消息总数
 */
function getUnreadForState(state) {
  let total = 0;
  for (const phone of Object.keys(unreadMessages)) {
    if (phoneStateMap[phone] === state) {
      total += unreadMessages[phone];
    }
  }
  return total;
}

/**
 * 更新所有标签页按钮上的未读 badge
 */
function updateTabUnreadBadges() {
  const states = ['follow', 'activate', 'pressure', 'deal', 'important'];
  states.forEach(tabKey => {
    const stateVal = STATE_MAP[tabKey];
    const badge = document.getElementById(tabKey + 'Unread');
    if (!badge) return;
    const count = getUnreadForState(stateVal);
    if (count > 0) {
      badge.textContent = count > 99 ? '99+' : count;
      badge.style.display = 'inline';
    } else {
      badge.style.display = 'none';
    }
  });
}

// ===== 新邮件未读计数 =====
let newEmailCount = 0;
try {
  newEmailCount = parseInt(localStorage.getItem(`new_email_${RECIPIENT}`) || '0', 10);
} catch (e) {
  newEmailCount = 0;
}

function saveEmailCount() {
  localStorage.setItem(`new_email_${RECIPIENT}`, String(newEmailCount));
}

function updateEmailBadge() {
  const badge = document.getElementById('emailBadge');
  if (!badge) return;
  if (newEmailCount > 0) {
    badge.textContent = newEmailCount > 99 ? '99+' : newEmailCount;
    badge.style.display = 'flex';
    const btn = document.getElementById('emailBtn');
    if (btn) btn.classList.add('has-alert');
  } else {
    badge.style.display = 'none';
    const btn = document.getElementById('emailBtn');
    if (btn) btn.classList.remove('has-alert');
  }
}

function clearEmailCount() {
  newEmailCount = 0;
  saveEmailCount();
  updateEmailBadge();
}

function handleEmailBtnClick() {
  clearEmailCount();
  // 在当前标签页跳转（以前是 window.open 新开一个标签，容易越开越多）
  // email.html 里有「📋 返回工作台」按钮，点一下就能回到 index.html
  window.location.href = 'email.html';
}

async function fetchEmailUnreadCount() {
  try {
    const url = `${BASE_URL}/email/unread_count?recipient=${encodeURIComponent(RECIPIENT)}`;
    const resp = await apiFetch(url);
    const data = await resp.json();
    if (data.status === 'success') {
      newEmailCount = data.count;
      saveEmailCount();
      updateEmailBadge();
    }
  } catch (e) {
    // 网络错误静默忽略
  }
}

// 当用户从 email.html 切回 index.html 时，重新同步未读邮件数
document.addEventListener('visibilitychange', () => {
  if (!document.hidden) {
    fetchEmailUnreadCount();
    // 页面重新可见时立刻补拉当前会话（浏览器后台会节流定时器，
    // 回到前台可能已经漏了一批消息）
    try {
      if (typeof chatState !== 'undefined' && chatState.conversationId
          && typeof selectedCustomer !== 'undefined' && selectedCustomer
          && typeof pullConversationFromServer === 'function'
          && typeof fetchOfflineMessagesHandler === 'function') {
        const cid = chatState.conversationId;
        const ph = selectedCustomer.phone_number;
        pullConversationFromServer(cid)
          .then(() => fetchOfflineMessagesHandler(cid, ph))
          .catch(() => {});
      }
    } catch (e) { /* 忽略 */ }
    // WS 可能已被浏览器断开 → 确认一次
    try { if (typeof connectWebSocket === 'function') connectWebSocket(); } catch (e) {}
  }
});

/**
 * 建立 WebSocket 连接（防重连：CONNECTING/OPEN 状态均跳过，
 * 并主动关闭残留的 CONNECTING 态旧连接）
 */
function _cursorKey(phone) {
  return 'chat_cursor:' + phone + ':' + RECIPIENT;
}

/**
 * Phase 5: cursor 补齐。
 * 只拉 archive id > 本地已持久化 cursor 的消息；saveMessages 成功后才推进 cursor，
 * 等价于客户端 ACK。WebSocket 只是通知，不承担可靠投递。
 */
// Phase 34.4：cursor 同步的 in-flight 锁按「会话」隔离，
// 不同会话之间不共享同一把锁（旧实现是全局布尔，切客户会互相阻塞）。
const _cursorSyncInFlight = new Set();

async function syncMessagesSinceCursor() {
  const _s = (typeof ConversationSession !== 'undefined') ? ConversationSession.get() : null;
  const lockKey = _s ? _s.conversationId : '';
  if (_cursorSyncInFlight.has(lockKey)) return;
  _cursorSyncInFlight.add(lockKey);
  try {
    await _syncMessagesSinceCursorOnce();
  } finally {
    _cursorSyncInFlight.delete(lockKey);
  }
}

async function _syncMessagesSinceCursorOnce() {
  if (typeof selectedCustomer === 'undefined' || !selectedCustomer) return;
  const phone = selectedCustomer.phone_number;
  if (!phone || typeof ChatDB === 'undefined' || typeof CHAT_API_BASE === 'undefined') return;
  const _session = (typeof ConversationSession !== 'undefined') ? ConversationSession.get() : null;
  const conversationId = phone + '+' + RECIPIENT;
  if (_session && _session.conversationId !== conversationId) return;
  const key = _cursorKey(phone);
  const after = parseInt(localStorage.getItem(key) || '0', 10) || 0;
  const url = CHAT_API_BASE + '/db/messages_since?after_id=' + after +
    '&phone=' + encodeURIComponent(phone) +
    '&recipient=' + encodeURIComponent(RECIPIENT) + '&limit=200';
  const resp = await apiFetch(url, _session ? { signal: ConversationSession.signal(_session) } : undefined);
  if (!resp.ok) return;
  const data = await resp.json();
  if (!data || !data.ok || !Array.isArray(data.messages) || !data.messages.length) return;
  // 请求返回后再次校验会话（切客户后不得把旧会话消息写入当前缓存）
  if (_session && !ConversationSession.isCurrent(_session)) return;
  const mapped = data.messages.map(function (m) {
    return (window.MessageModel)
      ? MessageModel.normalize({
          id: m.msgid || ('srv-' + m.id),
          msg_id: m.msgid,
          // cursor 补拉也必须带发送方身份，否则它画出来的行无法与推送那条合并
          client_id: m.client_id,
          chat: m.chat,
          role: m.role,
          time: m.message_time,
          filename: m.filename,
          quoted_msgid: m.quoted_msgid,
          quoted_text: m.quoted_text,
          quoted_sender: m.quoted_sender
        }, { source: 'cursor', phone: phone, recipient: RECIPIENT, conversationId: conversationId })
      : {
          id: 'srv-' + m.id,
          conversation_id: conversationId,
          phone_number: phone,
          chat: m.chat || '',
          role: m.role || 'user',
          time: m.message_time || '',
          timestamp: m.message_time ? new Date(String(m.message_time).replace(' ', 'T')).getTime() : Date.now(),
          msg_id: m.msgid || '',
          client_id: m.client_id || '',
          quoted_msgid: m.quoted_msgid || '',
          quoted_text: m.quoted_text || '',
          quoted_sender: m.quoted_sender || '',
          reaction: m.reaction || '',
          revoked: !!m.revoked,
          filename: m.filename || '',
          recipient: RECIPIENT,
          source: 'cursor',
          status: 'sent'
        };
  });
  await ChatDB.saveMessages(mapped);
  // 持久化成功后才推进 cursor；且只前进不后退。
  if (_session && !ConversationSession.isCurrent(_session)) return;
  const nextCursor = (data && data.next_cursor !== undefined && data.next_cursor !== null)
    ? data.next_cursor : after;
  const canAdvance = (window.WsPolicy && typeof WsPolicy.shouldAdvanceCursor === 'function')
    ? WsPolicy.shouldAdvanceCursor(after, nextCursor)
    : (Number(nextCursor) || 0) > after;
  if (canAdvance) localStorage.setItem(key, String(nextCursor));
  console.log('[cursor] synced', mapped.length, 'after', after, '->', data.next_cursor);

  // 只写 IndexedDB 不够：WebSocket 漏推时页面仍看不到。
  // 当前正在看这个客户时，把补齐的消息也追加到 DOM（按 msgid 去重）。
  try {
    if (typeof selectedCustomer !== 'undefined' && selectedCustomer &&
        selectedCustomer.phone_number === phone &&
        document.getElementById('chatHistoryMessages').style.display !== 'none' &&
        typeof renderChatMessages === 'function') {
      renderChatMessages(mapped, 'append');
    }
  } catch (e) {
    console.warn('[cursor] render 失败（忽略）', e);
  }
}


// Phase 33：连接代次 + 指数退避。
// - 旧连接关闭时不能再安排重连（否则会同时存在两条连接 / 重连风暴）；
// - 连续失败按 3s→4.8s→7.7s… 退避到 30s 封顶，连接成功后复位。
let _wsGeneration = 0;
let _wsReconnectAttempt = 0;
// 是否成功连上过一次；用来区分「首次连接」和「断线重连」——
// 只有重连才需要补对账，首次连接页面刚加载过，不必再拉一次。
let _wsEverOpened = false;
// 上一次发起连接的时刻：用于判断 CONNECTING 是否卡死（超过 10 秒才重建）
let _wsConnectStartedAt = 0;

function _wsReconnectDelay(attempt) {
  if (window.WsPolicy && typeof WsPolicy.reconnectDelay === 'function') {
    return WsPolicy.reconnectDelay(attempt);
  }
  return Math.min(30000, 3000 * Math.pow(1.6, Math.max(0, attempt - 1)));
}

function connectWebSocket() {

  // 清除排队中的重连定时器，避免定时器和手动调用同时触发
  clearTimeout(wsReconnectTimer);

  // 已有存活连接 → 直接返回
  if (ws && ws.readyState === WebSocket.OPEN) return;

  // 正在连接中 → 等它自己 open / onclose。
  // 以前这里「关掉旧的再新建」，但 close() 是异步的：旧连接往往已经握手成功，
  // 服务端就会同时挂着两条连接，同一条推送被投递两次（聊天里重复气泡）。
  // 只有连接卡死超过 10 秒（既不 open 也不 onclose）才放弃重建。
  if (ws && ws.readyState === WebSocket.CONNECTING) {
    if (Date.now() - _wsConnectStartedAt < 10000) return;
    console.warn('[WS] 连接超时未完成，放弃并重建');
    ws.onopen = null;
    ws.onmessage = null;
    ws.onclose = null;
    ws.onerror = null;
    try { ws.close(); } catch (e) { /* 忽略 */ }
  }

  const generation = ++_wsGeneration;
  _wsConnectStartedAt = Date.now();
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  const socket = new WebSocket(`${protocol}//${window.location.host}/ws/chat/${RECIPIENT}?token=${encodeURIComponent(window.__AUTH_TOKEN__)}`);
  ws = socket;

  socket.onopen = () => {
    if (generation !== _wsGeneration || ws !== socket) return;   // 旧连接的迟到事件
    _wsReconnectAttempt = 0;
    console.log('[WS] 已连接');
    clearTimeout(wsReconnectTimer);
    // 断线期间漏掉的推送：当前打开的会话由下面的 cursor 补齐 + 对账兜住；
    // 列表上的「最后聊天时间/排序」没有 cursor，只能重新拉一次当前标签的客户。
    // 静默刷新：失败保留现有列表，不弹窗打断业务员。
    if (_wsEverOpened && typeof loadCustomers === 'function'
        && typeof currentState !== 'undefined') {
      try {
        loadCustomers(currentState, { silent: true }).catch(function () {});
      } catch (e) {
        console.warn('[WS] 重连刷新客户列表失败（忽略）', e);
      }
    }
    _wsEverOpened = true;
    // 断线期间可能漏掉推送；重连后主动和服务器对一次当前会话。
    try {
      if (typeof selectedCustomer !== 'undefined' && selectedCustomer
          && selectedCustomer.phone_number
          && typeof reconcileChatCacheWithServer === 'function') {
        const cid = selectedCustomer.phone_number + '+' + RECIPIENT;
        reconcileChatCacheWithServer(cid, selectedCustomer.phone_number).catch(() => {});
      }
    } catch (e) {
      console.warn('[WS] 重连对账失败（忽略）', e);
    }
    // 断线期间按 cursor 补齐；保存成功后才推进 cursor（客户端 ACK）
    try {
      syncMessagesSinceCursor().catch(() => {});
    } catch (e) {
      console.warn('[WS] cursor 补齐失败（忽略）', e);
    }
  };

  socket.onmessage = (event) => {
    if (generation !== _wsGeneration || ws !== socket) return;
    try {
      const data = JSON.parse(event.data);
      if (data.type === 'new_message') {
        handleNewMessage(data);
      } else if (data.type === 'media_name') {
        handleMediaName(data);
      } else if (data.type === 'message_reaction') {
        handleMessageReaction(data);
      } else if (data.type === 'new_customer') {
        handleNewCustomer(data);
      } else if (data.type === 'new_email') {
        handleNewEmail(data);
      } else if (data.type === 'company_research') {
        handleCompanyResearchPush(data);
      }
    } catch (e) {
      console.error('[WS] 消息解析失败:', e);
    }
  };

  socket.onclose = () => {
    // 旧连接（已被新连接取代）的关闭事件必须忽略
    if (generation !== _wsGeneration || ws !== socket) return;
    _wsReconnectAttempt += 1;
    const delay = _wsReconnectDelay(_wsReconnectAttempt);
    console.log('[WS] 断开，' + Math.round(delay / 1000) + ' 秒后重连（第 ' + _wsReconnectAttempt + ' 次）');
    wsReconnectTimer = setTimeout(connectWebSocket, delay);
  };

  socket.onerror = (err) => {
    if (generation !== _wsGeneration) return;
    console.error('[WS] 错误:', err);
  };
}

// 兜底轮询：WebSocket 只负责实时性，不作为唯一消息通道。
// Phase 33：登记到 AppTasks（隐藏页暂停、恢复补跑、防并发重入）。
if (window.AppTasks) {
  AppTasks.register('cursor-sync', {
    intervalMs: 45000,
    pauseWhenHidden: true,
    catchUpOnVisible: true,
    run: () => syncMessagesSinceCursor().catch(function () {})
  });
} else if (!window.__cursorSyncTimer) {
  window.__cursorSyncTimer = setInterval(function () {
    if (document.hidden) return;
    syncMessagesSinceCursor().catch(function () {});
  }, 45000);
}
// 页面从后台回到前台时立即补一次，不等 45 秒轮询。
document.addEventListener('visibilitychange', function () {
  if (!document.hidden) syncMessagesSinceCursor().catch(function () {});
});
window.addEventListener('focus', function () {
  syncMessagesSinceCursor().catch(function () {});
});

// Phase 33：连接看门狗。浏览器在休眠/网络切换后可能不触发 onclose，
// 导致 ws 停在 CLOSED/CLOSING 却永不重连；这里每 30 秒确认一次。
if (window.AppTasks) {
  AppTasks.register('ws-watchdog', {
    intervalMs: 30000,
    pauseWhenHidden: true,
    catchUpOnVisible: true,
    run: function () {
      if (!ws || ws.readyState === WebSocket.CLOSED || ws.readyState === WebSocket.CLOSING) {
        connectWebSocket();
      }
    }
  });
}

/**
 * 处理新消息
 */
function handleNewMessage(data) {
  // 只处理当前视角账号的消息：同一个客户可能同时挂在两个业务员名下，
  // 不能让 A 账号的消息被推到 B 账号的会话里（否则会看到别人的消息/重复气泡）。
  if (data.recipient && typeof RECIPIENT !== 'undefined' && data.recipient !== RECIPIENT) {
    return;
  }
  // 保存到 IndexedDB
  const conversationId = data.phone + '+' + RECIPIENT;
  // Phase 34.4：统一走 MessageModel，保证四条来源的字段/主键/归属一致。
      const wsMsg = (window.MessageModel)
    ? MessageModel.normalize({
        msg_id: data.msg_id,
        client_id: data.client_id,
        chat: data.chat,
        role: data.role,
        time: data.time,
        sender_name: data.sender_name,
        filename: data.filename,
        quoted_sender: data.quoted_sender,
        quoted_text: data.quoted_text,
        quoted_msgid: data.quoted_msgid,
        revoked: !!data.revoked
      }, { source: 'ws', phone: data.phone, recipient: RECIPIENT, conversationId: conversationId })
    : {
        id: data.msg_id || `ws_${Date.now()}_${Math.random().toString(36).substr(2, 6)}`,
        conversation_id: conversationId,
        phone_number: data.phone,
        chat: data.chat,
        role: data.role,
        time: data.time || new Date().toISOString(),
        timestamp: Date.now(),
        msg_id: data.msg_id || '',
        sender_name: data.sender_name || '',
        filename: data.filename || '',
        quoted_sender: data.quoted_sender || '',
        quoted_text: data.quoted_text || '',
        recipient: RECIPIENT,
        source: 'ws',
        status: String(data.role || '').toLowerCase() === 'user' ? 'received' : 'sent'
      };
  ChatDB.saveMessage(wsMsg).catch(() => {});

  // 判断当前是否正在查看该客户的聊天记录
  const isViewingThisChat = selectedCustomer &&
      selectedCustomer.phone_number === data.phone &&
      document.getElementById('chatHistoryMessages').style.display !== 'none';

  if (isViewingThisChat) {
    // 正在查看 → 直接追加到聊天面板（传 wsMsg，包含 id + msg_id）
    appendMessageToChat(wsMsg);

    // AI 回复后「客户画像」会在后台异步重算，隔几秒自动刷新画像面板
    if (typeof loadCustomerProfile === 'function') {
      clearTimeout(window.__profileRefreshTimer);
      window.__profileRefreshTimer = setTimeout(() => {
        if (typeof selectedCustomer !== 'undefined' && selectedCustomer &&
            selectedCustomer.phone_number === data.phone) {
          loadCustomerProfile(data.phone, { silent: true });
        }
      }, 6000);
    }
  }

  // 客户发来的消息且没有正在查看 → 增加未读计数
  if (!isViewingThisChat && data.role === 'user') {
    const phone = data.phone;
    unreadMessages[phone] = (unreadMessages[phone] || 0) + 1;
    saveUnread();
    updateTabUnreadBadges();
  }

  // 任何新消息（无论谁发的、是否正在查看）→ 回写「最后聊天时间」。
  // 列表的卡片时间和排序都读 customers[].last_msg_time，所以这里是它唯一的
  // 实时写入点：写进去，时间与置顶同时变对，不需要再单独「移到最上面」。
  // 正在查看该客户时也要写（否则卡片时间会停在打开页面那一刻）；
  // 只有时间真的推进了才重绘，重复/乱序推送不会带来无谓渲染。
  const activityChanged = (window.CustomerActivity)
    ? CustomerActivity.applyIncoming(data.phone, data.time)
    : false;
  if (activityChanged || !isViewingThisChat) {
    renderCustomerList();
  }
}

/**
 * 服务器补到真实文件名后主动推送：把界面上仍显示「文件」的气泡立刻换成真名，
 * 同时把缓存里对应消息的 filename 补上（下次打开不用再查）。
 */
function handleMediaName(data) {
  const url = data.chat;
  const name = (data.filename || '').trim();
  if (!url || !name) return;

  // 1) 界面上已渲染的气泡
  document.querySelectorAll('#chatHistoryMessages .media-card').forEach(card => {
    if (card.dataset.url !== url) return;
    const bubble = card.closest('.chat-bubble');
    if (!bubble) return;
    if (typeof _renderResolvedCard === 'function') _renderResolvedCard(bubble, url, name);
    else if (typeof _applyResolvedName === 'function') _applyResolvedName(bubble, name);
  });

  // 2) IndexedDB 缓存
  try {
    if (typeof ChatDB !== 'undefined' && data.phone) {
      const convId = data.phone + '+' + RECIPIENT;
      ChatDB.getAllMessages(convId).then(list => {
        (list || [])
          .filter(m => m.chat === url && !(m.filename || '').trim())
          .forEach(m => ChatDB.saveMessage(Object.assign({}, m, { filename: name })).catch(() => {}));
      }).catch(() => {});
    }
  } catch (_) { /* 缓存更新失败不影响显示 */ }
}

/**
 * 处理新客户通知：n8n 写入新客户记录后，WebSocket 推送通知前端刷新客户列表
 */
function handleNewCustomer(data) {
  console.log('[WS] 收到新客户通知:', data.phone);

  // 重新加载当前标签页的客户列表，这样新客户就能实时出现在列表中
  if (typeof loadCustomers === 'function' && typeof currentState !== 'undefined') {
    loadCustomers(currentState).then(() => {
      console.log('[WS] 客户列表已刷新，新客户:', data.phone);
    }).catch(err => {
      console.error('[WS] 刷新客户列表失败:', err);
    });
  }
}

/**
 * 处理新邮件通知：轮询检测到新邮件后 WebSocket 推送。
 * index.html → 邮箱按钮显示未读计数 badge
 * email.html → 直接刷新收件箱
 */
function handleNewEmail(data) {
  console.log('[WS] 收到新邮件:', data.email && data.email.subject);

  // 增加未读邮件计数 + 更新 index.html 上的邮箱按钮 badge
  newEmailCount++;
  saveEmailCount();
  updateEmailBadge();
}

/**
 * 向聊天面板追加一条消息
 */
/**
 * 聊天区统一对账：按「消息身份」把重复气泡收敛掉。
 *
 * 同一条消息可能由三条路径各画一次：
 *   ① notify_sent 即时推送（带 client_id）
 *   ② UltraMsg 回显推送（带 client_id + 真实 msg_id）
 *   ③ cursor / 历史拉取（带真实 msg_id）
 * 服务端会给每次发送生成稳定 client_id 并随三条路径一起下发，所以这里只做
 * **精确身份合并**：client_id 或 msg_id 任意一个相同 → 同一条消息。
 * 不再用「同内容 + 时间窗」猜测 —— 那会误合并（连发两条 "ok"）也会漏合并（回显迟到）。
 * 两条都没有任何 id 的行，无法证明是同一条，一律保留。
 */
function reconcileChatRows() {
  const container = document.getElementById('chatHistoryMessages');
  if (!container) return;
  const rows = Array.prototype.slice.call(
    container.querySelectorAll('.chat-bubble-row'));
  if (rows.length < 2) return;

  // 身份：client_id（我们自己生成的稳定 ID）优先，其次 WhatsApp msg_id。
  // 两条行只要有任意一个 id 相同，就是同一条消息 —— 不再用「同内容 + 时间窗」去猜。
  const idsOf = (el) => {
    const out = [];
    const cid = String(el.dataset.clientId || '').trim();
    const mid = String(el.dataset.msgId || '').trim();
    if (cid) out.push('c:' + cid);
    if (mid) out.push('m:' + mid);
    return out;
  };

  const parent = new Map();
  rows.forEach((r) => parent.set(r, r));
  const find = (r) => {
    let p = r;
    while (parent.get(p) !== p) p = parent.get(p);
    return p;
  };
  const union = (a, b) => {
    const ra = find(a), rb = find(b);
    if (ra !== rb) parent.set(rb, ra);
  };

  const owner = new Map();   // id -> 首次见到它的行
  rows.forEach((r) => {
    idsOf(r).forEach((id) => {
      if (owner.has(id)) union(owner.get(id), r);
      else owner.set(id, r);
    });
  });

  const groups = new Map();  // 根行 -> 同组行
  rows.forEach((r) => {
    const root = find(r);
    if (!groups.has(root)) groups.set(root, []);
    groups.get(root).push(r);
  });

  let removed = 0;
  groups.forEach((list) => {
    if (list.length < 2) return;
    // 保留信息最全的一条：有真实 msg_id > 有 id 标记 > 有文件名
    const score = (el) => (String(el.dataset.msgId || '').trim() ? 4 : 0)
      + (el.dataset.msgIdReal === '1' ? 2 : 0)
      + (String(el.dataset.filename || '').trim() ? 1 : 0);
    let keep = list[0];
    list.forEach((el) => { if (score(el) > score(keep)) keep = el; });

    list.forEach((el) => {
      if (el === keep) return;
      // 合并时不能丢信息：文件名、真实 msg_id、client_id 都补到保留行
      if (!String(keep.dataset.filename || '').trim()
          && String(el.dataset.filename || '').trim()) {
        keep.dataset.filename = el.dataset.filename;
      }
      if (el.dataset.msgIdReal === '1' && keep.dataset.msgIdReal !== '1') {
        keep.dataset.msgId = el.dataset.msgId;
        keep.dataset.msgIdReal = '1';
      }
      if (el.dataset.clientId && !keep.dataset.clientId) {
        keep.dataset.clientId = el.dataset.clientId;
      }
      if (el.parentNode) { el.parentNode.removeChild(el); removed++; }
    });
  });

  if (removed) console.log('[聊天] 对账移除重复气泡 ' + removed + ' 条');
}

function handleMessageReaction(data) {
  // 只处理当前视角账号：同一个客户可能挂在两个业务员名下
  if (data.recipient && typeof RECIPIENT !== 'undefined' && data.recipient !== RECIPIENT) {
    return;
  }
  const mid = String((data && data.msg_id) || '').trim();
  if (!mid) return;
  const reaction = String((data && data.reaction) || '').trim();

  // 1) IndexedDB 缓存：刷新/切客户后聊天面板是从缓存重绘的，
  //    只改 DOM 的话下一次重绘表情就没了（和 handleMediaName 同一条做法）。
  //    缓存是「这条消息有没有表情」的唯一持久化来源，DOM 只是它的投影。
  try {
    if (typeof ChatDB !== 'undefined' && data.phone) {
      const convId = data.phone + '+' + RECIPIENT;
      ChatDB.getAllMessages(convId).then(function (list) {
        (list || [])
          .filter(function (m) { return String(m.msg_id || '') === mid; })
          .forEach(function (m) {
            ChatDB.saveMessage(Object.assign({}, m, { reaction: reaction })).catch(function () {});
          });
      }).catch(function () {});
    }
  } catch (_) { /* 缓存更新失败不影响实时显示 */ }

  // 2) 当前已渲染的气泡
  const container = document.getElementById('chatHistoryMessages');
  if (!container) return;
  const row = Array.prototype.slice.call(container.querySelectorAll('.chat-bubble-row'))
    .find(function (r) { return String(r.dataset.msgId || '').trim() === mid; });
  if (!row) return;
  let badge = row.querySelector('.chat-reaction');
  if (!reaction) {
    if (badge) badge.remove();
    row.dataset.reaction = '';
    return;
  }
  if (!badge) {
    badge = document.createElement('span');
    badge.className = 'chat-reaction';
    badge.title = '客户表情';
    const bubble = row.querySelector('.chat-bubble');
    if (!bubble) return;
    bubble.appendChild(badge);
  }
  badge.textContent = reaction;
  row.dataset.reaction = reaction;
}

function appendMessageToChat(msg) {
  const container = document.getElementById('chatHistoryMessages');
  const isReceived = msg.role === 'user';
  const rowClass = isReceived ? 'received' : 'sent';
  let avatarIcon = isReceived ? '👤' : '💼';
  let avatarStyle = '';
  let avatarTitle = '';
  // 收到的消息都要有头像：群成员用发送者名字首字母，单聊/频道用客户名（没名字用手机号）
  if (isReceived) {
    const _label = getAvatarLabel(msg.phone_number, msg.sender_name);
    const _palette = ['#6366f1', '#0ea5e9', '#10b981', '#f59e0b', '#ef4444',
                      '#8b5cf6', '#14b8a6', '#ec4899', '#84cc16', '#f97316'];
    let _h = 0;
    const _seed = String(msg.phone_number || _label);
    for (let _i = 0; _i < _seed.length; _i++) _h = (_h * 31 + _seed.charCodeAt(_i)) % 997;
    avatarIcon = escapeHtml(getAvatarChar(msg.phone_number, msg.sender_name));
    avatarTitle = _label ? ` title="${escapeHtml(_label)}"` : '';
    avatarStyle = `background:${_palette[_h % _palette.length]};color:#fff;` +
                  `font-weight:600;font-size:15px;display:flex;align-items:center;` +
                  `justify-content:center;border-radius:50%;`;
  }

  // S3 回显在实时推送里可能比本地原图晚到。
  // 只有能证明「同一条消息」时才丢弃：相同 client_id 或相同真实 msg_id。
  // 不能按「同侧 + 15 分钟」猜——客户刚发来的图片也是 S3 无后缀链接。
  const _incomingChat = String(msg.chat || '').trim();
  if (container && /^https:\/\/s3\.eu-central-1\.amazonaws\.com\/ultramsgmedia\//i.test(_incomingChat)) {
    const _cid = String(msg.client_id || '').trim();
    const _mid = String(msg.msg_id || '').trim();
    if (_cid || _mid) {
      const _hasLocalOriginal = Array.prototype.some.call(
        container.querySelectorAll('.chat-bubble-row'),
        function (r) {
          if (!/^https?:\/\/81\.70\.25\.72:8080\//i.test(String(r.dataset.chatText || '').trim())) return false;
          if (_cid && String(r.dataset.clientId || '').trim() === _cid) return true;
          if (_mid && r.dataset.msgIdReal === '1'
              && String(r.dataset.msgId || '').trim() === _mid) return true;
          return false;
        });
      if (_hasLocalOriginal) {
        console.log('[聊天] 实时丢弃同一条消息的 S3 回显');
        return;
      }
    }
  }

  // ===== 去重（只合并「本地回显」和「服务端回推」，不合并真实的两条）=====
  // 「暂停AI / 接入AI」先本地回显一条（没有 msg_id），随后服务端/WebSocket
  // 又把同一条推回来（有 msg_id），于是气泡变成两条；刷新后又只剩一条。
  //
  // 关键：两条都带 msg_id 且 msg_id 不同 → 是客户真的发了两条一样的话，必须都保留。
  const _txt = String(msg.chat || '').trim();
  const _now = Date.now();
  const _inHasId = !!msg.msg_id;
  const _inLocal = !!msg.local;
  // ① 精确身份：client_id 相同就是同一条消息（服务端三条推送路径都会带它）。
  //    这条判断与内容无关，顺序无关，也不会误伤"连发两条一样的话"。
  const _cid = String(msg.client_id || '').trim();
  if (container && _cid) {
    const _rows = container.querySelectorAll('.chat-bubble-row');
    for (const _r of _rows) {
      if (String(_r.dataset.clientId || '').trim() !== _cid) continue;
      if (msg.msg_id && _r.dataset.msgIdReal !== '1') {
        _r.dataset.msgId = String(msg.msg_id);
        _r.dataset.msgIdReal = '1';
      }
      if (msg.filename && !(_r.dataset.filename || '').trim()) {
        _r.dataset.filename = msg.filename;
      }
      _r.dataset.pending = '';
      _r.dataset.local = '';
      return;
    }
  }
  if (container) {
    const _rows = container.querySelectorAll('.chat-bubble-row');
    for (const _r of _rows) {
      // ① msg_id 相同 → 同一条，跳过
      if (_inHasId && _r.dataset.msgId === String(msg.msg_id)) return;

      const _sameText = String(_r.dataset.chatText || '').trim() === _txt;
      if (!_sameText) continue;

      const _gap = Math.abs((Number(_r.dataset.ts) || 0) - _now);
      const _loose = _gap < 5 * 60 * 1000;
      // 关键：只有「服务端真实 msg_id」才算已确认的消息。
      // dataset.msgId 里还可能存着本地生成的临时主键（srv_xxx / local_xxx），
      // 那是身份标识，不是 WhatsApp 消息 ID；以前把它当成真实 ID，导致
      // 「确认推送(无 id) + UltraMsg 回显(有 id)」被当成两条不同的消息，气泡翻倍。
      const _rowHasId = _r.dataset.msgIdReal === '1';
      const _rowPending = _r.dataset.pending === '1';

      if (_inLocal) {
        // 本次是本地乐观消息：
        // 只有「已经有一条还没等到回显的本地消息」才算重复追加；
        // 不能因为前面有一条同内容的真实消息就丢弃，否则客户/业务员
        // 快速连发两条一样的 "1" 时，第二条永远不会显示。
        if (_rowPending && _loose) return;
        continue;
      }

      // 服务端回推了一条真实消息
      if (_inHasId && _rowPending && _loose) {
        // ② 就是刚才本地那条的回显 → 升级原气泡，不新增
        _r.dataset.msgId = String(msg.msg_id);
        _r.dataset.msgIdReal = '1';
        _r.dataset.dbId = _r.dataset.dbId || String(msg.id || '');
        _r.dataset.local = '';
        _r.dataset.pending = '';
        return;
      }
      if (_inHasId && !_rowHasId) {
        // ③ 已有的行还没有真实 ID（本地回显 / 只有确认推送）→ 把 msg_id 补给这条，不新增
        _r.dataset.msgId = String(msg.msg_id);
        _r.dataset.msgIdReal = '1';
        _r.dataset.pending = '';
        _r.dataset.local = '';
        return;
      }
      if (!_inHasId && _rowHasId) {
        // ④ 本次没有 id、已有真实消息 → 不重复加
        _r.dataset.dbId = _r.dataset.dbId || String(msg.id || '');
        return;
      }
      // ⑤ 两边都有 msg_id 且不同 → 真实的两条同内容，继续往下加（不 return）
    }
  }

  const row = document.createElement('div');
  const isRevoked = msg.revoked === true;
  row.className = `chat-bubble-row ${rowClass}${isRevoked ? ' revoked' : ''}`;
  row.dataset.msgId = msg.msg_id || msg.id || '';
  // 发送方稳定身份：多路推送靠它精确合并（见 reconcileChatRows）
  row.dataset.clientId = msg.client_id || '';
  // 只有真的拿到了服务端消息 ID 才标记；msg.id 可能只是本地生成的主键
  row.dataset.msgIdReal = msg.msg_id ? '1' : '';
  row.dataset.dbId = msg.id || '';
  // 本地乐观消息（面板刚发出去、还没等到回显）标记一下，
  // 回显到达时用它来升级原气泡而不是再加一条。
  row.dataset.local = msg.local ? '1' : '';
  row.dataset.pending = msg.local ? '1' : '';
  row.dataset.ts = String(_now);
  row.dataset.msgTime = String(
    (typeof chatTimeMs === 'function'
      ? chatTimeMs(msg.time || msg.message_time || msg.timestamp)
      : (Date.parse(msg.time || msg.message_time || '') || 0)) || 0);
  // 原始消息文本（点「引用」时用它，避免把气泡里的按钮/翻译文字一起抓走）
  row.dataset.chatText = msg.chat || '';
  // 原始文件名（媒体去重时优先保留有名字的那条）
  row.dataset.filename = msg.filename || '';

  let bubbleContent = '';
  let mediaUrl = '';
  let mediaCaption = '';
  let quotedHtml = '';
  let quoteJumpText = '';
  let quoteJumpId = '';
  if (isRevoked) {
    bubbleContent = '你撤回了一条消息';
  } else if (isMediaUrl(msg.chat)) {
    // 图片 / 视频 / PDF / 文件统一交给 media-viewer 渲染（气泡生成后再填充）
    // 名片这类被 UltraMsg 转存到 S3 的链接，先换回我们自己的地址
    // 说明文字（caption）存在地址的下一行，必须拆开，否则整串当 URL 会渲染成文件卡片
    const _mc = splitMediaChat(msg.chat);
    mediaUrl = resolveMediaUrl(_mc.url);
    mediaCaption = _mc.caption;
  } else {
    // 正文里自带 "> " 引用块 → 在气泡里渲染成 WhatsApp 风格的引用条
    const _split = splitLeadingQuote(msg.chat);
    bubbleContent = escapeHtml(_split.body);
    // 引用条开头的 "Customer:" 换成客户真实称呼（没名字就用手机号）
    const _inlineQuote = localizeQuoteLabel(_split.quote, msg.phone_number);
    // 数据库里的 quoted_text 优先（带发送者名字），其次才用正文里的引用块
    let _quotedText = (msg.quoted_text || '').trim();
    // 没解析成功的原始 id 不显示，避免引用条里出现 true_xxx
    if (/^(true|false)_/.test(_quotedText)) _quotedText = '';
    const _quoteBody = _quotedText || _inlineQuote;
    quoteJumpText = _quoteBody;
    quoteJumpId = String(msg.quoted_msgid || '').trim();
    if (_quoteBody) {
      const _sender = (msg.quoted_sender || '').trim();
      const _name = _sender
        ? `<div class="chat-quote-name">${escapeHtml(_sender)}</div>`
        : '';
      // 引用图片/视频时后端存的是 "[图片] http://..."，这里画缩略图
      let _inner = `<div class="chat-quote-text">${escapeHtml(_quoteBody)}</div>`;
      const _qm = /^\[([^\]]+)\]\s*(https?:\/\/\S+)?\s*$/.exec(_quoteBody);
      if (_qm) {
        const _label = _qm[1];
        const _media = (_qm[2] || '').trim();
        const _isImg = /^(图片|照片|image|photo|img)$/i.test(_label)
          || /\.(jpg|jpeg|png|gif|webp|bmp|heic)$/i.test(_media);
        if (_media && _isImg) {
          _inner = `<img class="chat-quote-thumb" src="${escapeHtml(_media)}" alt="${escapeHtml(_label)}">`;
        } else if (_media && !_isImg) {
          _inner = `<div class="chat-quote-text">${escapeHtml('[' + _label + ']')}</div>`;
        }
      }
      quotedHtml = `<div class="chat-quote" data-quote-jump="1" data-quoted-msgid="${escapeHtml(quoteJumpId)}">${_name}${_inner}</div>`;
    }
  }

  // 格式化时间
  const timeStr = msg.time ? formatMessageTime(msg.time) : '';

  // 群聊：显示发送者名字（头像在上面统一算好了，和整页渲染同一套规则）
  const _senderName = (msg.sender_name || '').trim();
  const _senderHtml = _senderName
    ? `<div class="chat-sender-name">${escapeHtml(_senderName)}</div>`
    : '';

  const _reaction = String(msg.reaction || '').trim();
  const _reactionHtml = _reaction
    ? `<span class="chat-reaction" title="客户表情">${escapeHtml(_reaction)}</span>` : '';
  row.innerHTML = `
    <div class="chat-avatar"${avatarStyle ? ` style="${avatarStyle}"` : ''}${avatarTitle}>${avatarIcon}</div>
    <div class="chat-bubble-wrapper">
      ${_senderHtml}
      <div class="chat-bubble">${quotedHtml}<div class="chat-bubble-text">${bubbleContent}</div>${_reactionHtml}</div>
      ${timeStr ? `<div class="chat-time">${timeStr}</div>` : ''}
    </div>
  `;

  // 引用条 → 点击跳到原消息
  const _quoteEl = row.querySelector('.chat-quote[data-quote-jump]');
  if (_quoteEl && typeof jumpToQuotedMessage === 'function') {
    // 图片引用没有 .chat-quote-text（缩略图是 img），必须用原始引文，
    // 否则传空串会直接 return，点击没反应。
    _quoteEl.addEventListener('click', function (e) {
      e.stopPropagation();
      // 实时追加的行也必须带 quoted_msgid；否则刚发出的引用在刷新前
      // 只能按文件名猜，同名文件会跳到最近那条。
      const qid = _quoteEl.getAttribute('data-quoted-msgid') || quoteJumpId || '';
      jumpToQuotedMessage(row, quoteJumpText, qid);
    });
  }

  if (mediaUrl) {
    // 文件名优先取数据库 filename，没有就用这条消息自己的说明文字
    const _mediaName = mediaDisplayName(msg.filename, mediaCaption);
    // 说明文字本身就是文件名时，卡片标题已经是它了，不要在下边再显示一遍
    const _captionIsName = mediaCaptionIsName(msg.filename, mediaCaption);
    fillMediaBubble(row.querySelector('.chat-bubble'), mediaUrl, _mediaName, {
      trustName: _captionIsName
    });
    // 图片/视频/文件的说明文字（入库时拼在地址第二行）显示在媒体下方
    if (mediaCaption && !_captionIsName) {
      const cap = document.createElement('div');
      cap.className = 'chat-media-caption';
      cap.textContent = mediaCaption;
      row.querySelector('.chat-bubble').appendChild(cap);
    }
    // 实时推送的消息常常没有文件名 → 完全没名字时才向服务器查
    if (!_mediaName) resolveMissingFilename(row, msg);
  } else if (!isRevoked) {
    // 长消息（比如感谢信）折叠显示
    applyLongMessageCollapse(row.querySelector('.chat-bubble'));
    // 文字消息也要有「译」按钮（以前只有整页渲染时才加，实时收到的没有）
    try {
      if (typeof attachTranslate === 'function') attachTranslate(row, msg);
    } catch (e) { /* ignore */ }
  }
  // ===== 插入后统一按时间重排 =====
  // 以前是「手工找位置插入」，遇到没有 msgTime 的消息、或者同一秒多条时会插错；
  // 现在一律先追加，再交给 sortChatHistoryDom() 全局排序，逻辑只有一处，不会错。
  container.appendChild(row);
  if (typeof sortChatHistoryDom === 'function') {
    sortChatHistoryDom();
  }
  // 同一条消息可能被推送和拉取各画一次 → 画完统一对账（含"无 id 的推送副本"）
  if (typeof reconcileChatRows === 'function') {
    reconcileChatRows();
  }
  // 视频的 S3 回显和 .mp4 记录是同一个视频 → 隐藏重复的那条
  if (typeof hideVideoEchoDuplicates === 'function') {
    hideVideoEchoDuplicates();
  }
  // 同一条媒体（文件/图片）出现多次 → 只留有文件名的那条
  if (typeof dedupeSameMedia === 'function') {
    dedupeSameMedia();
    // S3 回显通常比本地原图晚 1~5 秒到；立即去重时它还不在 DOM 里。
    setTimeout(function () { try { dedupeSameMedia(); } catch (e) {} }, 1500);
    setTimeout(function () { try { dedupeSameMedia(); } catch (e) {} }, 4000);
  }

  // 只有本来就在底部时才自动滚到底，避免用户往上翻历史时被拽回来
  const _nearBottom = container.scrollHeight - container.scrollTop - container.clientHeight < 120;
  if (_nearBottom) container.scrollTop = container.scrollHeight;
}

/**
 * 格式化消息时间
 * 今天的显示 时:分，昨天的显示 昨天 时:分，其他的显示 月-日 时:分
 */
function formatMessageTime(timeStr) {
  try {
    const msgDate = new Date(timeStr);
    if (isNaN(msgDate.getTime())) return '';

    const now = new Date();
    const hours = msgDate.getHours().toString().padStart(2, '0');
    const minutes = msgDate.getMinutes().toString().padStart(2, '0');
    const time = `${hours}:${minutes}`;

    // 判断是否是今天
    if (msgDate.toDateString() === now.toDateString()) {
      return time;
    }

    // 判断是否是昨天
    const yesterday = new Date(now);
    yesterday.setDate(yesterday.getDate() - 1);
    if (msgDate.toDateString() === yesterday.toDateString()) {
      return `昨天 ${time}`;
    }

    // 其他日期
    const month = (msgDate.getMonth() + 1).toString().padStart(2, '0');
    const day = msgDate.getDate().toString().padStart(2, '0');
    return `${month}-${day} ${time}`;
  } catch (e) {
    return '';
  }
}