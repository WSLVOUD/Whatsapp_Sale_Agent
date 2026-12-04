// ==================== AI 提醒（转人工通知）====================
// 顶部「🤖 AI提醒」按钮 + 下拉列表
// 数据来源：/agents/alerts（6003 自己）
// 每条提醒显示：时间 / 客户 / 客户的问题 / 「去回复」按钮

(function () {
  const POLL_MS = 20000;        // 20 秒轮询一次
  let alerts = [];
  let lastCount = -1;

  // ---------- 工具 ----------
  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function shortTime(t) {
    if (!t) return '';
    // "2026-10-23 17:04:12" -> "10-23 17:04"
    const m = String(t).match(/^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})/);
    return m ? `${m[2]}-${m[3]} ${m[4]}:${m[5]}` : String(t);
  }

  function currentRecipient() {
    // 和 CRM 其它模块保持一致：优先用 config.js 暴露的当前视角账号
    //   window.__CURRENT_VIEW__  = 管理员切视角后的账号，普通账号就是自己
    //   window.__AUTH_USER__     = 登录用户名
    // 管理员切视角时，提醒也跟着切到那个业务员
    try {
      if (window.__CURRENT_VIEW__) return String(window.__CURRENT_VIEW__);
      if (window.__AUTH_USER__) return String(window.__AUTH_USER__);
    } catch (e) { /* ignore */ }

    // 兜底：直接读 localStorage.auth_token
    try {
      const raw = localStorage.getItem('auth_token');
      if (!raw) return '';
      const d = JSON.parse(raw);
      return d.current_view || d.user || d.name || '';
    } catch (e) {
      return '';
    }
  }

  // ---------- 拉取 ----------
  async function fetchAlerts() {
    const recipient = currentRecipient();
    const url = `${BASE_URL}/agents/alerts?recipient=${encodeURIComponent(recipient)}&limit=100`;
    const res = await apiFetch(url, { headers: { Accept: 'application/json' } });
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const data = await res.json();
    alerts = data.data || [];
    renderBadge();
    renderList();
    syncCardDots();
  }

  /**
   * 把左侧客户卡片上的「AI 提醒」小角标和内存里的提醒同步。
   * 以前只在整表重绘时才更新，所以点「已处理」之后卡片上的角标还挂着，
   * 看起来像「提醒面板清空了、卡片还显示」。
   */
  function syncCardDots() {
    try {
      let leftAny = false;
      document.querySelectorAll('[data-ai-alert-phone]').forEach(el => {
        const phone = el.getAttribute('data-ai-alert-phone');
        const n = alerts.filter(a => a.phone_number === phone).length;
        if (n > 0) {
          el.textContent = 'AI ' + (n > 99 ? '99+' : n);
          el.title = n + ' 条 AI 提醒需要处理（与未读消息数无关）';
          leftAny = true;
        } else {
          el.remove();   // 处理完了，角标立刻消失
        }
      });
      // 还有提醒但没有角标（新来的）→ 重绘一次列表补上
      if (!leftAny && alerts.length > 0 && typeof renderCustomerList === 'function') {
        renderCustomerList();
      }
    } catch (e) {
      console.warn('[AI提醒] 同步卡片角标失败（忽略）', e);
    }
  }

  // ---------- 渲染角标 ----------
  function renderBadge() {
    const badge = document.getElementById('aiAlertBadge');
    if (!badge) return;
    const n = alerts.length;
    if (n > 0) {
      badge.textContent = n > 99 ? '99+' : String(n);
      badge.style.display = 'inline-block';
      // 有新提醒时按钮轻微闪烁
      if (lastCount >= 0 && n > lastCount) {
        const btn = document.getElementById('aiAlertBtn');
        if (btn) {
          btn.style.transition = 'background .25s';
          btn.style.background = '#fde68a';
          setTimeout(() => { btn.style.background = '#eef2ff'; }, 1200);
        }
      }
    } else {
      badge.style.display = 'none';
    }
    lastCount = n;
  }

  // ---------- 渲染下拉列表 ----------
  function renderList() {
    const box = document.getElementById('aiAlertDropdown');
    if (!box) return;

    if (!alerts.length) {
      box.innerHTML = `
        <div class="ai-alert-empty">
          <div style="font-size:26px;margin-bottom:6px;">✅</div>
          <div>暂时没有需要人工处理的消息</div>
        </div>`;
      return;
    }

    // 每条提醒单独一行；同一客户 + 同一句原话只显示一次（旧数据可能重复）
    const seen = new Set();
    const list = alerts.slice()
      .sort((x, y) => String(y.created_at).localeCompare(String(x.created_at)))
      .filter(a => {
        const key = (a.recipient || '') + '|' + (a.phone_number || '') + '|' +
          String(a.question || '').replace(/^\s*(user|ai|assistant)\s*:\s*/i, '').trim();
        if (seen.has(key)) return false;
        seen.add(key);
        return true;
      });

    box.innerHTML = `
      <div class="ai-alert-header">
        <span>🤖 需要你回答（${list.length}）</span>
        <span class="ai-alert-header-actions">
          <button class="ai-alert-clear-all" onclick="window.AIAlerts.clearAll()">🧹 一键清除</button>
          <button class="ai-alert-refresh" onclick="window.AIAlerts.refresh()">刷新</button>
        </span>
      </div>
      <div class="ai-alert-body">
        ${list.map(a => {
          const q = String(a.question || '')
            .replace(/^\s*(user|ai|assistant)\s*:\s*/i, '')
            .trim();
          return `
          <div class="ai-alert-item" data-id="${a.id}" data-phone="${esc(a.phone_number)}" data-q="${esc(a.question || '')}">
            <div class="ai-alert-top">
              <span class="ai-alert-time">🕐 ${esc(shortTime(a.created_at))}</span>
              <span class="ai-alert-who">${esc(a.pushname || a.phone_number)}</span>
            </div>
            <div class="ai-alert-q">
              ${q
                ? `<div class="ai-alert-question">“${esc(q.length > 160 ? q.slice(0, 160) + '…' : q)}”</div>`
                : '<span style="color:#94a3b8;">（这条提醒没有记录客户原话）</span>'}
              <div class="ai-alert-hint"><span class="ai-alert-hint-loading">需要回答：分析中…</span></div>
            </div>
            <div class="ai-alert-actions">
              <button class="ai-alert-go" data-phone="${esc(a.phone_number)}" data-state="${a.state_follow || 0}" data-question="${esc(a.question || '')}" data-time="${esc(a.message_time || a.created_at || '')}" data-msgid="${esc(a.message_id || '')}">
                💬 去回复
              </button>
              <button class="ai-alert-done" data-id="${a.id}">✓ 已处理</button>
            </div>
          </div>`;
        }).join('')}
      </div>`;

    // 逐行取「这一条要回答什么」（后端按客户原话生成，带缓存）
    list.forEach(a => fillHint(a));

    // 绑定事件
    box.querySelectorAll('.ai-alert-go').forEach(btn => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        jumpToCustomer(btn.dataset.phone, parseInt(btn.dataset.state || '0', 10),
                       btn.dataset.question || '', btn.dataset.time || '',
                       btn.dataset.msgid || '');
      });
    });
    box.querySelectorAll('.ai-alert-done').forEach(btn => {
      btn.addEventListener('click', async (e) => {
        e.stopPropagation();
        await resolveAlert(btn.dataset.id);
      });
    });
  }

  // ---------- 每条提醒的一行「需要回答什么」----------
  const hintCache = {};   // { phone|question : hint }

  async function fillHint(a) {
    const item = document.querySelector(`.ai-alert-item[data-id="${a.id}"]`);
    if (!item) return;
    const box = item.querySelector('.ai-alert-hint');
    const q = String(a.question || '')
      .replace(/^\s*(user|ai|assistant)\s*:\s*/i, '').trim();
    if (!q) { box.innerHTML = ''; return; }

    const recipient = a.recipient || currentRecipient();
    const key = recipient + '|' + (a.phone_number || '') + '|' + q;
    if (hintCache[key]) {
      box.innerHTML = `<span class="ai-alert-hint-text">需要回答：${esc(hintCache[key])}</span>`;
      return;
    }
    try {
      const r = await apiFetch(`${BASE_URL}/agents/alerts/hint?phone=${encodeURIComponent(a.phone_number)}&recipient=${encodeURIComponent(recipient)}&question=${encodeURIComponent(q)}`);
      const d = await r.json();
      const live = document.querySelector(`.ai-alert-item[data-id="${a.id}"] .ai-alert-hint`);
      if (!live) return;
      if (d && d.hint) {
        hintCache[key] = d.hint;
        live.innerHTML = `<span class="ai-alert-hint-text">需要回答：${esc(d.hint)}</span>`;
      } else {
        live.innerHTML = `<span class="ai-alert-hint-text" style="color:#b45309;">需要回答：${esc(reasonLabel(a.summary))}</span>`;
      }
    } catch (e) {
      const live = document.querySelector(`.ai-alert-item[data-id="${a.id}"] .ai-alert-hint`);
      if (live) live.innerHTML = `<span class="ai-alert-hint-text" style="color:#b45309;">需要回答：${esc(reasonLabel(a.summary))}</span>`;
    }
  }

  // ---------- AI 提炼「需要人工介入的问题」----------
  const analyzed = {};   // { "recipient|phone": {summary, issues} }

  async function analyzeAlert(phone, alertId, recipient = currentRecipient()) {
    const boxes = document.querySelectorAll(`.ai-alert-q[data-issue-for="${phone}"]`);
    if (!boxes.length) return;

    const cacheKey = `${recipient}|${phone}`;
    if (analyzed[cacheKey]) {
      boxes.forEach(b => renderIssues(b, analyzed[cacheKey]));
      return;
    }

    try {
      const res = await apiFetch(
        `${BASE_URL}/agents/alerts/analyze?phone=${encodeURIComponent(phone)}&recipient=${encodeURIComponent(recipient)}&alert_id=${encodeURIComponent(alertId || 0)}`,
      );
      const d = await res.json();
      analyzed[cacheKey] = { summary: d.summary || '', issues: d.issues || [], failed: !!d.failed };
      // 同一个客户可能有多条提醒 → 全部刷成同一个结果（以前只更新第一条，其余一直停在"正在分析…"）
      document.querySelectorAll(`.ai-alert-q[data-issue-for="${phone}"]`)
        .forEach(b => renderIssues(b, analyzed[cacheKey]));
    } catch (err) {
      document.querySelectorAll(`.ai-alert-q[data-issue-for="${phone}"]`)
        .forEach(b => { b.innerHTML = '<span style="color:#dc2626;">（分析失败，请刷新）</span>'; });
    }
  }

  function renderIssues(box, data) {
    if (data && data.failed) {
      box.innerHTML = '<span style="color:#dc2626;">⚠️ AI 分析接口异常，暂时无法提炼问题（详情看 6003 日志）</span>';
      return;
    }
    const issues = data.issues || [];
    if (!issues.length) {
      box.innerHTML = '<span style="color:#94a3b8;">✅ 没有需要人工介入的问题</span>';
      return;
    }
    box.innerHTML = issues.map(t => `<div class="ai-issue-line">• ${esc(t)}</div>`).join('');
  }

  // ---------- 跳到客户聊天界面（并定位到客户提的那个问题）----------
  /** 切完客户后，把聊天面板滚到「问题原句」那一条 */
  async function focusQuestion(question, alertTime, msgId) {
    // alert.question 形如 "user: ok" / "ai: ..."，去掉角色前缀再匹配
    const text = String(question || '').replace(/^\s*(user|ai|assistant)\s*:\s*/i, '').trim();
    const hasJump = window.ChatSearch && typeof window.ChatSearch.jumpToMsg === 'function';
    if (!hasJump) return;

    // 一次调用里按 id → 正文 → 时间 依次尝试（chat-search 内部已按这个顺序回落）
    let ok = false;
    try {
      ok = await window.ChatSearch.jumpToMsg({
        msg_id: msgId || '',
        chat: text,
        time: alertTime || ''
      });
    } catch (e) { /* 忽略 */ }

    // 还是没定位到 → 至少滚到最新一条，别让业务员自己找
    if (!ok) {
      const box = document.getElementById('chatHistoryMessages');
      if (box) {
        const rows = box.querySelectorAll('.chat-bubble-row');
        if (rows.length) {
          rows[rows.length - 1].scrollIntoView({ behavior: 'smooth', block: 'center' });
        }
      }
    }
  }

  /** 让左侧客户卡片变成选中态并滚动到可见位置（卡片不在当前 tab 时会自动补切） */
  async function ensureCardVisible(phone, stateHint) {
    const findCard = () => document.querySelector(
      `.customer-item[data-phone="${String(phone).replace(/"/g, '')}"]`);

    let card = findCard();
    if (!card) {
      // 当前 tab 里没有这个客户（例如客户在成交/激活，而左边停在跟进）→ 切到它所在的状态
      const st = Number.isFinite(stateHint) ? stateHint : 0;
      const stateToTab = { 0: 'follow', 1: 'activate', 2: 'pressure', 3: 'deal', 4: 'public', 5: 'notarget' };
      const tabKey = stateToTab[st] || 'follow';
      const tab = document.querySelector(`.tab[data-tab="${tabKey}"]`);
      if (tab && typeof currentState !== 'undefined' && currentState !== st) {
        tab.click();
      }
      // 等列表重新渲染出来（最多 3 秒）
      for (let i = 0; i < 15 && !card; i++) {
        await new Promise(r => setTimeout(r, 200));
        card = findCard();
      }
    }
    if (!card) return false;

    // 先清掉别的卡片的选中态，再给目标加（renderCustomerList 只认 selectedCustomer，这里是兜底）
    document.querySelectorAll('.customer-item.selected')
      .forEach(el => { if (el !== card) el.classList.remove('selected'); });
    card.classList.add('selected');
    card.scrollIntoView({ block: 'center', behavior: 'smooth' });
    return true;
  }

  async function jumpToCustomer(phone, state, question, alertTime, msgId) {
    hideDropdown();
    try {
      // 切到客户所在的状态 tab（0~4）
      const st = Number.isFinite(state) ? state : 0;
      if (typeof currentState !== 'undefined' && currentState !== st) {
        // 找到对应的 tab 按钮并点击
        const tabs = document.querySelectorAll('.tab[data-tab]');
        const stateToTab = { 0: 'follow', 1: 'activate', 2: 'pressure', 3: 'deal', 4: 'public', 5: 'notarget' };
        const tabKey = stateToTab[st] || 'follow';
        for (const t of tabs) {
          if (t.dataset.tab === tabKey) { t.click(); break; }
        }
        await new Promise(r => setTimeout(r, 600));
      }

      // 在已加载的列表里找这个客户
      const list = (typeof customers !== 'undefined' && Array.isArray(customers)) ? customers : [];
      let target = list.find(c => c.phone_number === phone);

      if (!target) {
        // 当前状态列表里没有 → 用全局搜索（跨状态）再找一次
        const search = document.getElementById('customerSearchInput');
        if (search) {
          search.value = phone;
          search.dispatchEvent(new Event('input', { bubbles: true }));
          await new Promise(r => setTimeout(r, 900));
          const list2 = (typeof customers !== 'undefined' && Array.isArray(customers)) ? customers : [];
          const t2 = list2.find(c => c.phone_number === phone);
          if (t2 && typeof selectCustomer === 'function') {
            await selectCustomer(t2, phone);
            await ensureCardVisible(phone, st);
            await focusQuestion(question, alertTime, msgId);
            return;
          }
        }
        alert(
          '在 CRM 里没找到这个客户：\n\n' + phone +
          '\n\n可能原因：\n' +
          '· 客户还没进 customers 表，只有 new_client 记录\n' +
          '· 客户在公海或其它状态，当前标签页不显示\n' +
          '· 这是群聊号码（@g.us）\n\n' +
          '号码已经填进左侧搜索框，可以手动确认。'
        );
        return;
      }

      if (typeof selectCustomer === 'function') {
        console.log('[AI提醒] 切客户', phone, '目标对象=', target);
        try {
          await selectCustomer(target, phone);
        } catch (e) {
          // 切换过程里任何一步抛错（脚本缓存、翻译下拉、画像…）都不能让整次跳转失效
          console.warn('[AI提醒] selectCustomer 抛错，改用兜底切换', e);
          try {
            // Phase 33：selectedCustomer 是脚本作用域的 let，不是 window 属性；
            // 之前写 window.selectedCustomer 是空操作，导致详情面板停留在旧客户。
            if (typeof selectedCustomer !== 'undefined') selectedCustomer = target;
            if (typeof renderDetailPanel === 'function') renderDetailPanel();
            if (typeof loadChatHistory === 'function') loadChatHistory(phone);
          } catch (e2) { console.warn('[AI提醒] 兜底切换也失败', e2); }
        }
        // 关键：让左边卡片跟着滚到可见位置并高亮（否则聊天开了、左边还停在别处）
        await ensureCardVisible(phone, st);
        await focusQuestion(question, alertTime, msgId);
      } else {
        console.warn('[AI提醒] selectCustomer 不存在，无法切换客户');
      }
    } catch (err) {
      console.error('[AI提醒] 跳转失败', err);
    }
  }

  // ---------- 一键清除（当前业务员名下全部未处理提醒） ----------
  async function clearAll() {
    if (!alerts.length) return;
    const n = alerts.length;
    if (typeof confirm === 'function' &&
        !confirm(`确定一键清除全部 ${n} 条 AI 提醒吗？\n清除后可以在聊天里继续跟进，不会删除聊天记录。`)) {
      return;
    }
    const btn = document.querySelector('.ai-alert-clear-all');
    if (btn) {
      btn.disabled = true;
      btn.textContent = '清除中…';
    }
    try {
      const recipient = currentRecipient();
      const r = await apiFetch(
        `${BASE_URL}/agents/alerts/resolve_all?recipient=${encodeURIComponent(recipient)}`,
        { method: 'POST', headers: { Accept: 'application/json' } });
      const d = await r.json().catch(() => ({}));
      if (!r.ok || (d && d.status && d.status !== 'success')) {
        throw new Error((d && (d.message || d.status)) || ('HTTP ' + r.status));
      }
      alerts = [];
      renderBadge();
      renderList();
      syncCardDots();
      // 再拉一次，和服务端对齐（多标签页/轮询期间可能又来了新提醒）
      fetchAlerts().catch(() => {});
    } catch (e) {
      console.error('[AI提醒] 一键清除失败:', e);
      if (typeof alert === 'function') alert('一键清除失败：' + (e && e.message ? e.message : e));
      renderList();
    }
  }

  // ---------- 标记已处理 ----------
  async function resolveAlert(id) {
    try {
      await apiFetch(`${BASE_URL}/agents/alerts/resolve?id=${encodeURIComponent(id)}`, { method: 'POST' });
      await fetchAlerts();
    } catch (e) {
      console.error('[AI提醒] 标记失败', e);
    }
  }

  // ---------- 下拉开关 ----------
  function toggleDropdown(e) {
    if (e) e.stopPropagation();
    const box = document.getElementById('aiAlertDropdown');
    if (!box) return;
    const visible = box.style.display === 'block';
    if (visible) {
      hideDropdown();
    } else {
      box.style.display = 'block';
      fetchAlerts().catch(() => {});
    }
  }

  function hideDropdown() {
    const box = document.getElementById('aiAlertDropdown');
    if (box) box.style.display = 'none';
  }

  // ---------- 初始化 ----------
  let _inited = false;

  function init() {
    if (_inited) return;                 // Phase 33：重复初始化不得叠加监听/定时器
    const btn = document.getElementById('aiAlertBtn');
    if (!btn) return;
    _inited = true;

    btn.addEventListener('click', toggleDropdown);
    document.addEventListener('click', (e) => {
      const box = document.getElementById('aiAlertDropdown');
      if (!box || box.style.display !== 'block') return;
      if (box.contains(e.target) || btn.contains(e.target)) return;
      hideDropdown();
    });

    fetchAlerts().catch(() => {});

    // Phase 33：轮询登记到 AppTasks —— 隐藏页暂停、恢复补跑、防并发重入。
    if (window.AppTasks) {
      AppTasks.register('alerts-poll', {
        intervalMs: POLL_MS,
        pauseWhenHidden: true,
        catchUpOnVisible: true,
        run: () => fetchAlerts()
      });
      if (AppTasks.started) AppTasks.start('alerts-poll');
    } else {
      setInterval(() => { fetchAlerts().catch(() => {}); }, POLL_MS);
    }
  }


  // ---------- 把 reason 代码翻成中文，说明这条提醒是什么问题 ----------
  function reasonLabel(reason) {
    const r = String(reason || '').toLowerCase();
    if (r.includes('closing') || r.includes('solution_pending')) return '需求已收完待出方案';
    if (r.includes('customer_info_complete')) return '客户信息已收齐';
    if (r.includes('hand_off')) return '特殊问题需人工';
    if (r.includes('ifp_closing')) return 'IFP 需求已收完';
    return '待处理提醒';
  }

  // ---------- 单个客户的提醒数量 ----------
  function countFor(phone) {
    if (!phone) return 0;
    return alerts.filter(a => a.phone_number === phone).length;
  }

  // ---------- 打开某个客户的提醒悬浮窗 ----------
  function openFor(phone) {
    if (!phone) return;
    const mine = alerts.filter(a => a.phone_number === phone);
    const name = (mine[0] && (mine[0].pushname || mine[0].phone_number)) || phone;

    // 简单模态：遮罩 + 约 1/3 屏宽的面板
    let mask = document.getElementById('aiCustomerMask');
    if (!mask) {
      mask = document.createElement('div');
      mask.id = 'aiCustomerMask';
      mask.className = 'ai-cust-mask';
      mask.innerHTML = `
        <div class="ai-cust-panel" id="aiCustomerPanel">
          <div class="ai-cust-head">
            <span id="aiCustTitle">🤖 AI 提醒</span>
            <button class="ai-cust-close" id="aiCustClose">✕</button>
          </div>
          <div class="ai-cust-body" id="aiCustBody"></div>
        </div>`;
      document.body.appendChild(mask);
      mask.addEventListener('click', (e) => {
        if (e.target === mask) hideCustomerPanel();
      });
      document.getElementById('aiCustClose').addEventListener('click', hideCustomerPanel);
    }
    mask.style.display = 'flex';

    const body = document.getElementById('aiCustBody');
    document.getElementById('aiCustTitle').textContent = `🤖 AI 提醒 · ${name}（${mine.length} 条）`;

    // 没有未处理的提醒：直接显示空状态，不要再让 AI 分析一遍
    // （以前会去调 analyze，把已经处理掉的历史问题又列出来，看起来像"0 条却有 3 个问题"）
    if (!mine.length) {
      body.innerHTML = `
        <div class="ai-cust-empty" style="padding:18px 4px;text-align:center;">
          ✅ 这个客户当前没有未处理的 AI 提醒
        </div>
        <div class="ai-cust-actions" style="justify-content:center;">
          <button class="ai-alert-done" id="aiAnalyzeAnyway">🤖 仍要看一次对话分析</button>
          <button class="ai-alert-done" id="aiCloseEmpty">关闭</button>
        </div>`;
      document.getElementById('aiCloseEmpty').addEventListener('click', hideCustomerPanel);
      document.getElementById('aiAnalyzeAnyway').addEventListener('click', () => runAnalyze(phone, mine, body));
      return;
    }

    body.innerHTML = '<div class="ai-cust-loading">🤖 正在分析这个客户的对话…</div>';
    runAnalyze(phone, mine, body);
  }

  function runAnalyze(phone, mine, body) {
    const name = (mine[0] && (mine[0].pushname || mine[0].phone_number)) || phone;
    body.innerHTML = '<div class="ai-cust-loading">🤖 正在分析这个客户的对话…</div>';
    document.getElementById('aiCustTitle').textContent = `🤖 AI 提醒 · ${name}（${mine.length} 条）`;

    const alertId = (mine[0] && mine[0].id) || 0;
    const recipient = (mine[0] && mine[0].recipient) || currentRecipient();
    apiFetch(`${BASE_URL}/agents/alerts/analyze?phone=${encodeURIComponent(phone)}&recipient=${encodeURIComponent(recipient)}&alert_id=${alertId}`)
      .then(r => r.json())
      .then(d => {
        const issues = d.issues || [];
        const groups = Array.isArray(d.groups) ? d.groups : [];
        const hasIssues = issues.length > 0;

        // 标题里把两个数字都说清楚：
        //   卡片上的「AI n」= 这个客户积压的提醒条数
        //   下面列出的 = AI 从对话里提炼出的待回答问题数（两者不一定相等）
        const _titleEl = document.getElementById('aiCustTitle');
        if (_titleEl) {
          _titleEl.textContent = hasIssues
            ? `AI 提醒 · ${name}（${mine.length} 条提醒 · ${issues.length} 个问题）`
            : `AI 提醒 · ${name}（${mine.length} 条提醒）`;
        }

        // 按提醒分组渲染：哪条提醒 → 它对应的几个问题
        const groupHtml = groups.map((g, gi) => {
          const list = (g.issues || []);
          const when = esc(shortTime(g.created_at || ''));
          const q = esc((g.question || '').slice(0, 120));
          const head = `提醒 ${gi + 1}${when ? ' · ' + when : ''}`;
          const btn = g.alert_id
            ? `<button class="ai-alert-done" data-id="${g.alert_id}">✓ 这条已处理</button>`
            : '';
          return `<div class="ai-cust-issue-group">
              <div class="ai-cust-group-head">${head}</div>
              ${q ? `<div class="ai-cust-group-quote">客户原话：${q}</div>` : ''}
              ${list.length
                ? list.map((t, i) => `<div class="ai-cust-issue">${i + 1}. ${esc(t)}</div>`).join('')
                : '<div class="ai-cust-issue" style="color:#94a3b8;">（这条提醒没有对应的问题，直接处理即可）</div>'}
              ${btn ? `<div class="ai-cust-issue-actions">${btn}</div>` : ''}
            </div>`;
        }).join('');

        body.innerHTML = `
          <div class="ai-cust-summary-title">📋 这个客户与 AI 的聊天总结</div>
          <div class="ai-cust-summary">${esc(d.summary || '（暂无总结）')}</div>
          <div class="ai-cust-issues-title">${d.failed && !hasIssues
            ? '⚠️ AI 分析暂时失败'
            : (hasIssues ? '⚠️ 需要你回答的问题（' + issues.length + ' 个，分属 ' + mine.length + ' 条提醒）'
                         : '✅ 没有需要人工介入的问题')}</div>
          ${hasIssues
            ? groupHtml
            : (d.failed
                ? '<div class="ai-cust-empty" style="color:#b91c1c;">AI 接口这次没返回结果，请点下面「仍要看一次对话分析」重试，或直接看聊天记录。</div>'
                : '<div class="ai-cust-empty">AI 已经在正常接待这个客户，这些提醒只是流程通知，不需要你介入。</div>')}
          <div class="ai-cust-actions">
            ${hasIssues
              ? `<button class="ai-alert-done" id="aiClearAll">✓ 全部标记已处理（${mine.length} 条）</button>`
              : `<button class="ai-alert-done" id="aiClearAll">✓ 全部标记已处理（${mine.length} 条，无人工介入）</button>`}
          </div>`;

        const clearAllBtn = document.getElementById('aiClearAll');
        if (clearAllBtn) {
          clearAllBtn.addEventListener('click', async () => {
            await Promise.all(mine.map(a => resolveAlert(a.id)));
            hideCustomerPanel();
            if (typeof renderCustomerList === 'function') renderCustomerList();
          });
        }

        body.querySelectorAll('.ai-alert-done[data-id]').forEach(btn => {
          btn.addEventListener('click', async () => {
            await resolveAlert(btn.dataset.id);
            hideCustomerPanel();
            if (typeof renderCustomerList === 'function') renderCustomerList();
          });
        });
      })
      .catch(() => {
        body.innerHTML = '<div class="ai-cust-empty">分析失败，请重试</div>';
      });
  }

  function hideCustomerPanel() {
    const mask = document.getElementById('aiCustomerMask');
    if (mask) mask.style.display = 'none';
  }

  window.AIAlerts = { refresh: fetchAlerts, jumpToCustomer, resolveAlert, clearAll, toggle: toggleDropdown, analyze: analyzeAlert, countFor: countFor, openFor: openFor };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
