// ===== 客户公司背景调研（Tavily 全网搜索）=====
// AI 在客户给出公司名/官网时自动搜索并把结果整理成表格存库，
// 这里负责：🤝 右边的按钮状态 + 点击查看表格 + WebSocket 实时刷新。

let currentCompanyResearch = null;   // { company, summary, table_data, sources, updated_at, ... }
let currentResearchPhone = null;

// 免费邮箱域名不能当客户官网（与后端 follow_system.FREE_MAIL_DOMAINS 保持一致）
const FREE_MAIL_DOMAINS = new Set([
  'gmail.com', 'googlemail.com', 'outlook.com', 'hotmail.com', 'live.com',
  'yahoo.com', 'ymail.com', 'qq.com', '163.com', '126.com', 'foxmail.com',
  'icloud.com', 'me.com', 'protonmail.com', 'proton.me', 'aol.com', 'gmx.com'
]);

/**
 * 从右侧“客户信息”面板取公司名 / 官网。
 * customer-detail.js 已经把 user_info 解析好写进了 dataset，这里直接复用；
 * 取不到就留空，由后端回退解析 client_infos.user_info。
 */
function companyParamsFromPanel() {
  const el = document.getElementById('userInfoValue');
  if (!el) return { company: '', website: '' };

  const company = (el.dataset.company || '').trim();
  let website = (el.dataset.website || '').trim();
  if (!website) {
    // user_info 里一般有业务邮箱，用邮箱域名当官网：eric@surangel.com → surangel.com
    const m = (el.dataset.email || '').trim().match(/@([\w-]+(?:\.[\w-]+)+)$/);
    if (m) website = m[1];
  }
  if (!website || FREE_MAIL_DOMAINS.has(website.toLowerCase())) website = '';

  return { company, website };
}

/**
 * 拉取指定客户的公司调研结果并更新按钮
 */
async function loadCompanyResearch(phone) {
  const btn = document.getElementById('companyResearchBtn');
  if (!btn) return;

  currentResearchPhone = phone;

  if (!phone) {
    btn.style.display = 'none';
    currentCompanyResearch = null;
    return;
  }

  try {
    const url = `${BASE_URL}/follower/company_research?phone=${encodeURIComponent(phone)}`;
    const resp = await apiFetch(url, { headers: { 'accept': 'application/json' } });
    const data = await resp.json();

    if (data.state === 'success' && data.data) {
      currentCompanyResearch = data.data;
      renderCompanyResearchBtn();
    } else {
      currentCompanyResearch = null;
      renderCompanyResearchBtn();
    }
  } catch (e) {
    console.error('加载公司调研失败:', e);
    currentCompanyResearch = null;
    renderCompanyResearchBtn();
  }
}

/**
 * 按钮两态：
 *   未调研 → “🏢 查看公司背景”（点击手动触发一次搜索）
 *   已就绪 → “🏢 公司名 92%”（点击打开调研表格）
 */
function renderCompanyResearchBtn() {
  const btn = document.getElementById('companyResearchBtn');
  if (!btn) return;

  btn.style.display = 'inline-block';

  if (currentCompanyResearch && currentCompanyResearch.company) {
    const name = currentCompanyResearch.company;
    const conf = Number(currentCompanyResearch.confidence || 0);
    const confLabel = currentCompanyResearch.confidence_label || '';
    btn.textContent = '🏢 ' + (name.length > 12 ? name.slice(0, 12) + '…' : name)
      + (conf ? ` ${conf}%` : '');
    btn.classList.add('has-research');
    btn.classList.toggle('low-confidence', conf > 0 && conf < 60);
    btn.title = `查看「${name}」的公司背景调研 · 准确率 ${conf}%${confLabel ? '（' + confLabel + '）' : ''} · 更新于 ${currentCompanyResearch.updated_at || '未知'}`;
    btn.disabled = false;
  } else {
    btn.textContent = '🏢 查看公司背景';
    btn.classList.remove('has-research');
    btn.classList.remove('low-confidence');
    btn.title = '点击查看该客户的公司背景调研；AI 拿到客户公司名/官网后会自动搜索生成，也可点这里手动触发';
    btn.disabled = false;
  }
}

/**
 * 手动搜索 / 重新搜索
 */
async function requestCompanyResearch(force) {
  const phone = currentResearchPhone || (selectedCustomer && selectedCustomer.phone_number);
  if (!phone) {
    alert('请先选择客户');
    return;
  }

  const btn = document.getElementById('companyResearchBtn');
  const oldText = btn.textContent;
  btn.disabled = true;
  btn.textContent = '⏳ 搜索中...';

  try {
    // 把面板上已解析好的公司名/官网一起带上，后端就不必再猜
    const { company, website } = companyParamsFromPanel();
    const url = `${BASE_URL}/follower/company_research?phone=${encodeURIComponent(phone)}`
      + `&company=${encodeURIComponent(company)}`
      + `&website=${encodeURIComponent(website)}`
      + `&force=${force ? 'true' : 'false'}`;
    const resp = await apiFetch(url, { method: 'POST', headers: { 'accept': 'application/json' } });
    const data = await resp.json();

    if (data.state === 'success' && data.data) {
      currentCompanyResearch = data.data;
      renderCompanyResearchBtn();
      openCompanyResearchModal();
    } else {
      alert(data.message || '搜索失败，请稍后再试');
      renderCompanyResearchBtn();
    }
  } catch (e) {
    console.error('公司调研请求失败:', e);
    alert('搜索请求失败，请检查网络');
    btn.textContent = oldText;
    btn.disabled = false;
  }
}

/**
 * 弹层展示表格
 */
function openCompanyResearchModal() {
  if (!currentCompanyResearch || !currentCompanyResearch.company) {
    // 没有结果时，直接发起一次手动搜索
    requestCompanyResearch(false);
    return;
  }

  const data = currentCompanyResearch;
  const rows = Array.isArray(data.table_data) ? data.table_data : [];
  const sources = Array.isArray(data.sources) ? data.sources : [];

  const rowsHtml = rows.map(r => {
    const field = String(r.field || '');
    const value = String(r.value || '未找到');
    // 不良记录一栏：有实质记录时高亮提醒
    const isRisk = field.indexOf('不良记录') !== -1;
    const isClean = isRisk && (value.indexOf('未发现') !== -1 || value === '未找到');
    const cls = isRisk ? ` class="row-risk"` : '';
    const tdCls = isClean ? ' class="clean"' : '';

    // 单字段准确率
    const score = Number(r.score || 0);
    const level = score >= 80 ? 'high' : (score >= 60 ? 'mid' : (score >= 40 ? 'low' : 'bad'));
    const scoreHtml = score
      ? `<span class="field-score ${level}" title="该字段准确率 ${score}%${r.uncertain ? '（结论不确定）' : ''}">${score}</span>`
      : '';
    const srcHtml = (Array.isArray(r.sources) && r.sources.length)
      ? `<div class="field-sources">来源：${r.sources.map(s => escapeHtml(String(s))).join(' · ')}</div>`
      : '';

    return `
    <tr${cls}>
      <th>${escapeHtml(field)}</th>
      <td${tdCls}>
        <div class="field-value-row">
          <span class="field-value">${escapeHtml(value).replace(/\n/g, '<br>')}</span>
          ${scoreHtml}
        </div>
        ${srcHtml}
      </td>
    </tr>
  `;
  }).join('');

  // Phase 33：来源链接来自 AI/网页抓取，必须先过协议白名单再转义。
  const safeHref = (u) => {
    const s = (window.DomSafe) ? DomSafe.safeUrl(u) : (/^https?:\/\//i.test(String(u || '')) ? String(u) : '');
    return s ? escapeHtml(s) : '#';
  };
  const sourcesHtml = sources.slice(0, 8).map(s => `
    <li><a href="${safeHref(s.url)}" target="_blank" rel="noopener">${escapeHtml(s.title || s.url || '')}</a></li>
  `).join('');

  const conf = Number(data.confidence || 0);
  const confLabel = data.confidence_label || '';
  const reasons = Array.isArray(data.confidence_reasons) ? data.confidence_reasons : [];
  const confHtml = conf ? `
      <div class="company-research-confidence ${conf >= 80 ? 'high' : (conf >= 60 ? 'mid' : 'low')}">
        <div class="company-research-confidence-head">
          <span class="company-research-confidence-score">综合准确率 ${conf}%</span>
          <span class="company-research-confidence-label">${escapeHtml(confLabel)}</span>
        </div>
        ${reasons.length ? `<ul>${reasons.map(r => `<li>${escapeHtml(String(r))}</li>`).join('')}</ul>` : ''}
      </div>` : '';

  const overlay = document.createElement('div');
  overlay.className = 'client-info-modal-overlay';
  overlay.innerHTML = `
    <div class="client-info-modal company-research-modal">
      <h3>🏢 公司背景调研</h3>
      <div class="client-info-modal-phone">
        ${escapeHtml(data.company || '')}
        ${data.website ? ` · <a href="${safeHref(/^https?:\/\//i.test(String(data.website)) ? data.website : 'http://' + data.website)}" target="_blank" rel="noopener">${escapeHtml(data.website)}</a>` : ''}
      </div>
      ${confHtml}
      ${data.summary ? `<div class="company-research-summary">${escapeHtml(data.summary)}</div>` : ''}
      <div class="company-research-table-wrap">
        <table class="company-research-table">
          <tbody>${rowsHtml || '<tr><td>暂无数据</td></tr>'}</tbody>
        </table>
      </div>
      ${sourcesHtml ? `
        <div class="company-research-sources">
          <div class="company-research-sources-title">信息来源</div>
          <ul>${sourcesHtml}</ul>
        </div>` : ''}
      <div class="company-research-footer">
        <span class="company-research-time">更新于 ${escapeHtml(data.updated_at || '未知')}</span>
      </div>
      <div class="client-info-modal-actions">
        <button class="btn-cancel" id="companyResearchRescan">🔄 重新搜索</button>
        <button class="btn-save" id="companyResearchClose">关闭</button>
      </div>
    </div>
  `;
  document.body.appendChild(overlay);

  // Phase 34.6：统一关闭入口，所有路径都解绑 Esc 监听，避免反复打开累积。
  const closeResearchModal = () => {
    overlay.remove();
    document.removeEventListener('keydown', onKeyDown);
  };

  document.getElementById('companyResearchClose').addEventListener('click', () => closeResearchModal());
  document.getElementById('companyResearchRescan').addEventListener('click', () => {
    closeResearchModal();
    requestCompanyResearch(true);
  });
  overlay.addEventListener('click', (e) => {
    if (e.target === overlay) closeResearchModal();
  });
  const onKeyDown = (e) => {
    if (e.key === 'Escape') closeResearchModal();
  };
  document.addEventListener('keydown', onKeyDown);
}

/**
 * WebSocket 推送：AI 后台搜完 → 当前正在看该客户则立即刷新
 */
function handleCompanyResearchPush(data) {
  if (!data || !data.phone) return;
  if (selectedCustomer && selectedCustomer.phone_number === data.phone) {
    loadCompanyResearch(data.phone);
  }
}

// 按钮点击（脚本在按钮之后加载，直接绑定即可）
(function bindCompanyResearchBtn() {
  const btn = document.getElementById('companyResearchBtn');
  if (!btn) return;
  btn.addEventListener('click', () => {
    if (currentCompanyResearch && currentCompanyResearch.company) {
      openCompanyResearchModal();
    } else {
      requestCompanyResearch(false);
    }
  });
})();
