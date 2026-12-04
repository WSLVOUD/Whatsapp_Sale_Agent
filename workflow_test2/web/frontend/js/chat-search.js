/**
 * 客户聊天记录搜索
 * -----------------------------------------------------------
 * 在聊天面板头部加一个 🔍 按钮，点击后按关键词搜索「当前这个客户」的
 * 全部聊天记录（读 6001 的 chat_history_archive，含 AI 暂停期间的记录），
 * 命中结果按时间倒序列出，可点击跳回聊天列表里的那一条。
 *
 * 依赖：
 *   - config.js 里的 CHAT_API_BASE（指向 6001）
 *   - 全局 selectedCustomer（app.js 维护）
 */
(function () {
  'use strict';

  var MAX_LIMIT = 200;

  function escapeHtml(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function escapeRegExp(s) {
    return String(s).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  }

  function currentPhone() {
    try {
      if (typeof selectedCustomer !== 'undefined' && selectedCustomer && selectedCustomer.phone_number) {
        return selectedCustomer.phone_number;
      }
    } catch (e) { /* ignore */ }
    var el = document.getElementById('chatHistoryPhone');
    return (el && el.textContent ? el.textContent : '').trim();
  }

  function apiBase() {
    if (typeof CHAT_API_BASE !== 'undefined' && CHAT_API_BASE) return CHAT_API_BASE;
    try {
      var u = new URL(window.location.origin);
      u.port = '6001';
      return u.origin;
    } catch (e) {
      return '';
    }
  }

  function fmtTime(iso) {
    if (!iso) return '';
    var d = new Date(iso);
    if (isNaN(d.getTime())) return iso;
    var p = function (n) { return (n < 10 ? '0' : '') + n; };
    return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()) +
      ' ' + p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds());
  }

  function highlight(text, keyword) {
    var safe = escapeHtml(text);
    if (!keyword) return safe;
    try {
      var re = new RegExp('(' + escapeRegExp(escapeHtml(keyword)) + ')', 'gi');
      return safe.replace(re, '<mark>$1</mark>');
    } catch (e) {
      return safe;
    }
  }

  /**
   * 在聊天列表里定位一条消息并滚动过去。
   * 1) 先在已渲染的气泡里按「正文」找（同时用时间兜底）
   * 2) 找不到就自动「加载更早的历史」，最多加载 20 次
   * 3) 找到后滚到中间 + 黄色闪烁
   */
  function normText(s) {
    return String(s == null ? '' : s).replace(/\s+/g, ' ').trim();
  }

  /** 轻提示：跳转失败/找不到时告诉业务员原因，而不是默默什么都不发生 */
  function showJumpToast(text) {
    try {
      var old = document.getElementById('jumpToast');
      if (old) old.remove();
      var el = document.createElement('div');
      el.id = 'jumpToast';
      el.textContent = text;
      el.style.cssText = 'position:fixed;left:50%;top:70px;transform:translateX(-50%);' +
        'background:rgba(15,23,42,.92);color:#fff;padding:9px 16px;border-radius:8px;' +
        'font-size:13px;z-index:99999;box-shadow:0 6px 20px rgba(0,0,0,.25);';
      document.body.appendChild(el);
      setTimeout(function () { if (el && el.parentNode) el.remove(); }, 2600);
    } catch (e) { /* 忽略 */ }
  }

  function findRow(msg) {
    var box = document.getElementById('chatHistoryMessages');
    if (!box) return null;
    var target = normText(msg && msg.chat);
    if (!target) return null;
    var rows = box.querySelectorAll('.chat-bubble-row');
    var byPrefix = null;
    for (var i = 0; i < rows.length; i++) {
      var t = normText(rows[i].dataset.chatText);
      if (!t) continue;
      if (t === target) return rows[i];
      // conversations 里可能带 "user: " / "ai: " 前缀，或带了引用块
      if (t.length > target.length && t.indexOf(target) >= 0 && !byPrefix) byPrefix = rows[i];
      if (target.indexOf(t) >= 0 && t.length >= 12 && !byPrefix) byPrefix = rows[i];
    }
    return byPrefix;
  }

  function flash(row) {
    // 加锁：跳转期间别让 loadChatHistory / 自动刷新把滚动条拉回底部
    try { window.__scrollLockUntil = Date.now() + 4000; } catch (e) {}
    var go = function () {
      try { row.scrollIntoView({ behavior: 'smooth', block: 'center' }); } catch (e) {}
    };
    go();
    // 聊天面板可能在跳转后才渲染完成并自动滚到底 → 过一会儿再纠正两次
    setTimeout(go, 400);
    setTimeout(go, 1200);
    row.classList.add('chat-search-flash');
    setTimeout(function () { row.classList.remove('chat-search-flash'); }, 2400);
  }

  async function jumpTo(msg) {
    var box = document.getElementById('chatHistoryMessages');
    if (!box) return false;

    var hit = findRow(msg);
    if (hit) { flash(hit); return true; }

    // 没找到 → 往回加载历史，直到加载到底
    for (var round = 0; round < 20; round++) {
      var canLoad = (typeof loadMoreChatHistory === 'function') &&
        (typeof chatState === 'undefined' || !chatState.allLoaded);
      if (!canLoad) break;
      try { await loadMoreChatHistory(); } catch (e) { break; }
      await new Promise(function (r) { setTimeout(r, 350); });
      hit = findRow(msg);
      if (hit) { flash(hit); return true; }
    }
    return false;
  }

  /** 一直往回翻页，直到全部加载完（或翻不动）—— 给跳转用 */
  async function loadAllForJump(maxRounds) {
    var rounds = (maxRounds || 40);
    for (var i = 0; i < rounds; i++) {
      if (typeof chatState !== 'undefined' && chatState.allLoaded) break;
      if (typeof loadMoreChatHistory !== 'function') break;
      var before = document.querySelectorAll('#chatHistoryMessages .chat-bubble-row').length;
      try { await loadMoreChatHistory(); } catch (e) { break; }
      await new Promise(function (r) { setTimeout(r, 250); });
      var after = document.querySelectorAll('#chatHistoryMessages .chat-bubble-row').length;
      // 一轮没多出任何消息 → 到底了，别再空转
      if (after <= before) break;
    }
  }

  /** 三种方式都试一遍（id / 正文 / 时间） */
  function locateOnce(msg) {
    if (msg && msg.msg_id) {
      var byId = findRowByMsgId(msg.msg_id);
      if (byId) return byId;
    }
    if (msg && msg.chat) {
      var byText = findRow(msg);
      if (byText) return byText;
    }
    if (msg && msg.time) {
      var byTime = findRowByTime(msg.time);
      if (byTime) return byTime;
    }
    return null;
  }

  /**
   * 给别的模块用：等聊天面板渲染出来后，跳到指定消息
   * 场景：AI 提醒里的「去回复」→ 切到客户 → 再定位到客户提的那个问题
   * @param {Object} msg  {chat: '原文', msg_id: '可空', time: '可空'}
   * @param {Number} waitRounds  最多等多少次（每次 300ms），等聊天面板出消息
   */
  async function jumpToMsg(msg, waitRounds) {
    var rounds = (typeof waitRounds === 'number') ? waitRounds : 12;
    for (var i = 0; i < rounds; i++) {
      var box = document.getElementById('chatHistoryMessages');
      var hasBubbles = box && box.querySelector('.chat-bubble-row');
      if (hasBubbles) break;
      await new Promise(function (r) { setTimeout(r, 300); });
    }

    var _cnt = function () {
      return document.querySelectorAll('#chatHistoryMessages .chat-bubble-row').length;
    };
    console.log('[跳转] 开始', {
      msg_id: msg && msg.msg_id, chat: (msg && msg.chat || '').slice(0, 40),
      time: msg && msg.time, 当前渲染条数: _cnt(),
      已加载: (typeof chatState !== 'undefined') ? {
        allLoaded: chatState.allLoaded,
        hasMoreLocal: chatState.hasMoreLocal,
        conversationId: chatState.conversationId
      } : null
    });

    // ① 先在当前已渲染的消息里找
    var hit = locateOnce(msg);
    if (hit) { console.log('[跳转] 第①步 当前DOM命中'); flash(hit); return true; }

    // ② 没找到 → 把本地缓存全部翻出来再找（提醒指向的消息常常在几十条之前）
    await loadAllForJump(60);
    hit = locateOnce(msg);
    if (hit) { console.log('[跳转] 第②步 翻历史后命中，条数=', _cnt()); flash(hit); return true; }
    console.log('[跳转] 第②步 翻完仍未命中，条数=', _cnt());

    // ③ 本地不够 → 把整段会话一次性拉下来重渲染（最多 500 条），再找
    //    这一步比"一轮一轮翻"可靠：不在缓存里的老消息也能直接出现在 DOM 里
    try {
      if (typeof chatState !== 'undefined') {
        var cid = chatState.conversationId;
        var phoneForLoad = cid ? String(cid).split('+')[0] : '';
        if (cid && typeof pullConversationFromServer === 'function') {
          try { await pullConversationFromServer(cid); } catch (e1) { console.warn('[跳转] 拉取服务器记录失败', e1); }
        }
        if (phoneForLoad && typeof loadChatHistory === 'function') {
          var _oldPage = chatState.pageSize;
          try {
            chatState.pageSize = 500;          // 一次性渲染更多，避免"翻不到底"
            if (typeof ConversationSession !== 'undefined' && ConversationSession.get()) {
              ConversationSession.update(ConversationSession.get(), { pageSize: 500 });
            }
            await loadChatHistory(phoneForLoad);
            await new Promise(function (r) { setTimeout(r, 600); });
          } finally {
            chatState.pageSize = _oldPage;     // Phase 33：异常/切换也要恢复
            if (typeof ConversationSession !== 'undefined' && ConversationSession.get()) {
              ConversationSession.update(ConversationSession.get(), { pageSize: _oldPage });
            }
          }
          console.log('[跳转] 第③步 全量重渲染，条数=', _cnt());
        }
      }
    } catch (e) { console.warn('[跳转] 第③步 全量重渲染失败', e); }
    hit = locateOnce(msg);
    if (hit) { console.log('[跳转] 第③步 全量重渲染后命中'); flash(hit); return true; }

    // ④ 最后的兜底：再翻一轮（有些会话缓存是分页写的）
    await loadAllForJump(30);
    hit = locateOnce(msg);
    if (hit) { console.log('[跳转] 第④步 再次翻历史后命中'); flash(hit); return true; }

    // ⑤ 还是没有 → 看看这条到底在不在库里（给业务员一个明确提示）
    try {
      if (msg && (msg.msg_id || msg.chat)) {
        var all = (typeof ChatDB !== 'undefined' && chatState.conversationId)
          ? await ChatDB.getAllMessages(chatState.conversationId) : [];
        var found = (all || []).some(function (m) {
          if (msg.msg_id && (m.msg_id === msg.msg_id || m.id === msg.msg_id)) return true;
          return !!(msg.chat && normText(m.chat) === normText(msg.chat));
        });
        if (!found) {
          showJumpToast('这条消息在数据库里已经找不到了（可能被清理过）');
          console.warn('[跳转] 数据库里也没有这条消息', msg);
          return false;
        }
      }
    } catch (e) { /* 忽略 */ }

    console.warn('[跳转] 三种方式都没找到这条消息', {
      msg_id: msg && msg.msg_id, chat: msg && msg.chat, time: msg && msg.time
    });
    return false;
  }

  /** 按 msgid 找那一条（dataset.msgId 里存的是 msg_id 或 id） */
  function findRowByMsgId(mid) {
    var box = document.getElementById('chatHistoryMessages');
    if (!box || !mid) return null;
    var target = String(mid).trim();
    if (!target) return null;
    var rows = box.querySelectorAll('.chat-bubble-row');
    for (var i = 0; i < rows.length; i++) {
      var v = String(rows[i].dataset.msgId || '').trim();
      if (v && v === target) return rows[i];
      // 有些消息存的是 "true_xxx" / "false_xxx"，用包含关系再兜一层
      if (v && (v.indexOf(target) >= 0 || target.indexOf(v) >= 0) && target.length >= 10) {
        return rows[i];
      }
    }
    return null;
  }

  /** 按时间找「最接近的那条」消息（优先客户发的，±10 分钟内） */
  function findRowByTime(timeStr) {
    var box = document.getElementById('chatHistoryMessages');
    if (!box) return null;
    var target = parseTime(timeStr);
    if (!target) return null;

    var rows = box.querySelectorAll('.chat-bubble-row');
    var best = null, bestDiff = Infinity, bestIsUser = false;
    for (var i = 0; i < rows.length; i++) {
      var t = Number(rows[i].dataset.msgTime) || 0;
      if (!t) continue;
      var diff = Math.abs(t - target);
      var isUser = rows[i].classList.contains('received');
      if (diff <= 10 * 60 * 1000) {
        var better = (isUser && !bestIsUser) || ((isUser === bestIsUser) && diff < bestDiff);
        if (better) { best = rows[i]; bestDiff = diff; bestIsUser = isUser; }
      }
    }
    return best;
  }

  function parseTime(v) {
    if (!v) return 0;
    if (typeof v === 'number') return v;
    var s = String(v).trim();
    var t = Date.parse(s.replace(' ', 'T'));
    if (!isNaN(t)) return t;
    if (/^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}$/.test(s)) {
      t = Date.parse(s.replace(' ', 'T') + ':00');
      if (!isNaN(t)) return t;
    }
    return 0;
  }

  function openModal(options) {
    var phone = currentPhone();
    // 没选客户也能打开：自动进入「全部客户」模式
    var startGlobal = !!(options && options.global) || !phone;

    var overlay = document.createElement('div');
    overlay.className = 'client-info-modal-overlay';
    overlay.innerHTML =
      '<div class="client-info-modal chat-search-modal">' +
        '<h3>🔍 搜索聊天记录</h3>' +
        '<div class="client-info-modal-phone" id="chatSearchPhoneLabel">' +
          (startGlobal ? '全部客户 · ' + escapeHtml(RECIPIENT) : escapeHtml(phone)) + '</div>' +
        '<div class="chat-search-bar">' +
          '<input type="text" id="chatSearchInput" class="chat-search-input" ' +
                 'placeholder="输入关键词，例如 LCD / 报价 / quote / 型号" maxlength="100" />' +
          '<button type="button" class="btn-save" id="chatSearchGo">搜索</button>' +
          '<label class="chat-search-scope" title="勾选后搜索当前业务账号下所有客户">' +
            '<input type="checkbox" id="chatSearchAll"' + (startGlobal ? ' checked' : '') + ' /> 全部客户' +
          '</label>' +
        '</div>' +
        '<div class="chat-search-tip" id="chatSearchTip">' +
          (startGlobal
            ? '查的是当前业务账号下<strong>所有客户</strong>的聊天记录。点某一条会切到对应客户并跳到该消息'
            : '查的是这个客户的<strong>全部历史记录</strong>，包括 AI 暂停期间的对话。点某一条可跳回聊天位置') +
        '</div>' +
        '<div class="chat-search-results" id="chatSearchResults"></div>' +
        '<div class="client-info-modal-actions">' +
          '<button type="button" class="btn-cancel" id="chatSearchClose">关闭</button>' +
        '</div>' +
      '</div>';
    document.body.appendChild(overlay);

    var input = document.getElementById('chatSearchInput');
    var results = document.getElementById('chatSearchResults');
    var allBox = document.getElementById('chatSearchAll');
    var phoneLabel = document.getElementById('chatSearchPhoneLabel');
    var tipEl = document.getElementById('chatSearchTip');
    var timer = null;

    function isGlobal() { return !!(allBox && allBox.checked); }

    function refreshScopeText() {
      if (phoneLabel) {
        phoneLabel.textContent = isGlobal()
          ? ('全部客户 · ' + RECIPIENT)
          : phone;
      }
      if (tipEl) {
        tipEl.innerHTML = isGlobal()
          ? '查的是当前业务账号下<strong>所有客户</strong>的聊天记录。点某一条会切到对应客户并跳到该消息'
          : '查的是这个客户的<strong>全部历史记录</strong>，包括 AI 暂停期间的对话。点某一条可跳回聊天位置';
        tipEl.style.color = '';
      }
    }

    function close() {
      overlay.remove();
      document.removeEventListener('keydown', onKey);
    }

    function render(payload) {
      if (!payload || payload.status !== 'success') {
        results.innerHTML = '<div class="chat-search-empty">' +
          escapeHtml((payload && payload.message) || '搜索失败') + '</div>';
        return;
      }
      var list = payload.messages || [];
      if (!list.length) {
        results.innerHTML = '<div class="chat-search-empty">没有找到包含「' +
          escapeHtml(payload.keyword) + '」的消息</div>';
        return;
      }
      var head = '<div class="chat-search-count">共 ' + payload.total + ' 条' +
        (payload.total > payload.returned ? '，显示最近 ' + payload.returned + ' 条' : '') + '</div>';
      var items = list.map(function (m) {
        var isUser = m.role === 'user';
        var text = String(m.chat || '');
        var clipped = text.length > 300 ? text.slice(0, 300) + '…' : text;
        // 先把整条数据存起来，点击时按「客户 + 正文 + 时间」精确跳转
        var itemData = escapeHtml(JSON.stringify({
          chat: text,
          time: m.time || '',
          msg_id: m.msg_id || '',
          phone_number: m.phone_number || '',
          pushname: m.pushname || ''
        }));
        var customer = m.phone_number
          ? '<span class="chat-search-customer">' +
              escapeHtml(m.pushname || m.phone_number) +
              (m.pushname ? ' · ' + escapeHtml(m.phone_number) : '') +
            '</span>'
          : '';
        return '<div class="chat-search-item" data-payload="' + itemData + '">' +
          '<div class="chat-search-meta">' +
            customer +
            '<span class="chat-search-role ' + (isUser ? 'is-user' : 'is-out') + '">' +
              escapeHtml(m.role_label || (isUser ? '客户' : '业务员')) + '</span>' +
            '<span class="chat-search-time">' + escapeHtml(fmtTime(m.time)) + '</span>' +
          '</div>' +
          '<div class="chat-search-text">' + highlight(clipped, payload.keyword) + '</div>' +
        '</div>';
      }).join('');
      results.innerHTML = head + items;
    }

    async function doSearch() {
      var kw = (input.value || '').trim();
      if (!kw) { input.focus(); return; }
      if (!isGlobal() && !phone) {
        results.innerHTML = '<div class="chat-search-empty">请先在左侧选择一个客户，或勾选「全部客户」</div>';
        return;
      }
      results.innerHTML = '<div class="chat-search-empty">搜索中…</div>';
      try {
        var base = apiBase() + '/db/';
        var url;
        if (isGlobal()) {
          url = base + 'search_chat_all?recipient=' + encodeURIComponent(RECIPIENT) +
            '&q=' + encodeURIComponent(kw) + '&limit=' + MAX_LIMIT;
        } else {
          url = base + 'search_chat?userID=' + encodeURIComponent(phone) +
            '&recipient=' + encodeURIComponent(RECIPIENT) +
            '&q=' + encodeURIComponent(kw) + '&limit=' + MAX_LIMIT;
        }
        var r = await apiFetch(url);
        var data = await r.json();
        render(data);
      } catch (e) {
        results.innerHTML = '<div class="chat-search-empty">请求失败：' + escapeHtml(e.message) + '</div>';
      }
    }

    function onKey(e) {
      if (e.key === 'Escape') close();
    }

    /** 全局搜索结果：切到对应客户，再等聊天面板渲染出来 */
    async function switchToCustomer(phoneNumber, pushname) {
      var target = null;
      try {
        var list = (typeof customers !== 'undefined' && Array.isArray(customers)) ? customers : [];
        target = list.find(function (c) { return c.phone_number === phoneNumber; }) || null;
        if (!target && typeof globalCustomersCache === 'object' && globalCustomersCache) {
          Object.keys(globalCustomersCache).some(function (k) {
            var arr = globalCustomersCache[k];
            if (Array.isArray(arr)) {
              target = arr.find(function (c) { return c.phone_number === phoneNumber; }) || null;
            }
            return !!target;
          });
        }
      } catch (e) { target = null; }
      if (!target) {
        // 客户可能不在当前标签列表/缓存里（公海、其它状态），用最小对象也能打开聊天
        target = { phone_number: phoneNumber, pushname: pushname || '' };
      }
      try {
        if (typeof selectCustomer === 'function') {
          await selectCustomer(target, phoneNumber);
        } else {
          if (typeof selectedCustomer !== 'undefined') selectedCustomer = target;
          if (typeof renderDetailPanel === 'function') renderDetailPanel();
          if (typeof loadChatHistory === 'function') loadChatHistory(phoneNumber);
        }
      } catch (e) {
        console.warn('[搜索] 切换客户失败，直接加载聊天', e);
        if (typeof loadChatHistory === 'function') loadChatHistory(phoneNumber);
      }
      // 等气泡出现（最多约 3 秒）
      for (var i = 0; i < 12; i++) {
        var box = document.getElementById('chatHistoryMessages');
        if (box && box.querySelector('.chat-bubble-row')) return;
        await new Promise(function (r) { setTimeout(r, 250); });
      }
    }

    document.getElementById('chatSearchClose').addEventListener('click', close);
    document.getElementById('chatSearchGo').addEventListener('click', doSearch);
    if (allBox) {
      allBox.addEventListener('change', function () {
        refreshScopeText();
        if ((input.value || '').trim().length >= 2) doSearch();
      });
    }
    input.addEventListener('input', function () {
      clearTimeout(timer);
      if ((input.value || '').trim().length >= 2) {
        timer = setTimeout(doSearch, 400);      // 输入停 0.4 秒自动搜
      }
    });
    input.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') { clearTimeout(timer); doSearch(); }
    });
    overlay.addEventListener('click', function (e) {
      if (e.target === overlay) close();
    });
    results.addEventListener('click', async function (e) {
      var item = e.target.closest('.chat-search-item');
      if (!item) return;
      var msg = null;
      try { msg = JSON.parse(item.getAttribute('data-payload') || 'null'); } catch (err) { msg = null; }
      if (!msg) return;

      item.classList.add('is-jumping');
      var ok = false;
      try {
        if (msg.phone_number && (!selectedCustomer ||
            selectedCustomer.phone_number !== msg.phone_number)) {
          await switchToCustomer(msg.phone_number, msg.pushname);
        }
        ok = await jumpToMsg({
          chat: msg.chat,
          time: msg.time,
          msg_id: msg.msg_id
        });
      } catch (err) { ok = false; }
      item.classList.remove('is-jumping');

      if (ok) {
        close();
      } else {
        // 没找到：给出明确提示，而不是静默
        var hint = item.querySelector('.chat-search-text');
        if (hint) {
          hint.style.transition = 'background .2s';
          hint.style.background = '#fee2e2';
          setTimeout(function () { hint.style.background = ''; }, 1200);
        }
        var bar = document.getElementById('chatSearchTip');
        if (bar) {
          bar.innerHTML = '⚠️ 已把历史翻到底，也没找到这一条（可能已被删除或不在 archive 里）';
          bar.style.color = '#b91c1c';
        }
      }
    });
    document.addEventListener('keydown', onKey);

    input.focus();
  }

  function bind() {
    var btn = document.getElementById('chatSearchBtn');
    if (btn && !btn._bound) {
      btn._bound = true;
      btn.addEventListener('click', function (e) {
        e.preventDefault();
        openModal();
      });
    }
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', bind);
  } else {
    bind();
  }

  window.ChatSearch = { open: openModal, jumpToMsg: jumpToMsg };
})();
