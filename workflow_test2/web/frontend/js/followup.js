/**
 * 跟踪反馈 AI（报价后、成交前接管对话）
 *
 * 两条状态，都存在 new_client：
 *   profile_confirmed = 1  业务员在 AI 画像里点了「确认画像正确」
 *   followup_state    = 1  业务员点了「🎯 跟踪反馈AI」
 *
 * 规则：没确认画像 → 跟踪反馈按钮置灰，点不了
 * 接口：GET  /follower/followup_state?phone=
 *       POST /follower/profile_confirm?phone=&confirmed=1|0
 *       POST /follower/followup_state?phone=&enabled=1|0
 */

const FOLLOWUP = { phone: null, confirmed: 0, on: 0, mode: 'auto', loading: false };

// Phase 33：暴露到 window。
// ai-switch.js 的「恢复 AI」逻辑用 window.FOLLOWUP 判断“当前已生效的 Agent”，
// 以前该属性不存在 → 永远退回读下拉框，可能把“只选了没确认”的 Agent 直接生效。
window.FOLLOWUP = FOLLOWUP;

/** 同步左侧客户卡片上的 AI 徽标（跟踪反馈 / 售后 / 激活客户 / AI 开 / AI 停） */
function _syncCardBadge(phone, patch) {
  try {
    if (typeof customers !== 'undefined' && Array.isArray(customers)) {
      const cust = customers.find(c => c.phone_number === phone);
      if (cust && patch) Object.assign(cust, patch);
    }
    // 同步所有已缓存的分页列表；否则切换页签时先用旧缓存渲染，
    // 徽标会从「激活客户AI」退回「AI 开」（列表指纹里已加 agent_mode）。
    if (typeof globalCustomersCache === 'object' && globalCustomersCache) {
      Object.keys(globalCustomersCache).forEach(function (k) {
        const list = globalCustomersCache[k];
        if (!Array.isArray(list)) return;
        const c = list.find(function (x) { return x.phone_number === phone; });
        if (c && patch) Object.assign(c, patch);
      });
    }
    if (typeof renderCustomerList === 'function') renderCustomerList();
  } catch (e) { /* 忽略 */ }
}


function renderFollowupBtn() {
  const btn = document.getElementById('followupBtn');
  if (!btn) return;
  btn.style.display = 'none';   // 方案 A：跟踪反馈开关并入 Agent 下拉，旧按钮不再显示

  if (!FOLLOWUP.phone) {
    btn.style.display = 'none';
    return;
  }
  btn.style.display = '';

  if (FOLLOWUP.confirmed === null) {
    btn.textContent = '⏳ 读取中';
    btn.classList.remove('fu-on');
    btn.disabled = true;
    return;
  }

  const confirmed = !!FOLLOWUP.confirmed;
  const on = !!FOLLOWUP.on;

  if (!confirmed) {
    btn.textContent = '🎯 跟踪反馈AI';
    btn.classList.remove('fu-on');
    btn.disabled = true;
    btn.title = '请先在上方 AI 画像里点「确认画像正确」，再开启跟踪反馈';
    return;
  }

  btn.textContent = on ? '🎯 跟踪反馈已开' : '🎯 跟踪反馈AI';
  btn.classList.toggle('fu-on', on);
  btn.disabled = on;   // 已开启时不可重复点（要关用旁边按钮或取消确认）
  btn.title = on
    ? '跟踪反馈 AI 正在接管这个客户（Turing 已静默）'
    : '点击开启：按 AI 画像的客户类型，用对应话术心法跟进这个客户';
}

/** 选中客户时调用 */
async function refreshFollowup(phone, silent) {
  FOLLOWUP.phone = phone || null;
  if (!silent) { FOLLOWUP.confirmed = null; FOLLOWUP.on = 0; }
  renderFollowupBtn();
  if (!phone) return;

  try {
    const resp = await apiFetch(
      `${BASE_URL}/follower/followup_state?phone=${encodeURIComponent(phone)}`
      + `&recipient=${encodeURIComponent(RECIPIENT)}`);
    const data = await resp.json();
    if (FOLLOWUP.phone !== phone) return;
    if (data && data.state === 'success') {
      FOLLOWUP.confirmed = data.profile_confirmed ? 1 : 0;
      FOLLOWUP.on = data.followup_state ? 1 : 0;
      FOLLOWUP.mode = data.agent_mode || 'auto';
      renderFollowupBtn();
      renderProfileConfirmBtn();
      renderAgentModeSelect(phone, FOLLOWUP.mode);
    }
  } catch (e) {
    console.error('读取跟踪反馈状态失败:', e);
  }
}

/** 业务员在画像面板点「确认画像正确」 */
async function toggleProfileConfirmed() {
  if (!FOLLOWUP.phone) { alert('请先选择一个客户'); return; }
  const next = FOLLOWUP.confirmed ? 0 : 1;
  if (next === 0 && !confirm('取消确认会同时关闭跟踪反馈 AI，继续吗？')) return;
  try {
    const resp = await apiFetch(
      `${BASE_URL}/follower/profile_confirm?phone=${encodeURIComponent(FOLLOWUP.phone)}&confirmed=${next}`,
      { method: 'POST' });
    const data = await resp.json();
    if (data && data.state === 'success') {
      FOLLOWUP.confirmed = data.profile_confirmed ? 1 : 0;
      FOLLOWUP.on = data.followup_state ? 1 : 0;
      renderFollowupBtn();
      renderProfileConfirmBtn();
      _syncCardBadge(FOLLOWUP.phone, {
        followup_state: FOLLOWUP.on,
        agent_mode: FOLLOWUP.on ? 'followup' : 'turing',
      });
      // 取消确认后「跟踪反馈」必须立刻变灰（否则看起来还能选）
      FOLLOWUP.mode = FOLLOWUP.on ? 'followup' : 'turing';
      renderAgentModeSelect(FOLLOWUP.phone, FOLLOWUP.mode);
      showAiSwitchToast(next ? '✅ 已确认画像，可以开启跟踪反馈AI了' : '已取消确认');
    } else {
      alert((data && data.response) || '操作失败');
    }
  } catch (e) {
    alert('请求失败，请检查网络');
  }
}

/** 点击工具栏的「🎯 跟踪反馈AI」 */
async function toggleFollowup() {
  if (!FOLLOWUP.phone) return;
  if (!FOLLOWUP.confirmed) {
    alert('请先在上方 AI 画像里点「确认画像正确」');
    return;
  }
  if (FOLLOWUP.loading) return;
  FOLLOWUP.loading = true;
  try {
    const resp = await apiFetch(
      `${BASE_URL}/follower/agent_mode?phone=${encodeURIComponent(FOLLOWUP.phone)}`
      + `&mode=followup&recipient=${encodeURIComponent(RECIPIENT)}`,
      { method: 'POST' });
    const data = await resp.json();
    if (data && data.state === 'success') {
      FOLLOWUP.on = 1;
      FOLLOWUP.mode = 'followup';
      renderFollowupBtn();
      _syncCardBadge(FOLLOWUP.phone, {
        ai_state: 1, followup_state: 1, agent_mode: 'followup',
      });
      showAiSwitchToast('🎯 跟踪反馈 AI 已接管（旧计划已清除，正在生成新计划）');
      // 后端会先清空旧计划、再按最新聊天记录重新生成一套；
      // 这里刷新计划表，几秒后再拉一次，让新计划自动出现（不用手动刷新页面）
      _refreshPlanAfterEnable(FOLLOWUP.phone, true);
    } else {
      alert((data && data.response) || '开启失败');
    }
  } catch (e) {
    alert('请求失败，请检查网络');
  } finally {
    FOLLOWUP.loading = false;
  }
}

/** 画像卡片里的「确认画像正确」按钮（由 customer-detail.js 渲染画像时插入） */
function renderProfileConfirmBtn() {
  const host = document.getElementById('profileConfirmHost');
  if (!host) return;
  if (!FOLLOWUP.phone) { host.innerHTML = ''; return; }
  const on = !!FOLLOWUP.confirmed;
  host.innerHTML = on
    ? `<button class="profile-confirm-btn is-on" title="点击取消确认（会同时关闭跟踪反馈AI）">✅ 画像已确认</button>`
    : `<button class="profile-confirm-btn" title="AI 判断的客户类型正确，点这里确认">☑️ 确认画像正确</button>`;
  const btn = host.querySelector('button');
  if (btn) btn.addEventListener('click', (e) => { e.stopPropagation(); toggleProfileConfirmed(); });
}

/**
 * 开启/切到跟踪反馈后：刷新计划表，直到「新的待发送步骤」出现为止。
 *
 * 为什么不能只刷几次：后端是先清空旧计划，再在后台让 LLM 重新生成一份，
 * 快则 20 秒、慢则 1~2 分钟。固定刷 4 次很容易都赶在生成完成之前，
 * 于是面板一直只有「已发送」、没有「待发送」，看起来像没生成。
 *
 * 这里改成轮询：每 5 秒拉一次，最多 3 分钟；一旦出现待发送步骤就停。
 */
let _planPollTimer = null;

function _refreshPlanAfterEnable(phone, showGenerating) {
  if (showGenerating) {
    try { window.__planGeneratingUntil = Date.now() + 180000; } catch (e) {}
  }

  if (_planPollTimer) { clearInterval(_planPollTimer); _planPollTimer = null; }

  const startedAt = Date.now();
  const MAX_MS = 180000;      // 最多等 3 分钟
  const STEP_MS = 3000;       // 每 3 秒一次（之前 5 秒，稍微快一点）

  let _tickBusy = false;

  const tick = async function () {
    // Phase 33：隐藏页暂停 + in-flight 保护（loadFollowupPlan 可能慢于 3 秒）
    if (document.hidden) return;
    if (_tickBusy) return;
    if (typeof FOLLOWUP === 'undefined' || FOLLOWUP.phone !== phone) {   // 客户已切走 → 停
      clearInterval(_planPollTimer); _planPollTimer = null; return;
    }
    _tickBusy = true;
    let data = null;
    try {
      if (typeof loadFollowupPlan === 'function') {
        data = await loadFollowupPlan(phone, true);
      }
    } catch (e) { /* 忽略 */ } finally {
      _tickBusy = false;
    }

    const plan = (data && data.plan) || [];
    // 注意：旧计划会被「暂停」而继续显示（status=paused），
    // 只有出现真正待发送（pending）的步骤，才说明新计划已经写好。
    const hasActive = plan.some(function (p) {
      return (p.status || 'pending') === 'pending';
    });
    if (hasActive || Date.now() - startedAt > MAX_MS) {
      clearInterval(_planPollTimer); _planPollTimer = null;
      try { window.__planGeneratingUntil = 0; } catch (e) {}
      if (!hasActive) {
        if (typeof showAiSwitchToast === 'function') {
          showAiSwitchToast('⚠️ 新计划生成超时，旧计划已恢复，可稍后再试');
        }
      }
    }
  };

  // 立刻跑一次，之后每 3 秒
  tick();
  _planPollTimer = setInterval(tick, STEP_MS);
}

// 关闭跟踪反馈（切回自动模式）
async function disableFollowup() {
  if (!FOLLOWUP.phone) return;
  try {
    const resp = await apiFetch(
      `${BASE_URL}/follower/agent_mode?phone=${encodeURIComponent(FOLLOWUP.phone)}`
      + `&mode=turing&recipient=${encodeURIComponent(RECIPIENT)}`,
      { method: 'POST' });
    const data = await resp.json();
    if (data && data.state === 'success') {
      FOLLOWUP.on = 0;
      FOLLOWUP.mode = 'auto';
      renderFollowupBtn();
      showAiSwitchToast('已关闭跟踪反馈（回到自动选择）');
    }
  } catch (e) { /* 静默 */ }
}

// 工具栏按钮绑定
document.addEventListener('DOMContentLoaded', () => {
  const btn = document.getElementById('followupBtn');
  if (btn) btn.addEventListener('click', toggleFollowup);
});

// 选中客户时同步状态（挂在主流程后面，失败不影响）
window.refreshFollowup = refreshFollowup;
window.renderProfileConfirmBtn = renderProfileConfirmBtn;


// ==================== Agent 选择器（方案 A）====================
// 「AI 开没开」由 🤝/🤝🤝 控制；「谁来接待」由这个下拉控制，两个维度分开。
//   turing     → 报价前AI
//   followup   → 跟踪反馈（需先确认画像；已成交客户不可选）
//   post_deal  → 售后（只有成交客户可选）

const AGENT_LABELS = {
  turing: '🅣 报价前AI',
  followup: '🎯 跟踪反馈AI',
  post_deal: '🛎 成交后AI',
  activation: '⚡ 激活客户AI',
};

function _customerStateFollow(phone) {
  try {
    const c = (typeof customers !== 'undefined' && customers)
      ? customers.find(x => x.phone_number === phone) : null;
    return c ? Number(c.state_follow || 0) : 0;
  } catch (e) { return 0; }
}

/** 画下拉：根据画像确认状态、是否成交，决定哪些选项可点 */
function renderAgentModeSelect(phone, mode) {
  const sel = document.getElementById('agentModeSelect');
  if (!sel) return;

  if (!phone) { sel.style.display = 'none'; return; }
  sel.style.display = '';

  const isDeal = _customerStateFollow(phone) === 3;
  const isActivation = _customerStateFollow(phone) === 1;
  const confirmed = !!FOLLOWUP.confirmed;   // 未确认画像 → 跟踪反馈不可选

  // 已成交 → 只能选售后；未成交 → 不能选售后；激活客户AI 只在激活客户可选
  const followupDisabled = isDeal || !confirmed;
  const postDealDisabled = !isDeal;
  const activationDisabled = !isActivation;

  sel.innerHTML = '';
  [['turing', false], ['followup', followupDisabled],
   ['activation', activationDisabled], ['post_deal', postDealDisabled]]
    .forEach(([key, disabled]) => {
      const o = document.createElement('option');
      o.value = key;
      o.textContent = AGENT_LABELS[key] + (disabled ? '（不可选）' : '');
      o.disabled = disabled;
      sel.appendChild(o);
    });

  // agent_mode 就是答案，不再推断
  sel.value = mode || 'turing';

  // 待确认的选择作废（换客户/刷新时不该保留旧选择）
  _pendingAgentMode = null;
  _updateAgentConfirmUI();

  // 提示为什么不能选
  const tips = [];
  if (!confirmed) tips.push('跟踪反馈需先确认画像');
  if (isDeal) tips.push('已成交客户走售后');
  else tips.push('成交后可选售后');
  tips.push('激活客户AI 仅激活客户可选');
  sel.title = `选择由哪个 AI 接待这个客户（${tips.join('；')}）`;
}

/** 还没点确认的待切换 Agent */
let _pendingAgentMode = null;

/** 根据「选中的 Agent 是否等于当前生效的 Agent」来显示/隐藏确认按钮 */
function _updateAgentConfirmUI() {
  const btn = document.getElementById('agentModeConfirmBtn');
  if (!btn) return;
  const changed = _pendingAgentMode && _pendingAgentMode !== FOLLOWUP.mode;
  if (changed) {
    btn.style.display = '';
    btn.textContent = '✅ 确认切换为' + (AGENT_LABELS[_pendingAgentMode] || _pendingAgentMode);
    btn.classList.add('is-pending');
  } else {
    btn.style.display = 'none';
    btn.classList.remove('is-pending');
  }
}

/** 下拉框只是「选」，不动 AI —— 必须再点确认按钮 */
function _onAgentModeChange(e) {
  const sel = e.target;
  const phone = FOLLOWUP.phone;
  const mode = sel.value;
  if (!phone) return;

  if (mode === FOLLOWUP.mode) {
    _pendingAgentMode = null;
    _updateAgentConfirmUI();
    return;
  }
  // 提前拦掉明显不合法的选择，避免点了确认才报错
  if (mode === 'followup' && !FOLLOWUP.confirmed) {
    alert('请先在上方 AI 画像里点「确认画像正确」');
    sel.value = FOLLOWUP.mode;
    _pendingAgentMode = null;
    _updateAgentConfirmUI();
    return;
  }
  if (mode === 'post_deal' && _customerStateFollow(phone) !== 3) {
    alert('只有「成交客户」才能使用售后 AI，请先点「转为成交客户」');
    sel.value = FOLLOWUP.mode;
    _pendingAgentMode = null;
    _updateAgentConfirmUI();
    return;
  }
  if (mode === 'activation' && _customerStateFollow(phone) !== 1) {
    alert('只有「激活客户」才能使用激活客户AI，请先把客户转为激活客户');
    sel.value = FOLLOWUP.mode;
    _pendingAgentMode = null;
    _updateAgentConfirmUI();
    return;
  }

  // 只记下选择，等确认按钮
  _pendingAgentMode = mode;
  _updateAgentConfirmUI();
}

/** 点了「确认切换」才真正提交给后端 */
async function _onAgentConfirmClick() {
  const sel = document.getElementById('agentModeSelect');
  const mode = _pendingAgentMode || (sel ? sel.value : '');
  const phone = FOLLOWUP.phone;
  if (!phone || !mode) return;
  const btn = document.getElementById('agentModeConfirmBtn');
  if (btn) { btn.disabled = true; btn.textContent = '⏳ 切换中...'; }
  const ok = await _applyAgentMode(phone, mode);
  if (btn) btn.disabled = false;
  if (ok) {
    _pendingAgentMode = null;
    _updateAgentConfirmUI();
  } else {
    _updateAgentConfirmUI();   // 失败保留按钮，让用户可以重试
  }
}

/** 真正切换 Agent（原来 change 里的逻辑搬到这里） */
async function _applyAgentMode(phone, mode) {
  const sel = document.getElementById('agentModeSelect');
  if (sel) sel.disabled = true;
  try {
    const resp = await apiFetch(
      `${BASE_URL}/follower/agent_mode?phone=${encodeURIComponent(phone)}`
      + `&mode=${encodeURIComponent(mode)}&recipient=${encodeURIComponent(RECIPIENT)}`,
      { method: 'POST' });
    const data = await resp.json();
    if (data && data.state === 'success') {
      FOLLOWUP.mode = mode;
      FOLLOWUP.on = (mode === 'followup' || mode === 'activation') ? 1 : 0;
      _syncCardBadge(phone, {
        ai_state: 1,
        followup_state: FOLLOWUP.on,
        agent_mode: mode,
      });

      // 切换 Agent = 业务员明确要 AI 接手 → 按钮立刻显示「已接入」，
      // 不要等轮询（以前会出现「切换成功但界面还是暂停 AI，得再点一次」）
      try {
        if (window.AI_SWITCH) { window.AI_SWITCH.on = true; }
        if (typeof renderAiSwitchBtn === 'function') renderAiSwitchBtn();
        if (window.__aiOverride) window.__aiOverride.set(phone, { v: 1, t: Date.now() });
        if (window.__aiStateCache) window.__aiStateCache.set(phone, { v: 1, t: Date.now() });
        if (typeof customers !== 'undefined' && Array.isArray(customers)) {
          const _c = customers.find(x => x.phone_number === phone);
          if (_c) { _c.ai_state = 1; _c.agent_mode = mode; }
          if (typeof renderCustomerList === 'function') renderCustomerList();
        }
      } catch (e) { /* 忽略 */ }
      if (typeof showAiSwitchToast === 'function') {
        const _thanksSent = !!(data && data.thanks && data.thanks.sent);
        const _thanks = (data && data.thanks) || null;
        if (mode === 'post_deal' && _thanksSent) {
          showAiSwitchToast('💌 已切到成交后售后 AI，感谢信已发给客户');
        } else if (mode === 'post_deal' && _thanks && _thanks.reason === 'already_sent') {
          showAiSwitchToast('已切到成交后售后 AI（这个客户的感谢信之前已发过）');
        } else if (mode === 'post_deal' && _thanks && !_thanks.sent) {
          // 发送失败必须让业务员看见原因（以前完全静默，最难查）
          const _why = _thanks.reason === 'not_deal'
            ? '客户不是成交状态'
            : _thanks.reason === 'no_account'
              ? '当前业务账号没有绑定 WhatsApp'
              : (_thanks.detail || _thanks.reason || '未知原因');
          showAiSwitchToast('⚠️ 已切到售后 AI，但感谢信没发出去：' + _why);
          if (_thanks.letter) {
            try {
              navigator.clipboard.writeText(_thanks.letter);
              showAiSwitchToast('⚠️ 感谢信未发出（' + _why + '），全文已复制，可手动粘贴发送');
            } catch (e) { /* 剪贴板不可用就只提示 */ }
          }
        } else {
          showAiSwitchToast(
            mode === 'followup'
              ? '🎯 已切到跟踪反馈（旧计划已清除，正在生成新计划）'
              : `已切换到${AGENT_LABELS[mode]}`);
        }
      }
      if (mode === 'followup' || mode === 'activation') _refreshPlanAfterEnable(phone, true);
      return true;
    }
    alert((data && data.response) || '切换失败');
    renderAgentModeSelect(phone, FOLLOWUP.mode);
    return false;
  } catch (err) {
    alert('切换失败: ' + err.message);
    renderAgentModeSelect(phone, FOLLOWUP.mode);
    return false;
  } finally {
    if (sel) sel.disabled = false;
  }
}

document.addEventListener('DOMContentLoaded', () => {
  const sel = document.getElementById('agentModeSelect');
  if (sel) sel.addEventListener('change', _onAgentModeChange);
  const btn = document.getElementById('agentModeConfirmBtn');
  if (btn) btn.addEventListener('click', _onAgentConfirmClick);
});

window.renderAgentModeSelect = renderAgentModeSelect;
