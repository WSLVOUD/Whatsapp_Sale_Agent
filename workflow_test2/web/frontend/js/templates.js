
// 版本标记：浏览器控制台里能看到这句，说明加载的是新脚本（没被缓存）
console.info('[AI话术] 版本 20261105-2 已加载：话术框显示 AI 最原始输出（分析+话术）');

/**
 * 生成AI话术（内部实现）
 */
async function doGenerateAiScript(generatedText = null, advice = null, customerType = null, saleName = null) {
  if (!selectedCustomer) {
    alert('请先选择一个客户');
    return;
  }

  const phone = selectedCustomer.phone_number;
  const state = currentState;
  // 本次请求的唯一序号 + 发起时的客户号码
  const phoneAtStart = phone;
  const mySeq = (typeof _aiScriptReqSeq === 'number' ? ++_aiScriptReqSeq : -1);

  try {
    aiChatBox.innerText = '⏳ 本小姐正在思考中...别催了，不要乱点其他标签打乱我思路💢';

    // 优先检查手动导入的聊天内容（老客户无系统聊天记录时使用）
    const manualStore = document.getElementById('manualChatContent');
    const manualContent = manualStore ? manualStore.value.trim() : '';
    let chatContent;

    if (manualContent) {
      // 使用手动粘贴的聊天记录
      chatContent = manualContent;
    } else {
      // 从 IndexedDB 获取聊天内容作为 input
      const conversationId = phone + '+' + RECIPIENT;
      const messages = await ChatDB.getMessages(conversationId, 150);
      chatContent = messages.map(msg => {
        const time = new Date(msg.time).toLocaleString('zh-CN');
        const role = msg.role === 'user' ? '客户' : '业务员';
        return `[${time}] ${role}: ${msg.chat}`;
      }).join('\n');
    }

    // 调用API
    const data = await generateAiScript(phone, state, chatContent, generatedText, advice, customerType, saleName);

    // ⛔ 回来时如果已经切了客户 / 又发起新请求 → 直接丢弃，绝不写到当前框里
    if (mySeq !== _aiScriptReqSeq) {
      console.warn('[AI话术] 丢弃过期结果（期间切换了客户或重新生成）', phoneAtStart);
      return;
    }
    if (!selectedCustomer || selectedCustomer.phone_number !== phoneAtStart) {
      console.warn('[AI话术] 丢弃过期结果（当前客户已变）', phoneAtStart);
      return;
    }

    if (data.state === 'sucess' || data.message) {
      const rawMessage = data.message || '';

      // 把「客户分析」部分单独缓存下来：话术框只显示【待发送】的 STEP，
      // 分析部分保留在最上面（它不是某一步的话，不参与对齐）
      try {
        _cacheAnalysisFor(phoneAtStart, rawMessage);
      } catch (e) { /* 忽略 */ }

      aiGeneratedText = rawMessage;
      aiChatBox.innerText = aiGeneratedText;

      // 计划表：这里是「到点真正会发出去的原话」，和左边 ⏰ 下次跟进同一个来源
      renderFollowupPlan(data.plan, data.next_followup_at, undefined,
                         data.quota_left, data.quota_max);

      // 上面这次渲染只带「本次新生成的步骤」，已发送的历史不在这个返回里。
      // 再拉一次完整计划（已发送 + 待发送），让「已发送 N 条」立刻出现，
      // 不用等刷新页面。
      try {
        if (typeof loadFollowupPlan === 'function') {
          loadFollowupPlan(phoneAtStart, true).catch(function () {});
        }
      } catch (e) { /* 拉取失败不影响话术显示 */ }

      // 持久化到 IndexedDB，刷新后仍可恢复
      saveCurrentScriptState();

      updateFeedbackButtonState();

      if (advice) {
        feedbackContainer.style.display = 'none';
        feedbackTextarea.value = '';
      }
    } else {
      aiChatBox.innerText = '生成失败: ' + JSON.stringify(data);
    }
  } catch (err) {
    if (mySeq === _aiScriptReqSeq && selectedCustomer && selectedCustomer.phone_number === phoneAtStart) {
      aiChatBox.innerText = '❌ 请求AI接口失败：' + (err && err.message ? err.message : err);
    }
    console.error(err);
  }
}

/**
 * 切换反馈建议输入框
 */
function toggleFeedback() {
  if (!selectedCustomer) {
    alert('请先选择客户');
    return;
  }
  if (!aiGeneratedText || !aiGeneratedText.trim()) {
    alert('请先生成AI话术');
    return;
  }
  if (feedbackContainer.style.display === 'none' || !feedbackContainer.style.display) {
    feedbackContainer.style.display = 'block';
    feedbackTextarea.focus();
  } else {
    feedbackContainer.style.display = 'none';
  }
}

/**
 * 提交反馈建议生成新话术
 */
async function submitFeedback() {
  const advice = feedbackTextarea.value.trim();
  if (!advice) {
    alert('请输入改进建议');
    feedbackTextarea.focus();
    return;
  }
  if (!aiGeneratedText || !aiGeneratedText.trim()) {
    alert('缺少原始话术内容');
    return;
  }
  await doGenerateAiScript(aiGeneratedText, advice, null, RECIPIENT);
}


/**
 * 渲染「到点会自动发送的计划」表
 * 内容来自后端 followup_plan_steps（到点原样发送），不是模型现场发挥
 *
 * 布局（A+D 结合）：
 *   · 待发送：始终展开，每条只占一行（时间 + 一行预览），点开看全文
 *   · 已发送：整段折叠成一行标题，点开才展开
 *   · 中文对照放在展开后的详情里，默认不占高度
 */
const _PLAN_STATUS_LABEL = {
  pending: '待发送',
  paused: '已暂停',
  sending: '发送中',
  failed: '发送失败',
  sent: '已发送',
  cancelled: '已取消',
};
const _PLAN_PENDING_STATUS = ['pending', 'paused', 'sending', 'failed'];

function _planStatusClass(status) {
  return {
    pending: 'is-wait',
    paused: 'is-paused',
    sending: 'is-sending',
    failed: 'is-fail',
    sent: 'is-sent',
    cancelled: 'is-cancel',
  }[status] || 'is-wait';
}

/**
 * 让中文翻译和英文保持同样的分段节奏。
 *
 * 英文分了几段（不管是 ||| 断点还是空行），中文也在对应位置空一行。
 * 中文本身没有标记时，就按句号大致均分到 N 段——只影响显示，不改内容。
 */
function _zhMatchParagraphs(enText, zhText) {
  const zh = String(zhText || '').trim();
  if (!zh) return '';
  if (zh.indexOf('|||') >= 0) {
    return zh.split('|||').map(function (s) { return s.trim(); })
      .filter(Boolean).join('\n\n');
  }
  // 中文已经有空行了 → 原样保留
  if (/\n\s*\n/.test(zh)) return zh;

  const en = String(enText || '');
  const enParagraphs = en.split('|||').map(function (s) { return s.trim(); })
    .filter(Boolean).length > 1
    ? en.split('|||').map(function (s) { return s.trim(); }).filter(Boolean).length
    : en.split(/\n\s*\n/).filter(function (s) { return s.trim(); }).length;

  if (enParagraphs <= 1) return zh;

  // 按中文句末标点切句，再按段数均分
  const sentences = zh.match(/[^。！？!?]+[。！？!?]?/g) || [zh];
  const cleaned = sentences.map(function (s) { return s.trim(); }).filter(Boolean);
  if (cleaned.length < enParagraphs) return zh;

  const per = Math.ceil(cleaned.length / enParagraphs);
  const groups = [];
  for (let i = 0; i < cleaned.length; i += per) {
    groups.push(cleaned.slice(i, i + per).join(''));
  }
  return groups.join('\n\n');
}

function _planItemHtml(p, idx, openByDefault, planKey, showWhen) {
  const esc = _planEsc;
  const status = p.status || 'pending';
  const cls = _planStatusClass(status);
  const raw = String(p.text || '');
  const zhRaw = String(p.text_zh || '');
  // ||| = AI 标好的「分条发送」断点，显示成分隔线（实际发送时按它拆成多条）
  const SPLIT = '|||';
  const rawShow = raw.split(SPLIT).map(function (seg, i, arr) {
    return esc(seg.trim()) + (i < arr.length - 1 ? '\n──── 分条发送 ────\n' : '');
  }).join('');
  const zhShow = zhRaw ? esc('') + _zhMatchParagraphs(raw, zhRaw)
    .split('\n\n').map(function (s) { return esc(s.trim()); }).join('\n\n') : '';
  const segCount = raw.split(SPLIT).filter(function (x) { return x.trim(); }).length;

  const oneLine = raw.replace(/\|\|\|/g, ' ⸻ ').replace(/\s+/g, ' ').trim();
  const preview = oneLine.slice(0, 52);
  const more = oneLine.length > 52 ? '…' : '';

  return '<div class="ai-plan-item ' + cls + (openByDefault ? ' is-open' : '') + '"'
    + ' data-plan-key="' + esc(planKey || '') + '">'
    + '<button type="button" class="ai-plan-head" aria-expanded="' + (openByDefault ? 'true' : 'false') + '">'
    + '<span class="ai-plan-dot ' + cls + '"></span>'
    + '<span class="ai-plan-when">'
    + (showWhen === false ? '' : esc(String(p.at || '').slice(0, 16)))
    + '</span>'
    + '<span class="ai-plan-badge ' + cls + '">' + esc(_PLAN_STATUS_LABEL[status] || status) + '</span>'
    + (segCount > 1 ? '<span class="ai-plan-badge is-split">分 ' + segCount + ' 条</span>' : '')
    + '<span class="ai-plan-preview">' + esc(preview) + more + '</span>'
    + '<span class="ai-plan-caret">▾</span>'
    + '</button>'
    + '<div class="ai-plan-detail"' + (openByDefault ? '' : ' hidden') + '>'
    + '<div class="ai-plan-en">' + rawShow + '</div>'
    + (zhShow ? '<div class="ai-plan-cn">' + zhShow + '</div>' : '')
    + '</div>'
    + '</div>';
}

function _bindFollowupPlanEvents(host) {
  if (!host || host.dataset.planBound === '1') return;
  host.dataset.planBound = '1';

  host.addEventListener('click', function (e) {
    const phone = (typeof selectedCustomer !== 'undefined' && selectedCustomer)
      ? selectedCustomer.phone_number : '';
    const ui = _planUiGet(phone);

    // ① 折叠组（已发送 / 已取消）标题
    const groupHead = e.target.closest('.ai-plan-group-head');
    if (groupHead) {
      const group = groupHead.closest('.ai-plan-group');
      if (group) {
        const collapsed = group.classList.toggle('is-collapsed');
        const caret = groupHead.querySelector('.ai-plan-caret');
        if (caret) caret.textContent = collapsed ? '▸' : '▾';
        if (groupHead.dataset.group === 'dropped') {
          ui.droppedOpen = !collapsed;      // 已取消那组单独记
        } else {
          ui.historyOpen = !collapsed;      // 记住展开状态，刷新后不回弹
        }
        _planUiSave(phone, ui);
      }
      return;
    }
    // ② 单条计划：展开/收起全文
    const head = e.target.closest('.ai-plan-head');
    if (head) {
      const item = head.closest('.ai-plan-item');
      if (!item) return;
      const opened = item.classList.toggle('is-open');
      const detail = item.querySelector('.ai-plan-detail');
      if (detail) detail.hidden = !opened;
      head.setAttribute('aria-expanded', opened ? 'true' : 'false');
      const key = item.dataset.planKey || '';
      if (key) {
        if (opened) ui.open[key] = 1; else delete ui.open[key];
        _planUiSave(phone, ui);           // 记住这一步的展开状态
      }
    }
  });
}

/* ==================== 计划面板的展开状态（防止刷新回弹） ==================== */

function _planKey(p) {
  return String(p && p.at || '') + '|' + String(p && (p.text || '')).slice(0, 24);
}

function _planUiGet(phone) {
  if (!window.__planUi) window.__planUi = {};
  const key = phone || '';
  if (!window.__planUi[key]) window.__planUi[key] = { open: {}, historyOpen: false };
  return window.__planUi[key];
}

function _planUiSave(phone, ui) {
  try {
    if (!window.__planUi) window.__planUi = {};
    window.__planUi[phone || ''] = ui;
  } catch (e) { /* 忽略 */ }
}

function renderFollowupPlan(plan, nextAt, aiOn, quotaLeft, quotaMax) {
  const host = document.getElementById('aiPlanHost');
  if (!host) return;

  const _paused = aiOn === false;

  if (!plan || !plan.length) {
    // 刚切到跟踪反馈、后端还在后台生成新计划 → 显示「正在生成」占位，
    // 不要空着（否则用户以为计划丢了）
    if (window.__planGeneratingUntil && Date.now() < window.__planGeneratingUntil) {
      host.innerHTML = '<div class="ai-plan-title">📋 自动跟进计划</div>'
        + '<div class="ai-plan-tip">⏳ 旧计划已清除，正在按最新聊天记录生成新计划…（约 30 秒）</div>';
      return;
    }
    host.innerHTML = nextAt
      ? '<div class="ai-plan-empty">⏰ 下次跟进：' + _planEsc(String(nextAt).slice(0, 16)) + '（暂无分步计划）</div>'
      : '';
    return;
  }

  // 新计划已经拿到 → 取消「正在生成」状态
  try { window.__planGeneratingUntil = 0; } catch (e) {}

  const _curPhone = (typeof selectedCustomer !== 'undefined' && selectedCustomer)
    ? selectedCustomer.phone_number : '';
  const _ui = _planUiGet(_curPhone);

  // 内容没变（只是定时刷新）→ 不重绘，避免展开状态被重置
  const _sig = (_curPhone || '') + '#' + plan.map(function (p) {
    return [p.at, p.status, String(p.text || '').length, String(p.no || '')].join('~');
  }).join('|') + '#' + String(nextAt || '') + '#' + String(aiOn)
    + '#' + String(quotaLeft === undefined || quotaLeft === null ? '' : quotaLeft);
  if (window.__planSig === _sig && host.innerHTML) {
    return;
  }
  window.__planSig = _sig;

  const pending = plan.filter(function (p) {
    return _PLAN_PENDING_STATUS.indexOf(p.status || 'pending') >= 0;
  });
  // 只把「真的发出去」的算已发送。
  // 被额度拦下 / 人工接管 / 成交 / 计划被新计划取代的步骤都不能算已发送，
  // 否则面板会把它们计入「已发送 N 条」，看起来像发过了。
  const history = plan.filter(function (p) {
    return (p.status || 'pending') === 'sent';
  });
  const dropped = plan.filter(function (p) {
    const st = p.status || 'pending';
    return _PLAN_PENDING_STATUS.indexOf(st) < 0 && st !== 'sent';
  });

  let html = '<div class="ai-plan-title">📋 自动跟进计划'
    + '<span class="ai-plan-count">共 ' + plan.length + ' 步</span>'
    + (nextAt
        ? '<span class="ai-plan-next">下一步 ' + _planEsc(String(nextAt).slice(0, 16)) + '</span>'
        : '')
    + '</div>';

  // ===== 待发送：始终展开，每条一行；展开状态按用户操作记忆 =====
  // 待发送只展示「第一条」的时间（= 下一步发送时间）；其余步骤时间是系统排期，
  // 不逐条展示，避免客户/业务员按旧时间理解。
  if (pending.length) {
    const pendingSorted = pending.slice().sort(function (a, b) {
      const x = String(a.at || '');
      const y = String(b.at || '');
      if (!x) return 1;
      if (!y) return -1;
      return x < y ? -1 : (x > y ? 1 : 0);
    });
    const _quotaTip = (quotaLeft === undefined || quotaLeft === null)
      ? ''
      : '<span class="ai-plan-quota' + (Number(quotaLeft) <= 0 ? ' is-zero' : '') + '"'
        + (quotaMax ? ' title="48 小时内最多 ' + quotaMax + ' 条"' : '') + '>'
        + '剩余额度 ' + Number(quotaLeft) + ' 条</span>';
    html += '<div class="ai-plan-group">'
      + '<div class="ai-plan-group-title">待发送 ' + pendingSorted.length + ' 条'
      + _quotaTip + '</div>'
      + pendingSorted.map(function (p, i) {
          const k = _planKey(p);
          const open = (k in _ui.open) ? true : (i === 0 && !Object.keys(_ui.open).length);
          return _planItemHtml(p, i, open, k, i === 0);
        }).join('')
      + '</div>';
  }

  // ===== 已发送：默认折叠，展开过就记住 =====
  if (history.length) {
    const _histOpen = !!_ui.historyOpen;
    html += '<div class="ai-plan-group' + (_histOpen ? '' : ' is-collapsed') + '">'
      + '<button type="button" class="ai-plan-group-head" data-group="sent">'
      + '<span class="ai-plan-caret">' + (_histOpen ? '▾' : '▸') + '</span>'
      + '<span class="ai-plan-group-label">已发送 ' + history.length + ' 条</span>'
      + '<span class="ai-plan-group-hint">点击查看</span>'
      + '</button>'
      + '<div class="ai-plan-group-body">'
      + history.map(function (p, i) {
          const k = _planKey(p);
          return _planItemHtml(p, i, (_ui.open[k] === 1), k);
        }).join('')
      + '</div>'
      + '</div>';
  }

  // ===== 已取消 / 已作废：单独一组，不混进「已发送」 =====
  if (dropped.length) {
    const _dropOpen = !!_ui.droppedOpen;
    html += '<div class="ai-plan-group' + (_dropOpen ? '' : ' is-collapsed') + '">'
      + '<button type="button" class="ai-plan-group-head" data-group="dropped">'
      + '<span class="ai-plan-caret">' + (_dropOpen ? '▾' : '▸') + '</span>'
      + '<span class="ai-plan-group-label">已取消 ' + dropped.length + ' 条</span>'
      + '<span class="ai-plan-group-hint">点击查看</span>'
      + '</button>'
      + '<div class="ai-plan-group-body">'
      + dropped.map(function (p, i) {
          const k = _planKey(p);
          return _planItemHtml(p, i, (_ui.open[k] === 1), k);
        }).join('')
      + '</div>'
      + '</div>';
  }

  html += _paused
    ? '<div class="ai-plan-tip ai-plan-tip-paused">⏸ AI 已暂停，计划已冻结：这些步骤暂时不会发送，点「接入AI」后按原时间继续。</div>'
    : '<div class="ai-plan-tip">待发送步骤会按计划时间原样发送；已发送步骤会保留，直到 AI 重新分析并生成新计划。</div>';

  host.innerHTML = html;
  _bindFollowupPlanEvents(host);

  // 老缓存清理：把以前版本追加进框里的「计划步骤」和旧占位句去掉，
  // 框里只保留 AI 生成的最原始话术（新生成时后端直接返回完整原文）。
  try { stripLegacyPlanDetailFromAiBox(); } catch (e) { console.warn('[计划] 清理话术框失败', e); }

  // 话术框按「待发送步骤」重绘：已发送的不再出现在框里，
  // 计划刷新（发完一条 / 重新生成）时这里会跟着变。
  try { renderScriptFromPlan(plan); } catch (e) { console.warn('[计划] 重绘话术框失败', e); }
}

// ===== 清理老缓存里被追加/截断过的内容 =====
const PLAN_DETAIL_MARK = '【每一步发什么、什么时候发】';
const PLAN_DETAIL_OLD_TIP = '（具体每一步的时间与要发的话，见下方计划表）';

function stripLegacyPlanDetailFromAiBox() {
  const box = document.getElementById('aiChatBox');
  if (!box) return;
  const raw = (typeof aiGeneratedText === 'string' && aiGeneratedText.trim())
    ? aiGeneratedText
    : (box.innerText || '');
  const text = String(raw);
  if (!text.trim()) return;

  // 旧版本把计划表内容追加在分析后面 → 从标题开始整段截掉
  const idx = text.indexOf(PLAN_DETAIL_MARK);
  let cleaned = idx >= 0 ? text.slice(0, idx) : text;
  // 旧版本还会留一句"见下方计划表"的占位句 → 去掉
  cleaned = cleaned.split(PLAN_DETAIL_OLD_TIP).join('').replace(/\s+$/, '');
  if (cleaned.trim() === text.trim()) return;

  box.innerText = cleaned;
  aiGeneratedText = cleaned;
  try { box.dispatchEvent(new Event('input', { bubbles: true })); } catch (_) {}
  try { saveCurrentScriptState(); } catch (_) {}
}

function _planEsc(v) {
  return String(v == null ? '' : v)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;')
    .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}


/* ==================== 话术框只显示「待发送」步骤 ====================
 * 业务员的诉求：
 *   · 左边话术框里的 STEP，必须和右边「待发送」的计划一条一条对得上
 *   · 已经发出去的步骤，不要再留在框里
 *   · 发完一条，框里要实时少一条
 *
 * 做法：话术框不再直接显示模型原文（原文里 STEP 数量固定、和计划会对不上），
 *      改成用「当前待发送步骤」重新拼：
 *          客户分析（缓存）
 *          ### STEP 1 — 计划时间
 *          英文原话
 *          中文：翻译
 *      计划表每次刷新都会调用这里，所以发完一条自动就少一条。
 */

const _PLAN_PENDING_SET = ['pending', 'paused', 'sending', 'failed'];

function _analysisStore() {
  if (!window.__aiAnalysisCache) {
    let saved = {};
    try {
      saved = JSON.parse(localStorage.getItem('aiAnalysisCache') || '{}') || {};
    } catch (e) { saved = {}; }
    window.__aiAnalysisCache = saved;
  }
  return window.__aiAnalysisCache;
}

function _analysisSave() {
  try {
    localStorage.setItem('aiAnalysisCache', JSON.stringify(window.__aiAnalysisCache || {}));
  } catch (e) { /* 忽略 */ }
}

function _cacheAnalysisFor(phone, rawMessage) {
  if (!phone || !rawMessage) return;
  // 原始全文单独留一份，方便随时恢复「客户分析」（不随话术框重绘而丢失）
  try { localStorage.setItem('aiRaw_' + phone, String(rawMessage)); } catch (e) {}
  // 第一个 ### STEP 之前的内容 = 客户分析
  const m = String(rawMessage).split(/^\s*#{0,4}\s*STEP\s*1\b/im);
  let head = (m.length > 1 ? m[0] : '').trim();
  // 去掉末尾遗留的小标题，避免框里只剩一个空标题
  head = head.replace(/\s*===?\s*总体话术内容\s*===?\s*$/m, '').trim();
  if (head) {
    _analysisStore()[phone] = head;
    _analysisSave();
  }
}

/** 客户分析兜底恢复：缓存 → 原始生成全文 → 当前框里 STEP 之前的内容 */
function _recoverAnalysisFor(phone) {
  if (!phone) return '';
  const cached = (_analysisStore()[phone] || '').trim();
  if (cached) return cached;

  let raw = '';
  try { raw = localStorage.getItem('aiRaw_' + phone) || ''; } catch (e) { raw = ''; }
  if (!raw) {
    try {
      const box = document.getElementById('aiChatBox');
      raw = (box && box.innerText) || '';
    } catch (e) { raw = ''; }
  }
  if (!raw) return '';

  const m = String(raw).split(/^\s*#{0,4}\s*STEP\s*1\b/im);
  if (m.length <= 1) return '';
  let head = m[0].trim().replace(/\s*===?\s*总体话术内容\s*===?\s*$/m, '').trim();
  if (head) {
    _analysisStore()[phone] = head;
    _analysisSave();
  }
  return head;
}

function _buildScriptFromPlan(plan, phone) {
  // 分析部分：缓存丢了就从原始全文/当前框里恢复，绝不让它消失
  const analysis = _recoverAnalysisFor(phone);
  const pending = (plan || []).filter(function (p) {
    return _PLAN_PENDING_SET.indexOf(p.status || 'pending') >= 0;
  });

  if (!pending.length) {
    return (analysis ? analysis + '\n\n' : '')
      + '（暂无待发送步骤：已发送的不会显示在这里，点「生成AI话术」可重新排）';
  }

  const blocks = pending.map(function (p, i) {
    const at = String(p.at || '').slice(0, 16);
    const rawEn = String(p.text || '').trim();
    // ||| → 显示成分条说明（实际发送时按它拆成多条，中间停 5 秒）
    const en = rawEn.split('|||')
      .map(function (x) { return x.trim(); }).filter(Boolean)
      .join('\n──── 分条发送（间隔 5 秒）────\n');
    // 中文跟随英文的分段节奏空行
    const zh = _zhMatchParagraphs(rawEn, p.text_zh);
    return '### STEP ' + (i + 1) + (at ? ' — ' + at : '') + '\n'
      + en
      + (zh ? '\n中文：' + zh : '');
  }).join('\n\n');

  return (analysis ? analysis + '\n\n' : '') + blocks;
}

function renderScriptFromPlan(plan, phone) {
  try {
    const box = document.getElementById('aiChatBox');
    if (!box) return;
    const ph = phone
      || (typeof selectedCustomer !== 'undefined' && selectedCustomer
          ? selectedCustomer.phone_number : '');
    const text = _buildScriptFromPlan(plan, ph);
    // 内容没变就不动，避免打断正在编辑的光标
    if ((box.innerText || '').trim() === text.trim()) return;
    box.innerText = text;
    aiGeneratedText = text;
    try { if (typeof saveCurrentScriptState === 'function') saveCurrentScriptState(); } catch (e) {}
    try { if (typeof updateFeedbackButtonState === 'function') updateFeedbackButtonState(); } catch (e) {}
  } catch (e) {
    console.warn('[话术框] 按计划重绘失败', e);
  }
}


/* ==================== 计划 + 话术框 自动刷新 ====================
 * 定时器每 25 秒静默拉一次当前客户的计划：
 *   · 某一步到点发出去 → 它从「待发送」变「已发送」→ 话术框自动少一条
 *   · 新排期/暂停恢复 → 框和右侧卡片同步变化
 * 页面在后台时不跑，避免无谓请求。
 */
let _planAutoTimer = null;

function _planAutoRun() {
  try {
    if (typeof selectedCustomer === 'undefined' || !selectedCustomer) return;
    if (typeof loadFollowupPlan !== 'function') return;
    return loadFollowupPlan(selectedCustomer.phone_number, true);
  } catch (e) { /* 静默 */ }
}

function startPlanAutoRefresh() {
  // Phase 33：登记到 AppTasks（隐藏页暂停、恢复补跑、防并发重入）。
  if (window.AppTasks) {
    AppTasks.register('followup-plan-poll', {
      intervalMs: 8000,
      pauseWhenHidden: true,
      catchUpOnVisible: true,
      run: _planAutoRun
    });
    if (AppTasks.started) AppTasks.start('followup-plan-poll');
  } else if (!_planAutoTimer) {
    _planAutoTimer = setInterval(function () {
      if (document.hidden) return;
      _planAutoRun();
    }, 8000);
  }
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', startPlanAutoRefresh);
} else {
  startPlanAutoRefresh();
}


/**
 * 切换客户时重建计划表：先清空，再拉当前客户的计划。
 * 不这么做的话，上一个客户的计划会一直留在右边。
 */
async function loadFollowupPlan(phone, keepContent) {
  const host = document.getElementById('aiPlanHost');
  if (!host) return;
  // keepContent=true：刚生成完话术时用，先保留已有内容，等新数据回来直接替换，
  // 避免计划区闪一下空白
  if (!keepContent) host.innerHTML = '';

  if (!phone) return;
  try {
    const resp = await apiFetch(
      `${BASE_URL}/agents/followup_plan?ChatID=${encodeURIComponent(phone)}`
      + `&recipient=${encodeURIComponent(RECIPIENT)}`);
    const data = await resp.json();
    // 回来时客户又切走了 → 丢弃
    if (typeof selectedCustomer === 'undefined' || !selectedCustomer
        || selectedCustomer.phone_number !== phone) return null;
    if (data && data.state === 'success') {
      renderFollowupPlan(data.plan, data.next_at, data.ai_on,
                         data.quota_left, data.quota_max);
      return data;      // 调用方可以据此判断「有没有待发送步骤」
    }
    return null;
  } catch (e) {
    console.warn('[计划] 加载失败', e);
    return null;
  }
}
