/**
 * AI 接入开关（暂停 / 恢复 AI 自动回复）
 *
 * 状态存在 new_client.ai_state：1 = AI 接入，0 = AI 暂停
 * 切换接口：POST /follower/ai_state?phone=xxx&enabled=1|0
 * 查询接口：GET  /follower/ai_state?phone=xxx
 */

const AI_SWITCH = { phone: null, on: null, loading: false };

// Phase 33：把状态对象暴露到 window。
// followup.js 的「切换 Agent」分支会用 window.AI_SWITCH 判断并立刻更新按钮状态；
// 以前只声明了词法变量、没有 window 属性，那个 if 永远不成立，导致
// “切换成功但界面还显示暂停 AI”。window 别名与词法变量指向同一个对象。
window.AI_SWITCH = AI_SWITCH;

/** 画按钮（三种状态：无客户隐藏 / 已激活 / 可激活） */
function renderAiSwitchBtn() {
  const btn = document.getElementById('aiSwitchBtn');
  if (!btn) return;

  const _pill = document.getElementById('aiStatePill');
  if (!AI_SWITCH.phone) {
    btn.style.display = 'none';
    if (_pill) _pill.style.display = 'none';
    return;
  }
  btn.style.display = '';

  if (AI_SWITCH.on === null) {
    if (_pill) _pill.style.display = 'none';
    btn.textContent = '⏳ 读取中';
    btn.classList.remove('ai-on', 'ai-off');
    btn.disabled = true;
    btn.title = '正在读取 AI 状态';
    return;
  }

  const on = !!AI_SWITCH.on;
  const pill = document.getElementById('aiStatePill');

  // 方案 A：AI 开着时显示成「状态标签」，不再做成一个点不动的按钮（容易被当成坏了）
  if (on) {
    btn.style.display = 'none';
    if (pill) {
      pill.style.display = '';
      pill.title = 'AI 正在自动回复客户（要暂停请点 🤝 暂停AI）';
    }
  } else {
    if (pill) pill.style.display = 'none';
    btn.style.display = '';
    btn.textContent = '🤝🤝 接入AI';
    btn.classList.remove('ai-on');
    btn.classList.add('ai-off');
    btn.disabled = false;
    btn.title = '点击接入：会给客户发 🤝🤝 并恢复 AI 自动回复';
  }

  // 顺手同步「谁来接待」下拉（这两个维度是分开的）
  try {
    if (typeof window.renderAgentModeSelect === 'function') {
      window.renderAgentModeSelect(AI_SWITCH.phone, FOLLOWUP && FOLLOWUP.mode ? FOLLOWUP.mode : 'turing');
    }
  } catch (e) { /* 忽略 */ }
}

/** 选中客户时调用：拉取该客户的 AI 状态
 *  @param {string} phone 客户号
 *  @param {boolean} silent true 时不显示"读取中"，避免轮询闪烁
 */
async function refreshAiSwitch(phone, silent) {
  AI_SWITCH.phone = phone || null;
  const prev = AI_SWITCH.on;
  if (!silent) AI_SWITCH.on = null;
  renderAiSwitchBtn();
  if (!phone) return;

  try {
    const resp = await apiFetch(
      `${BASE_URL}/follower/ai_state?phone=${encodeURIComponent(phone)}`
      + `&recipient=${encodeURIComponent(RECIPIENT)}`);
    const data = await resp.json();
    // 防止请求返回时客户已经被切走了
    if (AI_SWITCH.phone !== phone) return;
    if (data && data.state === 'success') {
      const next = !!data.ai_on;
      AI_SWITCH.on = next;
      renderAiSwitchBtn();
      // 静默刷新时若状态真的变了（比如业务员在 WhatsApp 手打 🤝），给个轻提示
      if (silent && prev !== null && prev !== next) {
        showAiSwitchToast(next ? '状态已同步：AI 已激活' : '状态已同步：AI 已暂停');
      }
    }
  } catch (err) {
    console.error('读取 AI 状态失败:', err);
  }
}

// ===== 定时轮询 =====
// 目的：业务员在 WhatsApp 里手打 🤝（不经过 CRM 按钮）时，前端也能自动同步状态
const AI_SWITCH_POLL_MS = 10000;
let _aiPollTimer = null;

function startAiStatePolling() {
  stopAiStatePolling();
  _aiPollTimer = setInterval(async () => {
    if (document.hidden) return;        // 页面切到后台，不轮询
    if (!AI_SWITCH.phone) return;       // 没选中客户
    if (AI_SWITCH.loading) return;      // 正在激活，避免打架
    if (AI_SWITCH.polling) return;      // 上一次请求还没回来
    AI_SWITCH.polling = true;
    try {
      await refreshAiSwitch(AI_SWITCH.phone, true);
    } finally {
      AI_SWITCH.polling = false;
    }
  }, AI_SWITCH_POLL_MS);
}

function stopAiStatePolling() {
  if (_aiPollTimer) {
    clearInterval(_aiPollTimer);
    _aiPollTimer = null;
  }
}

/**
 * 点 🤝 且消息发送成功后调用：立即把按钮切回「🤝🤝 接入AI」
 * 采用乐观更新 —— 不等后端（握手链路要 1~3 秒才改完 ai_state）
 * 6 秒后再静默核对一次：若后端其实没停（WhatsApp 回推失败），把按钮改回去并提示
 */
function markAiPaused(phone) {
  if (!phone) return;
  AI_SWITCH.phone = phone;
  AI_SWITCH.on = false;
  renderAiSwitchBtn();
  showAiSwitchToast('🤝 已发送，AI 已暂停');

  // 本地先认定「已暂停」，60 秒内优先于列表接口返回的旧值，
  // 否则卡片会被旧数据改回「AI 开」，必须刷新页面才变
  try { window.__aiOverride.set(phone, { v: 0, t: Date.now() }); } catch (e) {}

  // 同步内存里的客户对象 + 刷新左侧卡片上的 AI 标识
  if (typeof customers !== 'undefined' && Array.isArray(customers)) {
    const cust = customers.find(c => c.phone_number === phone);
    if (cust) cust.ai_state = 0;
    // 同步 AI 状态缓存（customer-list.js 里的补查缓存），避免卡片又被改回旧值
    try { if (window.__aiStateCache) window.__aiStateCache.set(phone, { v: 0, t: Date.now() }); } catch (e) {}
    if (typeof renderCustomerList === 'function') renderCustomerList();
  }

  // 暂停后右侧「AI 生成话术/计划」面板要跟着变（否则还显示"待发送"）
  // 表情走的是 WhatsApp → n8n → 6001 → 6003，落库有几秒延迟，所以刷新两次
  try {
    if (typeof loadFollowupPlan === 'function') loadFollowupPlan(phone);
    setTimeout(() => {
      if (AI_SWITCH.phone !== phone) return;
      try { if (typeof loadFollowupPlan === 'function') loadFollowupPlan(phone); } catch (e) {}
    }, 4000);
  } catch (e) {}

  setTimeout(async () => {
    if (AI_SWITCH.phone !== phone) return;   // 客户已切走
    await refreshAiSwitch(phone, true);
    try {
      if (typeof loadFollowupPlan === 'function') loadFollowupPlan(phone);
    } catch (e) {}
    if (AI_SWITCH.on === true) {
      showAiSwitchToast('⚠️ 握手可能没生效，AI 仍在自动回复');
    } else {
      // 服务端已经停了 → 撤掉本地覆盖
      try { window.__aiOverride.delete(phone); } catch (e) {}
    }
  }, 6000);
}

/** 点击激活：先给客户发两个连续 🤝（🤝🤝，和单个 🤝 对称的暗号），再调接口激活 AI */
async function activateAi() {
  const phone = AI_SWITCH.phone;
  if (!phone || AI_SWITCH.loading) return;
  if (AI_SWITCH.on) return;   // 已经是激活状态，不用再点

  const btn = document.getElementById('aiSwitchBtn');
  AI_SWITCH.loading = true;
  if (btn) btn.disabled = true;

  // ① 先发暗号表情（失败不影响后面的接口调用）
  try {
    const toNumber = formatPhoneForDisplay(phone);
    if (toNumber && typeof sendMessage === 'function') {
      await sendMessage(toNumber, '🤝🤝');
      // n8n 收到含 🤝 的消息会走"表情分支"，不会存进聊天记录，
      // 所以这里补一条本地回显，否则 CRM 聊天框里看不到这条消息
      if (typeof appendMessageToChat === 'function') {
        appendMessageToChat({ chat: '🤝🤝', role: 'ai', time: new Date().toISOString() });
      }
    }
  } catch (err) {
    console.warn('发送激活表情失败（不影响激活）:', err);
  }

  // ② 激活 AI —— 以「右边下拉框当前选的 Agent」为准
  //    /follower/agent_mode 本身就会：设 agent_mode + 解除暂停 + 用该 Agent 发第一条，
  //    所以这里按选中的 mode 调一次即可，不能写死 turing。
  try {
    if (typeof refreshFollowup === 'function') refreshFollowup(phone, true);

    const _sel = document.getElementById('agentModeSelect');
    // 以「已经生效的 Agent」为准：下拉框里可能只是选了还没点确认，
    // 不能因为选了一下就把 AI 切过去（确认按钮才是真正的切换入口）
    const _want = (window.FOLLOWUP && FOLLOWUP.mode)
      || (_sel && _sel.value)
      || 'turing';
    const _labels = { turing: '报价前AI', followup: '跟踪反馈AI',
                      post_deal: '成交后AI', activation: '激活客户AI' };

    let _resumed = false;
    try {
      const r = await apiFetch(
        `${BASE_URL}/follower/agent_mode?phone=${encodeURIComponent(phone)}`
        + `&mode=${encodeURIComponent(_want)}`
        + `&recipient=${encodeURIComponent(RECIPIENT)}`,
        { method: 'POST' }
      );
      const j = await r.json();
      _resumed = !!(j && j.state === 'success');
    } catch (e) {
      console.warn('按选中 Agent 恢复失败，退回只恢复 ai_state:', e);
    }

    // 极端情况（例如 followup 但画像没确认）agent_mode 会拒绝 → 至少把 ai_state 打开
    let data = { state: 'success' };
    if (!_resumed) {
      const resp = await apiFetch(
        `${BASE_URL}/follower/ai_state?phone=${encodeURIComponent(phone)}`
        + `&enabled=1&recipient=${encodeURIComponent(RECIPIENT)}`,
        { method: 'POST' }
      );
      data = await resp.json();
    }

    if (data && data.state === 'success') {
      AI_SWITCH.on = true;
      renderAiSwitchBtn();
      // 本地先认定「已接入」，60 秒内优先于列表接口的旧值
      try { window.__aiOverride.set(phone, { v: 1, t: Date.now() }); } catch (e) {}
      // 同步内存里的客户对象，避免别处读到旧状态
      if (typeof customers !== 'undefined' && Array.isArray(customers)) {
        const cust = customers.find(c => c.phone_number === phone);
        if (cust) cust.ai_state = 1;
        try { if (window.__aiStateCache) window.__aiStateCache.set(phone, { v: 1, t: Date.now() }); } catch (e) {}
        // 左侧卡片上的 AI 标识一起刷新
        if (typeof renderCustomerList === 'function') renderCustomerList();
      }
      showAiSwitchToast(`⚡ 已接入，由「${_labels[_want] || _want}」接待这个客户`);
      // 计划表跟着刷新：
      //   · 切到「跟踪反馈」时后端会清旧计划并重新生成，需要多拉几次才能等到新计划
      //   · 其它 Agent 也刷新一次，保证右侧显示的是当前状态
      try {
        if (typeof _refreshPlanAfterEnable === 'function') {
          _refreshPlanAfterEnable(phone, _want === 'followup' || _want === 'activation');
        } else if (typeof loadFollowupPlan === 'function') {
          loadFollowupPlan(phone, true);
        }
      } catch (e) {}
    } else {
      alert((data && data.response) || '激活失败');
    }
  } catch (err) {
    console.error('激活 AI 失败:', err);
    alert('激活失败: ' + err.message);
  } finally {
    AI_SWITCH.loading = false;
    renderAiSwitchBtn();
  }
}

/** 轻提示（不打断操作） */
function showAiSwitchToast(text) {
  let el = document.getElementById('aiSwitchToast');
  if (!el) {
    el = document.createElement('div');
    el.id = 'aiSwitchToast';
    el.className = 'ai-switch-toast';
    document.body.appendChild(el);
  }
  el.textContent = text;
  el.classList.add('show');
  clearTimeout(el._timer);
  el._timer = setTimeout(() => el.classList.remove('show'), 2200);
}

// 绑定点击 + 启动定时轮询
document.addEventListener('DOMContentLoaded', () => {
  const btn = document.getElementById('aiSwitchBtn');
  if (btn) btn.addEventListener('click', activateAi);
  startAiStatePolling();
});
