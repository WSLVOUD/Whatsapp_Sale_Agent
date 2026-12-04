// ===== 右侧详情面板、状态按钮、提醒日期、通知下拉、客户信息编辑 =====

let aiGeneratedText = '';
// AI 话术请求序号：切换客户 / 重新生成时 +1，旧请求回来后直接丢弃（防止串客户）
let _aiScriptReqSeq = 0;

function invalidateAiScriptFetch() {
  _aiScriptReqSeq += 1;
}
let generatedImageUrl = '';
let selectedCustomerType = null;
let selectedDealThanksTag = null;
// Phase 34.5：当前客户由 CustomerState 持有（window.selectedCustomer 是访问器别名）。
// 这里不再声明 let selectedCustomer，避免出现第二个所有者。

// 按客户手机号缓存脚本状态，切换客户时保留 AI 话术等内容
const customerScriptCache = {}; // { phone: { aiText, imageUrl, customerType, profileType, dealThanksTag, manualChat } }

/**
 * 将当前客户的脚本状态保存到缓存（内存 + IndexedDB）
 */
function saveCurrentScriptState() {
  if (!selectedCustomer) return;
  const phone = selectedCustomer.phone_number;
  if (!customerScriptCache[phone]) customerScriptCache[phone] = {};
  customerScriptCache[phone].aiText = aiGeneratedText;
  customerScriptCache[phone].imageUrl = generatedImageUrl;
  customerScriptCache[phone].customerType = selectedCustomerType;
  customerScriptCache[phone].dealThanksTag = selectedDealThanksTag;
  const manualStore = document.getElementById('manualChatContent');
  customerScriptCache[phone].manualChat = manualStore ? manualStore.value : '';
  // 持久化到 IndexedDB，刷新页面后仍可恢复
  ChatDB.saveScriptState(phone, customerScriptCache[phone]).catch(() => {});
}

/**
 * 从缓存加载指定客户的脚本状态到全局变量（优先 IndexedDB，回退内存缓存）
 */
async function loadScriptStateForPhone(phone) {
  // 切换客户：立刻作废上一个客户还在跑的生成请求，并清空话术框
  try { invalidateAiScriptFetch(); } catch (_) {}
  try {
    if (typeof aiChatBox !== 'undefined' && aiChatBox) aiChatBox.innerText = '';
  } catch (_) {}

  // 优先从 IndexedDB 加载
  try {
    const dbState = await ChatDB.getScriptState(phone);
    if (dbState) {
      aiGeneratedText = dbState.aiText || '';
      generatedImageUrl = dbState.imageUrl || '';
      selectedCustomerType = dbState.customerType || null;
      selectedDealThanksTag = dbState.dealThanksTag || null;
      const manualStore = document.getElementById('manualChatContent');
      if (manualStore) manualStore.value = dbState.manualChat || '';
      // 同步到内存缓存
      customerScriptCache[phone] = dbState;
      return;
    }
  } catch (e) {
    console.error('从 IndexedDB 加载话术失败:', e);
  }
  // 回退到内存缓存
  const cached = customerScriptCache[phone] || {};
  aiGeneratedText = cached.aiText || '';
  generatedImageUrl = cached.imageUrl || '';
  selectedCustomerType = cached.customerType || null;
  selectedDealThanksTag = cached.dealThanksTag || null;
  const manualStore = document.getElementById('manualChatContent');
  if (manualStore) manualStore.value = cached.manualChat || '';
}

/**
 * 更新UI右侧详情面板
 */
function renderDetailPanel() {
  const isNotargetTab = currentTab === 'notarget';

  // 隐藏所有
  actionDetailContent.style.display = 'none';
  notargetDetailContent.style.display = 'none';
  emptyPlaceholder.style.display = 'none';
  feedbackContainer.style.display = 'none';

  const imageGenSection = document.getElementById('imageGenSection');
  if (imageGenSection) imageGenSection.style.display = 'none';
  document.getElementById('imagePreviewContainer').style.display = 'none';

  if (!selectedCustomer) {
    emptyPlaceholder.style.display = 'flex';
    // 隐藏编辑按钮
    const editBtn = document.getElementById('btnEditClientInfo');
    if (editBtn) editBtn.style.display = 'none';
    // 重置聊天面板
    resetChatPanel();
    return;
  }

  if (isNotargetTab) {
    notargetDetailContent.style.display = 'flex';
    document.getElementById('notargetPhoneDisplay').textContent = formatPhoneForDisplay(selectedCustomer.phone_number);
    renderNotargetButtons();
  } else {
    actionDetailContent.style.display = 'flex';
    selectedPhoneDisplay.textContent = formatPhoneForDisplay(selectedCustomer.phone_number);
    renderOwner(selectedCustomer.phone_number);
    aiChatBox.innerText = aiGeneratedText || '';

    // 恢复手动导入聊天内容的显示状态（内容已在 loadScriptStateForPhone 中恢复）
    const manualStore = document.getElementById('manualChatContent');
    const importBtn = document.getElementById('btnImportChat');
    const importIndicator = document.getElementById('importChatIndicator');
    if (manualStore && manualStore.value.trim()) {
      if (importBtn) importBtn.classList.add('has-content');
      if (importIndicator) importIndicator.style.display = 'inline';
    } else {
      if (importBtn) importBtn.classList.remove('has-content');
      if (importIndicator) importIndicator.style.display = 'none';
    }

    updateFeedbackButtonState();
    renderStateButtons();
    initCustomerTypeTags();
    initDealThanksTags();
  }

  // 更新提醒日期显示
  updateReminderDisplay();
}

/**
 * 重置聊天面板
 */
function resetChatPanel() {
  document.getElementById('chatHistoryEmpty').style.display = 'flex';
  document.getElementById('chatHistoryEmpty').innerHTML = '👈 点击左侧客户查看聊天记录';
  document.getElementById('chatHistoryMessages').style.display = 'none';
  document.getElementById('chatHistoryLoading').style.display = 'none';
  document.getElementById('chatLoadMore').style.display = 'none';
  document.getElementById('chatHistoryPhone').textContent = '';
  // Phase 34.3：关闭聊天面板时作废当前会话（中止在途请求、阻止迟到响应写 UI）
  if (typeof ConversationSession !== 'undefined') ConversationSession.clear();
  chatState = {
    conversationId: null,
    pageSize: 30,
    hasMoreLocal: false,
    oldestTimestamp: null,
    loading: false,
    allLoaded: false
  };
}

/**
 * 根据当前标签生成状态转换按钮
 */
function renderStateButtons() {
  if (!selectedCustomer || currentTab === 'notarget') return;

  const currentStateValue = STATE_MAP[currentTab];
  const otherStates = [0, 1, 2, 3, 5, 6].filter(s => s !== currentStateValue);

  let html = '';
  otherStates.forEach(state => {
    const label = STATE_LABELS[state];
    let btnClass = 'btn-outline';
    if (state === 3) btnClass = 'btn-success';
    else if (state === 1) btnClass = 'btn-primary';
    else if (state === 2) btnClass = 'btn-warning';
    else if (state === 5) btnClass = 'btn-danger';
    else if (state === 6) btnClass = 'btn-important';
    html += `<button class="btn ${btnClass} update-state-btn" data-new-state="${state}">📌 转为${label}</button>`;
  });
  // 公海按钮
  html += `<button class="btn btn-warning update-state-btn" data-new-state="4">🌊 掉落公海</button>`;

  stateButtonsContainer.innerHTML = html;

  // 绑定状态更新事件
  document.querySelectorAll('.update-state-btn').forEach(btn => {
    btn.addEventListener('click', function () {
      const newState = parseInt(this.dataset.newState);
      runStateChange(this, document.querySelectorAll('.update-state-btn'), newState);
    });
  });
}

/**
 * 统一的「切换客户状态」处理：
 *   点击后立刻更新界面（计数 ±1、卡片移走），请求在后台跑，
 *   成功只弹一个非阻塞提示；失败再回滚并提示。
 * 这样不管服务器多慢，按钮都是“秒响应”。
 */
async function runStateChange(btn, allBtns, newState) {
  if (!selectedCustomer) return;
  const phone = selectedCustomer.phone_number;
  // 所有状态都必须是当前业务员自己的状态；只有传 recipient 才能按人分开
  const recipient = RECIPIENT;

  // 防连点
  if (btn.dataset.busy === '1') return;
  const oldStateRaw = selectedCustomer.state_follow;
  const oldState = (oldStateRaw === undefined || oldStateRaw === null)
    ? (STATE_MAP[currentTab] !== undefined ? STATE_MAP[currentTab] : 0)
    : Number(oldStateRaw);

  btn.dataset.busy = '1';
  (allBtns || []).forEach(b => { b.disabled = true; });
  const oldText = btn.textContent;
  btn.textContent = '⏳ 已切换，正在同步...';

  // ① 立刻更新界面（不等接口）
  let rollback = function () {};
  try {
    if (typeof applyOptimisticStateChange === 'function') {
      rollback = applyOptimisticStateChange(phone, oldState, newState) || rollback;
    }
  } catch (e) { console.warn('乐观更新失败（忽略）', e); }

  try {
    const result = await updateCustomerState(phone, newState, recipient, null);

    if (result && result.state === 'success') {
      const tip = `✅ ${result.response || '状态更新成功'}`;
      if (typeof showAiSwitchToast === 'function') showAiSwitchToast(tip);
      try {
        if (typeof selectedCustomer !== 'undefined' && selectedCustomer
            && selectedCustomer.phone_number === phone) {
          selectedCustomer.state_follow = newState;
        }
      } catch (e) { /* 忽略 */ }

      if (newState !== currentState) {
        saveCurrentScriptState();
        selectedCustomer = null;
        aiGeneratedText = '';
        renderDetailPanel();
      }
      // 后台校准（拉服务端真实数据，顺便把其它标签的计数也对齐）
      if (typeof loadCustomers === 'function') {
        loadCustomers(currentState).catch(e => console.warn('刷新列表失败', e));
      }
    } else {
      rollback();
      // 后端给了明确原因（例如「你不是该客户主要负责人，无法掉入公海」）就直接显示原话
      const why = (result && (result.response || result.message)) || '';
      if (why) {
        alert('⚠️ ' + why);
        if (typeof showAiSwitchToast === 'function') showAiSwitchToast('⚠️ ' + why);
      } else {
        const msg = '更新失败: ' + JSON.stringify(result);
        if (typeof showAiSwitchToast === 'function') showAiSwitchToast('⚠️ ' + msg);
        else alert(msg);
      }
    }
  } catch (err) {
    rollback();
    const msg = '更新状态请求失败: ' + (err && err.message ? err.message : err);
    if (typeof showAiSwitchToast === 'function') showAiSwitchToast('⚠️ ' + msg);
    else alert(msg);
  } finally {
    btn.dataset.busy = '0';
    btn.textContent = oldText;
    (allBtns || []).forEach(b => { b.disabled = false; });
  }
}

/**
 * 无效客户(state=5)界面中的恢复按钮：可转为跟进/激活/逼单/成交/公海
 */
function renderNotargetButtons() {
  const container = document.getElementById('notargetStateButtonsContainer');
  if (!container || !selectedCustomer) return;

  // 对无效客户(state=5)，可以转到 0/1/2/3/4/6
  const targetStates = [0, 1, 2, 3, 4, 6];

  let html = '';
  targetStates.forEach(state => {
    const label = STATE_LABELS[state];
    let btnClass = 'btn-outline';
    if (state === 3) btnClass = 'btn-success';
    else if (state === 1) btnClass = 'btn-primary';
    else if (state === 2) btnClass = 'btn-warning';
    else if (state === 4) btnClass = 'btn-warning';
    else if (state === 6) btnClass = 'btn-important';
    html += `<button class="btn ${btnClass} update-state-btn" data-new-state="${state}">📌 转为${label}</button>`;
  });

  container.innerHTML = html;

  // 绑定状态更新事件
  container.querySelectorAll('.update-state-btn').forEach(btn => {
    btn.addEventListener('click', function () {
      const newState = parseInt(this.dataset.newState);
      runStateChange(this, container.querySelectorAll('.update-state-btn'), newState);
    });
  });
}

// ===== 客户类型标签初始化 =====
function initCustomerTypeTags() {
  const container = document.getElementById('customerTypeTags');
  const containerWrapper = document.getElementById('customerTypeTagsContainer');
  if (!container || !containerWrapper) return;

  const isNonActionTab = currentTab === 'notarget';
  containerWrapper.style.display = (selectedCustomer && !isNonActionTab) ? 'block' : 'none';
  if (!selectedCustomer || isNonActionTab) return;

  container.innerHTML = '';
  CUSTOMER_TYPE_TAGS.forEach(tag => {
    const span = document.createElement('span');
    span.className = 'customer-type-tag';
    if (selectedCustomerType === tag) {
      span.classList.add('active');
    }
    span.textContent = tag;
    span.addEventListener('click', () => {
      const wasActive = span.classList.contains('active');
      container.querySelectorAll('.customer-type-tag').forEach(t => t.classList.remove('active'));
      if (!wasActive) {
        span.classList.add('active');
        selectedCustomerType = tag;
        doGenerateAiScript(null, null, tag, RECIPIENT);
      } else {
        selectedCustomerType = null;
      }
    });
    container.appendChild(span);
  });
}

// ===== 成交感谢标签初始化（仅成交客户tab显示） =====
function initDealThanksTags() {
  const container = document.getElementById('dealThanksTags');
  const containerWrapper = document.getElementById('dealThanksTagsContainer');
  if (!container || !containerWrapper) return;

  const isDealTab = currentTab === 'deal';
  containerWrapper.style.display = (selectedCustomer && isDealTab) ? 'block' : 'none';
  if (!selectedCustomer || !isDealTab) return;

  container.innerHTML = '';
  DEAL_THANKS_TAGS.forEach(tag => {
    const span = document.createElement('span');
    span.className = 'customer-type-tag';
    if (selectedDealThanksTag === tag) {
      span.classList.add('active');
    }
    span.textContent = tag;
    span.addEventListener('click', () => {
      const wasActive = span.classList.contains('active');
      container.querySelectorAll('.customer-type-tag').forEach(t => t.classList.remove('active'));
      if (!wasActive) {
        span.classList.add('active');
        selectedDealThanksTag = tag;
        doGenerateAiScript(null, null, tag, RECIPIENT);
      } else {
        selectedDealThanksTag = null;
      }
    });
    container.appendChild(span);
  });
}

/**
 * 更新反馈按钮状态
 */
function updateFeedbackButtonState() {
  if (aiGeneratedText && aiGeneratedText.trim() && selectedCustomer) {
    feedbackBtn.disabled = false;
  } else {
    feedbackBtn.disabled = true;
  }
}

// ===== 客户信息加载和保存 =====

/**
 * 解析 "key: value, key2: value2" 格式文本为对象
 * 兼容 "name: '张三', email: '123@xxx.com'" 这类后端 Python dict repr 格式
 */
function parseKeyValueText(raw) {
  const result = {};
  const segments = raw.split(/[,，]/);
  segments.forEach(seg => {
    const m = seg.match(/^\s*(?:['"]?)([^'":：]+)(?:['"]?)\s*[:：]\s*(.+?)\s*$/);
    if (m) {
      const key = m[1].trim().toLowerCase();
      let val = m[2].trim();
      // 去掉包裹的引号
      val = val.replace(/^['"](.*)['"]$/, '$1').trim();
      if (key && val) result[key] = val;
    }
  });
  return result;
}

/**
 * 从客户信息数据中提取 email / company / pushname 独立字段
 * 优先级：API 独立字段 → JSON 解析 → key:value 解析 → 换行拆分
 */
/** 把 {"a":"b"} 这种文本变成「a：b」的多行；解析失败原样返回（绝不抛错） */
function prettyInfoText(value) {
  var LBL = { name: '👤 姓名', pushname: '👤 姓名', company: '🏢 公司',
              email: '✉️ 邮箱', Email: '✉️ 邮箱',
              web: '🌐 网站', website: '🌐 网站', Website: '🌐 网站',
              details: '📋 项目详情', follow_time: '⏰ 跟进时间',
              country: '🌍 国家', phone: '📞 电话', address: '📍 地址', notes: '📝 备注' };
  var ORDER = ['name', 'pushname', 'company', 'email', 'web', 'website',
               'phone', 'country', 'address', 'details', 'follow_time', 'notes'];
  function render(obj) {
    var keys = Object.keys(obj).filter(function (k) {
      return obj[k] !== null && obj[k] !== undefined && String(obj[k]).trim() !== '';
    });
    if (!keys.length) return '';
    keys.sort(function (a, b) {
      var ia = ORDER.indexOf(a), ib = ORDER.indexOf(b);
      return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
    });
    return keys.map(function (k) {
      var v = obj[k];
      if (Array.isArray(v)) v = v.join('、');
      return (LBL[k] || ('▪️ ' + k)) + '：' + String(v).trim();
    }).join('\n');
  }
  try {
    if (value === null || value === undefined) return '';
    if (typeof value === 'object') {
      return render(value) || String(value);
    }
    var raw = String(value).trim();
    if (!raw) return '';
    var cleaned = raw.replace(/^```(?:json)?/i, '').replace(/```$/, '').trim();
    if (cleaned.charAt(0) === '{' || cleaned.charAt(0) === '[') {
      var obj = JSON.parse(cleaned);
      if (obj && typeof obj === 'object' && !Array.isArray(obj)) {
        return render(obj) || raw;
      }
    }
    // 不是 JSON？再试 "Name: xx, Email: yy, Website: zz" 这种一行多个 key:value
    if (raw.indexOf(':') > 0) {
      var out = [];
      raw.split(/\s*[,;]\s*(?=[A-Za-z\u4e00-\u9fff][^:]{1,20}:)/).forEach(function (seg) {
        var m = seg.match(/^\s*([A-Za-z\u4e00-\u9fff][^:]{0,20}):\s*(.+)$/);
        if (m) {
          var k = m[1].trim();
          var lk = k.toLowerCase();
          var label = LBL[lk] || LBL[k] || ('▪️ ' + k);
          out.push(label + '：' + m[2].trim());
        } else if (out.length) {
          out[out.length - 1] += ' ' + seg.trim();
        }
      });
      if (out.length) return out.join('\n');
    }
    return raw;
  } catch (e) {
    return String(value == null ? '' : value);
  }
}

function extractUserInfoFields(data, userInfo) {
  const parsedEmail = data.email || '';
  const parsedCompany = data.company || '';
  const parsedPushname = data.pushname || '';
  if (parsedEmail || parsedCompany || parsedPushname) {
    return { email: parsedEmail, company: parsedCompany, pushname: parsedPushname };
  }
  if (!userInfo) return { email: '', company: '', pushname: '' };
  const raw = String(userInfo).trim();

  // 1. JSON 解析
  try {
    const obj = JSON.parse(raw);
    if (obj && typeof obj === 'object') {
      return {
        email: obj.email || obj.Email || obj.EMAIL || obj['邮箱'] || '',
        company: obj.company || obj.Company || obj.website || obj.Website || obj['公司'] || '',
        pushname: obj.name || obj.Name || obj.pushname || obj.Pushname || obj['姓名'] || ''
      };
    }
  } catch (_) { /* 不是 JSON，继续 */ }

  // 2. key: value 解析（兼容 "name: '张三', email: '123@xxx.com'"）
  const kv = parseKeyValueText(raw);
  if (Object.keys(kv).length > 0) {
    return {
      email: kv.email || kv.mail || kv['邮箱'] || '',
      company: kv.company || kv.website || kv.web || kv['公司'] || '',
      pushname: kv.name || kv.pushname || kv['姓名'] || ''
    };
  }

  // 3. 换行拆分
  const lines = raw.split('\n').map(s => s.trim());
  return { email: lines[0] || '', company: lines[1] || '', pushname: lines[2] || '' };
}

/**
 * 姓名来自 WhatsApp 昵称时，直接在「姓名：XXX」这一行后面加个括号说明。
 * 客户自己在聊天里报了名字（或业务员改过）→ 不加任何东西。
 */
function decorateNameLine(userInfoValue, fields) {
  if (!userInfoValue) return;

  const cust = (typeof selectedCustomer !== 'undefined') ? selectedCustomer : null;
  const src = String((cust && cust.pushname_source) || '');
  if (src !== 'whatsapp') return;      // 人工确认过 → 不标注

  // 客户自己在聊天里报了名字（AI 提取到的姓名 ≠ WhatsApp 昵称）→ 不标注
  const aiName = String((fields && fields.pushname) || '').trim();
  const waName = String((cust && cust.pushname) || '').trim();
  if (aiName && waName && aiName.toLowerCase() !== waName.toLowerCase()) return;

  const NOTE = '（客户未透露姓名，此名字来自 WhatsApp 名称）';
  const text = userInfoValue.textContent || '';
  if (!text || text.indexOf('WhatsApp') >= 0) return;

  const lines = text.split('\n');
  for (let i = 0; i < lines.length; i++) {
    // 行可能带图标前缀（👤 姓名：xxx）或全角冒号，这里只认关键字
    if (/(姓名|name)\s*[:：]/i.test(lines[i])) {
      lines[i] = lines[i].replace(/\s+$/, '') + NOTE;
      userInfoValue.textContent = lines.join('\n');
      return;
    }
  }
}

async function loadClientInfo(phone) {
  const section = document.getElementById('clientInfoSection');
  const loading = document.getElementById('clientInfoLoading');
  const userInfoValue = document.getElementById('userInfoValue');
  const projectInfoValue = document.getElementById('projectInfoValue');
  const countryInfoValue = document.getElementById('countryInfoValue');

  if (!section) return;

  loading.style.display = 'block';
  userInfoValue.textContent = '⏳ 加载中...';
  userInfoValue.classList.add('empty');
  userInfoValue.contentEditable = 'false';
  projectInfoValue.textContent = '⏳ 加载中...';
  projectInfoValue.classList.add('empty');
  projectInfoValue.contentEditable = 'false';
  if (countryInfoValue) {
    countryInfoValue.textContent = '⏳ 加载中...';
    countryInfoValue.classList.add('empty');
    countryInfoValue.contentEditable = 'false';
  }

  try {
    const conversation_id = encodeURIComponent(phone + '+' + RECIPIENT);
    const url = `${CHAT_API_BASE}/client/basic_info?conversation_id=` + conversation_id;
    // 超时保护：服务端卡住时显示「加载失败」，不要一直转圈
    // Phase 33：统一由 apiFetch 的超时机制处理，不再自建 AbortController。
    const response = await apiFetch(url, {
      method: 'GET',
      headers: { 'accept': 'application/json' },
      timeout: 15000
    });
    const data = await response.json();

    loading.style.display = 'none';

    // 客户信息 — 用 data.user_info 显示，同时尝试提取独立字段值存入 dataset
    const userInfo = data.user_info;
    if (userInfo !== undefined && userInfo !== null && String(userInfo).trim() !== '') {
      userInfoValue.textContent = prettyInfoText(userInfo);
      userInfoValue.classList.remove('empty');
    } else {
      userInfoValue.textContent = '暂无数据';
      userInfoValue.classList.add('empty');
    }
    userInfoValue.dataset.phone = phone;
    // 提取 email / company / pushname（统一解析：API 独立字段 → JSON → key:value → 换行）
    const fields = extractUserInfoFields(data, userInfo);
    userInfoValue.dataset.email = fields.email;
    userInfoValue.dataset.company = fields.company;
    userInfoValue.dataset.pushname = fields.pushname;

    // 姓名来自 WhatsApp 昵称时，直接在「姓名：XXX」后面加括号说明
    // （客户自己报过名字 / 业务员改过 → 不加）
    try {
      decorateNameLine(userInfoValue, fields);
    } catch (e) { /* 标注失败不影响信息显示 */ }

    // project_info
    const projectInfo = data.project_info;
    let infoText = '';
    if (projectInfo !== undefined && projectInfo !== null) {
      if (typeof projectInfo === 'object') {
        infoText = prettyInfoText(projectInfo);
      } else {
        infoText = prettyInfoText(projectInfo);
      }
    }
    if (infoText.trim() !== '') {
      projectInfoValue.textContent = infoText;
      projectInfoValue.dataset.phone = phone;
      loadProjectInfoCn(phone, projectInfoValue);
      projectInfoValue.classList.remove('empty');
    } else {
      projectInfoValue.textContent = '暂无数据';
      projectInfoValue.classList.add('empty');
    }
    projectInfoValue.dataset.phone = phone;
    projectInfoValue.dataset.projectInfo = infoText;

    // country
    if (countryInfoValue) {
      const country = data.country;
      const countryText = (country !== undefined && country !== null && String(country).trim() !== '') ? String(country).trim() : '';
      if (countryText) {
        countryInfoValue.textContent = countryText;
        countryInfoValue.classList.remove('empty');
      } else {
        countryInfoValue.textContent = '暂无数据';
        countryInfoValue.classList.add('empty');
      }
      countryInfoValue.dataset.phone = phone;
      countryInfoValue.dataset.country = countryText;
    }

    // 显示编辑按钮
    const editBtn = document.getElementById('btnEditClientInfo');
    if (editBtn) editBtn.style.display = 'inline-block';

  } catch (err) {
    console.error('加载客户信息失败:', err);
    loading.style.display = 'none';
    userInfoValue.textContent = '加载失败';
    userInfoValue.classList.add('empty');
    projectInfoValue.textContent = '加载失败';
    projectInfoValue.classList.add('empty');
    if (countryInfoValue) {
      countryInfoValue.textContent = '加载失败';
      countryInfoValue.classList.add('empty');
    }
  }
}

/**
 * 打开编辑客户信息的弹窗表单 — 一次性编辑所有字段
 * 默认值取客户已有信息（重新拉取最新数据，失败时回退 dataset）
 */
async function showEditClientInfoModal() {
  if (!selectedCustomer) return;
  const phone = selectedCustomer.phone_number;

  // 移除已有弹窗
  const existing = document.querySelector('.client-info-modal-overlay');
  if (existing) existing.remove();

  const userInfoEl = document.getElementById('userInfoValue');
  const projectInfoEl = document.getElementById('projectInfoValue');
  const countryInfoEl = document.getElementById('countryInfoValue');

  // 默认值：优先重新拉取最新数据解析，失败时回退 dataset
  let currentEmail = userInfoEl ? (userInfoEl.dataset.email || '') : '';
  let currentCompany = userInfoEl ? (userInfoEl.dataset.company || '') : '';
  let currentPushname = userInfoEl ? (userInfoEl.dataset.pushname || '') : '';
  let currentProjectInfo = projectInfoEl ? (projectInfoEl.dataset.projectInfo || '') : '';
  let currentCountry = countryInfoEl ? (countryInfoEl.dataset.country || '') : '';

  try {
    const data = await fetchClientInfo(phone);
    if (data && typeof data === 'object') {
      // email / company / pushname
      const fields = extractUserInfoFields(data, data.user_info);
      currentEmail = fields.email;
      currentCompany = fields.company;
      currentPushname = fields.pushname;
      // project_info：若为 JSON {details, follow_time} 则取 details 作为可编辑值
      if (data.project_info !== undefined && data.project_info !== null) {
        let pjText = typeof data.project_info === 'object'
          ? (data.project_info.details || '')
          : String(data.project_info);
        try {
          const pj = JSON.parse(pjText);
          if (pj && typeof pj === 'object' && pj.details) pjText = String(pj.details);
        } catch (_) { /* 非 JSON，直接用原文 */ }
        currentProjectInfo = pjText;
      }
      // country
      if (data.country !== undefined && data.country !== null) {
        currentCountry = String(data.country).trim();
      }
      // 同步更新 dataset，保证再次打开弹窗与显示区域一致
      if (userInfoEl) {
        userInfoEl.dataset.email = currentEmail;
        userInfoEl.dataset.company = currentCompany;
        userInfoEl.dataset.pushname = currentPushname;
      }
      if (projectInfoEl) projectInfoEl.dataset.projectInfo = currentProjectInfo;
      if (countryInfoEl) countryInfoEl.dataset.country = currentCountry;
    }
  } catch (err) {
    console.warn('拉取最新客户信息失败，使用本地缓存值:', err);
  }

  const overlay = document.createElement('div');
  overlay.className = 'client-info-modal-overlay';
  overlay.innerHTML = `
    <div class="client-info-modal">
      <h3>✏️ 编辑客户信息</h3>
      <div class="client-info-modal-phone">📱 ${formatPhoneForDisplay(phone)}</div>
      <div class="client-info-modal-form">
        <div class="client-info-modal-field">
          <label>📧 邮箱</label>
          <input type="text" id="modalEmail" value="${escapeHtml(currentEmail)}" placeholder="例如：client@example.com">
        </div>
        <div class="client-info-modal-field">
          <label>🏢 公司</label>
          <input type="text" id="modalCompany" value="${escapeHtml(currentCompany)}" placeholder="例如：ABC Technology Ltd.">
        </div>
        <div class="client-info-modal-field">
          <label>👤 客户姓名</label>
          <input type="text" id="modalPushname" value="${escapeHtml(currentPushname)}" placeholder="例如：John Doe">
        </div>
        <div class="client-info-modal-field">
          <label>📋 项目信息</label>
          <textarea id="modalProjectInfo" rows="3" placeholder="例如：P3室内LED屏幕，3m×2m...">${escapeHtml(currentProjectInfo)}</textarea>
        </div>
        <div class="client-info-modal-field">
          <label>🌍 国家地区</label>
          <input type="text" id="modalCountry" value="${escapeHtml(currentCountry)}" placeholder="例如：Indonesia">
        </div>
      </div>
      <div class="client-info-modal-actions">
        <button class="btn-cancel" id="clientInfoModalCancel">取消</button>
        <button class="btn-save" id="clientInfoModalSave">💾 保存</button>
      </div>
    </div>
  `;
  document.body.appendChild(overlay);

  // Phase 34.6：编辑资料弹窗的统一关闭入口（取消/保存/Esc 都要解绑监听）。
  const closeEditClientModal = () => {
    overlay.remove();
    document.removeEventListener('keydown', onKeyDown);
  };

  // 取消按钮
  document.getElementById('clientInfoModalCancel').addEventListener('click', () => closeEditClientModal());
  // 注意：不再监听遮罩层点击关闭。误触卡片外区域时保持弹窗与已填内容，
  // 只允许通过「取消」或「保存」离开，避免输入丢失。

  // 保存按钮
  document.getElementById('clientInfoModalSave').addEventListener('click', async () => {
    const email = document.getElementById('modalEmail').value.trim();
    const company = document.getElementById('modalCompany').value.trim();
    const pushname = document.getElementById('modalPushname').value.trim();
    const projectInfo = document.getElementById('modalProjectInfo').value.trim();
    const country = document.getElementById('modalCountry').value.trim();

    const saveBtn = document.getElementById('clientInfoModalSave');
    saveBtn.textContent = '⏳ 保存中...';
    saveBtn.disabled = true;

    try {
      await saveClientInfo(phone, {
        email: email || undefined,
        company: company || undefined,
        pushname: pushname || undefined,
        project_info: projectInfo || undefined,
        country: country || undefined,
      });

      // 更新显示区域 + dataset（确保再次打开弹窗时读到最新值）
      if (userInfoEl) {
        // 用 prettyInfoText 重新渲染，保留「👤 姓名 / 🏢 公司」这些图标和标签；
        // 以前是直接把值用换行拼起来，所以保存后图标全没了。
        const _obj = {};
        if (email) _obj.email = email;
        if (company) _obj.company = company;
        if (pushname) _obj.name = pushname;
        const _pretty = prettyInfoText(_obj);
        userInfoEl.textContent = _pretty || '暂无数据';
        userInfoEl.classList.toggle('empty', !_pretty);
        userInfoEl.dataset.email = email;
        userInfoEl.dataset.company = company;
        userInfoEl.dataset.pushname = pushname;
        // 业务员在表单里保存了姓名 = 人工确认过 → 来源改 manual，括号一律去掉
        // （以前只有「名字真的被改了」才去掉，业务确认原名正确时去不掉）
        try {
          if (pushname && selectedCustomer) {
            selectedCustomer.pushname = pushname;
            selectedCustomer.pushname_source = 'manual';
          }
          decorateNameLine(userInfoEl, { pushname: pushname });
        } catch (e) { /* 忽略 */ }
      }
      if (projectInfoEl) {
        projectInfoEl.textContent = projectInfo || '暂无数据';
        projectInfoEl.classList.toggle('empty', !projectInfo);
        projectInfoEl.dataset.projectInfo = projectInfo;
      }
      if (countryInfoEl) {
        countryInfoEl.textContent = country || '暂无数据';
        countryInfoEl.classList.toggle('empty', !country);
        countryInfoEl.dataset.country = country;
      }

      closeEditClientModal();
    } catch (err) {
      alert('保存失败，请重试');
      saveBtn.textContent = '💾 保存';
      saveBtn.disabled = false;
    }
  });

  // Esc 关闭
  const onKeyDown = (e) => {
    if (e.key === 'Escape') closeEditClientModal();
  };
  document.addEventListener('keydown', onKeyDown);

  // 自动聚焦第一个字段
  setTimeout(() => document.getElementById('modalEmail').focus(), 100);
}

// ===== 提醒日期相关 =====
function updateReminderDisplay() {
  if (!selectedCustomer || currentTab === 'notarget') {
    reminderRow.style.display = 'none';
    return;
  }
  reminderRow.style.display = 'flex';
  const phone = selectedCustomer.phone_number;
  const date = getReminderDate(phone);
  const time = getReminderTime(phone);
  const message = getReminderMessage(phone);
  if (date) {
    reminderDateText.textContent = '📅 ' + formatReminderAt(date, time) + (message ? ' | 💬 ' + message : '');
    reminderDateText.classList.remove('empty');
    clearReminderBtn.style.display = 'inline-block';
  } else {
    reminderDateText.textContent = '未设置';
    reminderDateText.classList.add('empty');
    clearReminderBtn.style.display = 'none';
  }
}

function showDatePickerModal() {
  if (!selectedCustomer) return;
  const phone = selectedCustomer.phone_number;
  const currentDate = getReminderDate(phone);
  const currentTime = getReminderTime(phone);
  const currentMessage = getReminderMessage(phone);
  // 用本地日期（toISOString 是 UTC，凌晨 0-8 点会算成昨天）
  const _now = new Date();
  const today = `${_now.getFullYear()}-${String(_now.getMonth() + 1).padStart(2, '0')}-${String(_now.getDate()).padStart(2, '0')}`;

  // 默认时间：已有则沿用；否则今天就用「当前时间 + 30 分钟」，其它日期默认 09:00
  const defaultTime = (() => {
    if (currentTime) return currentTime;
    const now = new Date();
    const useDate = currentDate || today;
    if (useDate === today) {
      now.setMinutes(now.getMinutes() + 30);
      now.setMinutes(Math.ceil(now.getMinutes() / 5) * 5, 0, 0);   // 取整到 5 分钟
      return `${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(2, '0')}`;
    }
    return '09:00';
  })();

  const existingOverlay = document.querySelector('.date-modal-overlay');
  if (existingOverlay) existingOverlay.remove();

  const overlay = document.createElement('div');
  overlay.className = 'date-modal-overlay';
  overlay.innerHTML = `
    <div class="date-modal">
      <h3>📅 设置提醒</h3>
      <div style="margin-bottom:8px;color:#64748b;font-size:0.8rem;">
        客户：${escapeHtml(getCustomerDisplayName(phone))}
      </div>
      <div style="margin-bottom:8px;">
        <label style="display:block;font-size:0.85rem;color:#475569;margin-bottom:4px;">⏰ 提醒时间（精确到分钟）</label>
        <div class="datetime-row">
          <input type="date" id="reminderDateInput" value="${currentDate || today}" min="${today}">
          <input type="time" id="reminderTimeInput" value="${defaultTime}" step="60">
        </div>
      </div>
      <div style="margin-bottom:12px;">
        <label style="display:block;font-size:0.85rem;color:#475569;margin-bottom:4px;">💬 提醒内容（可选）</label>
        <textarea id="reminderMessageInput"
            placeholder="例如：跟进合同签署、确认付款时间..."
            style="width:100%;min-height:60px;padding:10px;border:1px solid #e2e8f0;border-radius:10px;font-size:0.9rem;resize:vertical;font-family:inherit;outline:none;transition:all 0.2s;"
            onfocus="this.style.borderColor='#3b82f6';this.style.boxShadow='0 0 0 3px rgba(59,130,246,0.1)'"
            onblur="this.style.borderColor='#e2e8f0';this.style.boxShadow='none'"
        >${escapeHtml(currentMessage)}</textarea>
      </div>
      <div class="date-modal-actions">
        <button class="btn-cancel" id="datePickerCancel">取消</button>
        <button class="btn-save" id="datePickerSave">💾 保存</button>
      </div>
    </div>
  `;
  document.body.appendChild(overlay);

  // Phase 34.6：统一关闭入口 —— 任何关闭路径都必须同时移除 document 级 Esc 监听，
  // 否则反复打开提醒弹窗会不断累积 keydown 回调（并持有已移除的 overlay）。
  const closeDatePicker = () => {
    overlay.remove();
    if (onKeyDown) document.removeEventListener('keydown', onKeyDown);
  };
  let onKeyDown = (e) => { if (e.key === 'Escape') closeDatePicker(); };
  document.addEventListener('keydown', onKeyDown);

  document.getElementById('datePickerCancel').addEventListener('click', () => closeDatePicker());
  document.getElementById('datePickerSave').addEventListener('click', () => {
    const dateInput = document.getElementById('reminderDateInput');
    const timeInput = document.getElementById('reminderTimeInput');
    const messageInput = document.getElementById('reminderMessageInput');
    const newDate = dateInput.value;
    const newTime = (timeInput.value || '').trim();
    if (!newDate) {
      alert('请选择一个日期');
      return;
    }
    if (!newTime) {
      alert('请选择提醒的具体时间');
      return;
    }
    // 选到过去的时间会让提醒立刻变成"已到期"，先提醒一下
    const at = new Date(`${newDate}T${newTime}:00`);
    if (!isNaN(at.getTime()) && at.getTime() < Date.now()) {
      if (!confirm('这个时间已经过去了，提醒会立刻显示为「已到期」。确定要保存吗？')) return;
    }
    setReminder(phone, newDate, messageInput.value, newTime);
    closeDatePicker();
    updateReminderDisplay();
    updateNotificationBadge();
  });
  overlay.addEventListener('click', (e) => {
    if (e.target === overlay) closeDatePicker();
  });
}

// ===== 通知相关 =====
// 还没到时间的提醒（"待提醒"）—— 时间没到也要一直挂在通知列表里
function getPendingReminders() {
  const now = new Date();
  return getAllReminders().filter(r => {
    const at = reminderDateTime(r);
    // 时间解析不出来（老数据）也归到"待提醒"，否则这条提醒会彻底看不见
    return !at || at > now;
  });
}

function updateNotificationBadge() {
  // 铃铛看的是「提醒本身」：
  //   已到期 → 红色数字（必须处理，点开面板也不会消失）
  //   还没到 → 橙色数字（告诉你这个客户有提醒挂着）
  const dueReminders = getDueReminders();
  const pendingReminders = getPendingReminders();

  if (dueReminders.length > 0) {
    notificationBadge.textContent = dueReminders.length;
    notificationBadge.style.display = 'flex';
    notificationBadge.style.background = '#ef4444';
    notificationBtn.classList.add('has-alert');
    notificationBtn.title = `${dueReminders.length} 条提醒已到期`;
  } else if (pendingReminders.length > 0) {
    notificationBadge.textContent = pendingReminders.length;
    notificationBadge.style.display = 'flex';
    notificationBadge.style.background = '#f59e0b';
    notificationBtn.classList.remove('has-alert');
    notificationBtn.title = `${pendingReminders.length} 条提醒还没到时间`;
  } else {
    notificationBadge.style.display = 'none';
    notificationBtn.classList.remove('has-alert');
    notificationBtn.title = '系统提醒通知';
  }
}

function renderNotificationDropdown() {
  const dueReminders = getDueReminders();
  const pendingReminders = getPendingReminders();
  const total = dueReminders.length + pendingReminders.length;

  if (total === 0) {
    notificationDropdown.innerHTML = '<div class="notification-empty">✅ 暂无提醒通知</div>';
    return;
  }

  const buildItem = (r, isDue) => {
    const displayPhone = getCustomerDisplayName(r.phone);
    const isNew = isDue && !isReminderSeen(r);
    const when = formatReminderAt(r.date, r.time);
    const state = isDue
      ? `<span class="notification-item-date" style="margin-left:8px;color:#ef4444;">⏰ ${escapeHtml(when)} 已到期</span>`
      : `<span class="notification-item-date" style="margin-left:8px;color:#b45309;">⏰ ${escapeHtml(when)} 待提醒</span>`;
    return `<div class="notification-item${isNew ? ' notification-item-new' : ''}">
        <div style="flex:1;">
          <span class="notification-item-phone">📞 ${escapeHtml(displayPhone)}</span>
          ${isNew ? '<span style="font-size:0.65rem;background:#fef2f2;color:#ef4444;padding:1px 6px;border-radius:8px;margin-left:4px;">NEW</span>' : ''}
          ${state}
          ${r.message ? `<div style="font-size:0.8rem;color:#64748b;margin-top:2px;">${escapeHtml(r.message)}</div>` : ''}
        </div>
        <button class="notification-dismiss-btn" data-phone="${escapeHtml(r.phone)}" title="清除此提醒">✕</button>
      </div>`;
  };

  let html = `<div class="notification-dropdown-header">
      <span>🔔 提醒通知 (${total}条${dueReminders.length > 0 ? '，' + dueReminders.length + '条已到期' : ''})</span>
    </div>`;
  html += dueReminders.map(r => buildItem(r, true)).join('');
  html += pendingReminders.map(r => buildItem(r, false)).join('');
  notificationDropdown.innerHTML = html;

  notificationDropdown.querySelectorAll('.notification-dismiss-btn').forEach(btn => {
    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      const phone = btn.dataset.phone;
      clearReminderDate(phone);
      updateNotificationBadge();
      renderNotificationDropdown();
      if (selectedCustomer && selectedCustomer.phone_number === phone) {
        updateReminderDisplay();
      }
    });
  });
}

function toggleNotificationDropdown() {
  if (notificationDropdown.style.display === 'none') {
    // 先渲染（此时还能看到 NEW 标记），再看过的标记记下来
    renderNotificationDropdown();
    notificationDropdown.style.display = 'block';
    updateNotificationBadge();
    markAllDueAsSeen();   // 只去掉 NEW 标记：铃铛不会因为"点开过"而熄灭
  } else {
    notificationDropdown.style.display = 'none';
  }
}

// 提醒精确到分钟 → 每 30 秒自己检查一次，到点就把铃铛亮出来（不用等别的操作）
// Phase 33：登记到 AppTasks（隐藏页暂停、恢复补跑、防重入）。
// 画像刷新已收敛到下方 20s 的 profile-poll，避免 20s/60s 两处重复拉同一个接口。
let _reminderTick = 0;

function _reminderTickRun() {
  try {
    _reminderTick++;
    updateNotificationBadge();
    if (notificationDropdown.style.display === 'block') {
      renderNotificationDropdown();
    }
    // 当前客户身上的提醒文字也跟着刷新（跨过提醒时刻后能看到「已到期」）
    if (_reminderTick % 2 === 0 && selectedCustomer) updateReminderDisplay();
  } catch (_) { /* 静默 */ }
}

if (window.AppTasks) {
  AppTasks.register('reminder-tick', {
    intervalMs: 30000,
    pauseWhenHidden: true,
    catchUpOnVisible: true,
    run: _reminderTickRun
  });
} else {
  setInterval(_reminderTickRun, 30000);
}

// ===== 编辑客户信息按钮 =====
document.getElementById('btnEditClientInfo').addEventListener('click', () => {
  showEditClientInfoModal();
});


// ==================== AI 客户画像（成交前 Skill 产出）====================
const _PROFILE_LABELS = {
  negotiating: '正在商量的客户', silent: '毫无回应的客户',
  price_dissatisfied: '对价格不满的客户', considering: '正在考虑的客户',
  comparing_multiple: '要对比多个商家的客户', comparing: '多方比价的客户',
  high_end: '高端客户', acquaintance: '熟人客户',
  urgent_price: '急于问价格的客户', bargaining: '一直砍价的客户',
  budget_short: '预算不足的客户', no_trust: '建立不起信任的客户',
  late_payment: '成交后拖款的客户', grab_order: '抢单秘诀',
  burned_before: '被坑过不敢买的客户', ice_break: '破冰秘诀',
  close_push: '逼单秘诀', referred_elsewhere: '被介绍去别家的客户',
  upsell: '品类拓展', referral: '裂变转介绍',
};

// 手动改客户类型的下拉选项（AI 判错时用）
let _profileTypeList = null;   // [{key,name}] 从后端 /agents/profile_types 拉一次

function _profileTypeOptions(currentKey, currentName) {
  const esc = (typeof escapeHtml === 'function') ? escapeHtml : (x => x);
  let html = '';
  if (!currentKey) {
    html += `<option value="" selected>（还没有画像）</option>`;
  }
  if (_profileTypeList) {
    _profileTypeList.forEach(t => {
      const sel = (t.key === currentKey) ? ' selected' : '';
      html += `<option value="${esc(t.key)}"${sel}>${esc(t.name)}</option>`;
    });
  } else {
    // 清单还没拉到时，至少显示当前这一项
    html += `<option value="${esc(currentKey || '')}" selected>${esc(currentName || '读取中…')}</option>`;
  }
  html += `<option value="__auto__">↺ 交回 AI 自动判断</option>`;
  return html;
}

async function _ensureProfileTypeList() {
  if (_profileTypeList) return _profileTypeList;
  try {
    const base = (typeof BASE_URL !== 'undefined' && BASE_URL) ? BASE_URL : window.location.origin;
    const d = await (await apiFetch(`${base}/agents/profile_types`)).json();
    if (d && d.state === 'success') _profileTypeList = d.data;
  } catch (e) {
    console.warn('[画像] 取类型清单失败:', e);
  }
  return _profileTypeList;
}

/** 业务员手动指定客户类型（写 customer_profile，manual=1，AI 不再覆盖） */
async function _saveProfileType(phone, typeKey) {
  const base = (typeof BASE_URL !== 'undefined' && BASE_URL) ? BASE_URL : window.location.origin;
  const url = `${base}/agents/customer_profile?ChatID=${encodeURIComponent(phone)}`
    + `&recipient=${encodeURIComponent(RECIPIENT)}`
    + `&profile_type=${encodeURIComponent(typeKey)}&manual=true`;
  const d = await (await apiFetch(url, { method: 'POST' })).json();
  if (!d || d.status !== 'success') {
    throw new Error((d && d.message) || '保存失败');
  }
  return d;
}

/** 归还给 AI 自动判断（manual=0，类型留空不改） */
async function _resetProfileType(phone) {
  const base = (typeof BASE_URL !== 'undefined' && BASE_URL) ? BASE_URL : window.location.origin;
  const url = `${base}/agents/customer_profile?ChatID=${encodeURIComponent(phone)}`
    + `&recipient=${encodeURIComponent(RECIPIENT)}`
    + `&profile_type=&manual=false`;
  const d = await (await apiFetch(url, { method: 'POST' })).json();
  if (!d || d.status !== 'success') {
    throw new Error((d && d.message) || '恢复失败');
  }
  return d;
}

function _bindProfileTypeSelect(box, phone) {
  const sel = box.querySelector('[data-role="typeSelect"]');
  if (!sel) return;
  sel.addEventListener('mousedown', (e) => e.stopPropagation());
  sel.addEventListener('click', (e) => e.stopPropagation());
  sel.addEventListener('change', async (e) => {
    e.stopPropagation();
    const val = sel.value;
    const prev = sel.getAttribute('data-prev') || '';
    sel.disabled = true;
    try {
      if (val === '__auto__') {
        await _resetProfileType(phone);
      } else if (val) {
        await _saveProfileType(phone, val);
      }
      if (typeof showAiSwitchToast === 'function') {
        showAiSwitchToast(val === '__auto__' ? '已交回 AI 自动判断' : '已改为手动指定类型');
      }
    } catch (err) {
      alert('保存失败: ' + err.message);
      if (prev) sel.value = prev;
    } finally {
      sel.disabled = false;
      // 重新拉画像，文案/心法立刻跟着变
      if (typeof loadCustomerProfile === 'function') {
        await loadCustomerProfile(phone, { silent: true });
      }
    }
  });
}

// 画像面板展开状态（按手机号记，默认收起；重绘时不丢）
const _profileOpen = {};

/**
 * 把「AI 客户画像」识别出的类型带到右侧「AI 生成话术」面板：
 *   1. 高亮对应的客户类型标签（selectedCustomerType 同步）
 *   2. 画像类型 / 阶段 / 关注 / 风险 / 下一步任一变化，且右侧已有话术时，自动重新生成；
 *      首次加载、只刷新 updated_at 不触发
 */
function applyProfileTypeToScript(cn, phone, profileType, profile) {
  try {
    if (!cn || typeof CUSTOMER_TYPE_TAGS === 'undefined' || !Array.isArray(CUSTOMER_TYPE_TAGS)) return;
    if (CUSTOMER_TYPE_TAGS.indexOf(cn) < 0) return;                 // 品类拓展/裂变转介绍这类不在话术标签里
    if (typeof currentTab !== 'undefined' && currentTab === 'notarget') return;
    if (typeof selectedCustomer === 'undefined' || !selectedCustomer) return;
    if (selectedCustomer.phone_number !== phone) return;

    // 高亮标签 + 记住选择（这样点「生成AI话术」也会带上这个类型）
    const container = document.getElementById('customerTypeTags');
    if (container) {
      container.querySelectorAll('.customer-type-tag').forEach(t => {
        t.classList.toggle('active', t.textContent === cn);
      });
    }
    selectedCustomerType = cn;

    const p = profile || {};
    const cache = customerScriptCache[phone] || {};
    const previousProfileType = cache.profileType || '';
    const currentProfileType = profileType || cn;
    const sig = [
      currentProfileType,
      String(p.stage || ''),
      String(p.concern || ''),
      String(p.risk || ''),
      String(p.next_action || ''),
      String(p.confidence || '')
    ].join('|');
    const previousSig = cache.profileSig || '';
    const hasExistingScript = !!(aiGeneratedText && aiGeneratedText.trim()) ||
      !!(cache.aiText && String(cache.aiText).trim());

    cache.profileType = currentProfileType;
    cache.profileSig = sig;
    customerScriptCache[phone] = cache;
    ChatDB.saveScriptState(phone, cache).catch(err => {
      console.error('[画像] 保存客户类型失败:', err);
    });

    // 首次看到画像只记基线，不把它当“变化”触发一次生成
    if (!previousProfileType) return;

    const typeChanged = previousProfileType !== currentProfileType;
    const contentChanged = !!previousSig && previousSig !== sig;
    if (!typeChanged && (!contentChanged || !hasExistingScript)) return;

    if (typeof doGenerateAiScript === 'function') {
      doGenerateAiScript(null, null, cn, typeof RECIPIENT !== 'undefined' ? RECIPIENT : null);
    }
  } catch (e) {
    // 自动带入失败不能影响画像显示
  }
}

async function loadCustomerProfile(phone, opts) {
  const silent = !!(opts && opts.silent);   // 后台刷新：不显示"正在读取"，内容没变就不重绘
  const host = document.getElementById('chatHistoryPanel') || document.body;
  let box = document.getElementById('ai-profile-box');
  if (!box) {
    box = document.createElement('div');
    box.id = 'ai-profile-box';
    box.style.cssText = 'margin:10px 14px;padding:8px 12px;border:1px solid #dbeafe;'
      + 'border-radius:8px;background:#f8fbff;font-size:12.5px;line-height:1.7;color:#334155;';
    host.insertBefore(box, host.firstChild);
  }
  if (!silent) box.innerHTML = '<span style="color:#94a3b8;">🧠 正在读取 AI 客户画像…</span>';

  const emptyHtml = '<span style="color:#94a3b8;">🧠 AI 客户画像：（还没有，客户聊几句后自动生成）</span>';
  const render = (html, sig) => {
    if (silent && box.dataset.sig === sig) return;   // 没变化就别闪
    box.dataset.sig = sig;
    box.innerHTML = html;
    bindProfileToggle(box, phone);
  };

  try {
    const base = (typeof BASE_URL !== 'undefined' && BASE_URL) ? BASE_URL : window.location.origin;
    const r = await apiFetch(
      `${base}/agents/customer_profile?ChatID=${encodeURIComponent(phone)}`
      + `&recipient=${encodeURIComponent(RECIPIENT)}`);
    const d = await r.json();
    // 请求期间切换了客户 → 丢弃这次结果
    if (typeof selectedCustomer !== 'undefined' && selectedCustomer &&
        selectedCustomer.phone_number !== phone) return;
    if (d && d.status === 'error') {
      // 后端报错（例如缺 skill_customer.py）——直接显示原因，比"还没有画像"好排查
      render(`<span style="color:#dc2626;">🧠 AI 客户画像读取失败：${
        escapeHtml(String(d.message || '').slice(0, 120))}</span>`,
        'err:' + String(d.message || '').slice(0, 40));
      return;
    }
    if (!d || d.status !== 'success' || !d.data) {
      render(emptyHtml, 'empty');
      return;
    }
    const p = d.data;
    const cn = _PROFILE_LABELS[p.profile_type] || p.profile_type || '未分类';
    // 刷新画像只同步类型；只有持久化的画像类型确实改变才重生成话术
    applyProfileTypeToScript(cn, phone, p.profile_type, p);
    const conf = (Number(p.confidence || 0) * 100).toFixed(0);
    const color = conf >= 70 ? '#16a34a' : (conf >= 50 ? '#d97706' : '#dc2626');
    const open = _profileOpen[phone] === true;   // 默认收起
    // 公司背调里查到的「联系人在公司的职位」→ 显示在第一行
    // 值可能是 "采购经理（依据：LinkedIn 显示…）"，只取「（」之前的部分，太长再截断
    let titleShort = String(p.contact_title || '').trim();
    if (titleShort) {
      titleShort = titleShort.split(/[（(]/)[0].trim() || titleShort;
      if (titleShort.length > 20) titleShort = titleShort.slice(0, 20) + '…';
    }
    render(`
      <div class="ai-profile-head" data-role="head" title="点击展开 / 收起">
        <b style="color:#1e293b;">🧠 AI 客户画像</b>
        <span class="ai-profile-sub">${escapeHtml(cn)} · <span style="color:${color};">置信度 ${conf}%</span></span>
        <span class="ai-profile-caret" data-role="caret">${open ? '▾' : '▸'}</span>
      </div>
      ${titleShort ? `<div class="ai-profile-titleline" title="${escapeHtml(p.contact_title)}">职位：${escapeHtml(titleShort)}</div>` : ''}
      <div class="ai-profile-body" data-role="body" style="display:${open ? 'block' : 'none'};">
        <div class="ai-profile-type-row" onclick="event.stopPropagation();">
          <b>类型：</b>
          <select class="ai-profile-type-select" data-role="typeSelect" title="AI 判错时可以手动改，改完就按这个类型的话术走">
            ${_profileTypeOptions(p.profile_type, cn)}
          </select>
          ${p.manual ? '<span class="ai-profile-manual-tag" title="业务员手动指定，AI 不再覆盖">手动</span>' : ''}
        </div>
        ${p.stage ? `<div><b>阶段：</b>${escapeHtml(p.stage)}</div>` : ''}
        ${p.concern ? `<div><b>关注：</b>${escapeHtml(p.concern)}</div>` : ''}
        ${p.risk ? `<div><b>风险：</b>${escapeHtml(p.risk)}</div>` : ''}
        ${p.next_action ? `<div><b>下一步：</b>${escapeHtml(p.next_action)}</div>` : ''}
        ${p.reason ? `<div style="color:#64748b;font-size:11.5px;margin-top:3px;">依据：${escapeHtml(p.reason)}</div>` : ''}
        <div style="color:#94a3b8;font-size:11px;margin-top:3px;">
          ${p.manual ? '（业务员手动指定）' : '自动分析'} ·
          更新于 ${escapeHtml(String(p.updated_at || '').slice(0, 16))}
        </div>
        <div id="profileConfirmHost" class="profile-confirm-host"></div>
      </div>
    `, `${p.profile_type}|${p.confidence}|${p.updated_at}|${titleShort}`);
    // 画像重绘后把「确认画像正确」按钮补上（跟踪反馈 AI 的前置条件）
    if (typeof renderProfileConfirmBtn === 'function') renderProfileConfirmBtn();
    // 绑定「手动改客户类型」下拉
    _bindProfileTypeSelect(box, phone);
    // 第一次用时把 20 类清单拉下来，拉完重绘一次让下拉有全部选项
    if (!_profileTypeList) {
      _ensureProfileTypeList().then(() => {
        if (box.isConnected && box.querySelector('[data-role="typeSelect"]')) {
          loadCustomerProfile(phone, { silent: true });
        }
      });
    }
  } catch (e) {
    if (!silent) box.innerHTML = '<span style="color:#94a3b8;">🧠 AI 客户画像：读取失败</span>';
  }
}

/** 点标题栏展开 / 收起画像详情 */
function bindProfileToggle(box, phone) {
  const head = box.querySelector('[data-role="head"]');
  const body = box.querySelector('[data-role="body"]');
  const caret = box.querySelector('[data-role="caret"]');
  if (!head || !body) return;
  head.addEventListener('click', () => {
    const open = !(_profileOpen[phone] === true);
    _profileOpen[phone] = open;
    body.style.display = open ? 'block' : 'none';
    if (caret) caret.textContent = open ? '▾' : '▸';
  });
}

// 画像是在 AI 回复之后由后台异步生成的，面板必须自己刷新，
// 否则要重新点一次客户才看得到（以前就是这个症状）。
// Phase 33：唯一画像轮询，登记到 AppTasks；隐藏页暂停、恢复补跑。
function _profilePollRun() {
  try {
    if (typeof selectedCustomer === 'undefined' || !selectedCustomer) return;
    const box = document.getElementById('ai-profile-box');
    if (!box || !box.isConnected) return;
    return loadCustomerProfile(selectedCustomer.phone_number, { silent: true });
  } catch (_) { /* 静默 */ }
}

if (window.AppTasks) {
  AppTasks.register('profile-poll', {
    intervalMs: 20000,
    pauseWhenHidden: true,
    catchUpOnVisible: true,
    run: _profilePollRun
  });
} else {
  setInterval(_profilePollRun, 20000);
}


// ==================== 项目详情中文版 ====================
async function loadProjectInfoCn(phone, el) {
  if (!el || !phone) return;
  try {
    // 同源部署：CRM 和 /agents/* 都在 6003 上，直接用当前站点 origin
    var base = window.location.origin;
    if (typeof BASE_URL !== 'undefined' && BASE_URL) {
      base = BASE_URL;
    } else if (typeof API !== 'undefined' && API && API.indexOf('/agents/sales') >= 0) {
      base = API.replace('/agents/sales', '');
    }
    var url = base + '/agents/project_info_cn?ChatID=' + encodeURIComponent(phone);
    var r = await apiFetch(url);
    var d = await r.json();
    if (!d || d.status !== 'success' || !d.data) {
      console.warn('[cn] no translation', d);
      return;
    }
    if (el.dataset.phone && el.dataset.phone !== phone) return;
    var txt = String(d.data);
    if (typeof prettyInfoText === 'function') {
      try { txt = prettyInfoText(txt); } catch (e2) { }
    }
    el.textContent = txt;
    console.log('[cn] project info switched to Chinese');
  } catch (e) {
    console.warn('[cn] fetch failed', e);
  }
}

/**
 * 详情页显示负责业务员（只读）。
 * 多负责人时显示"共享"，不挑一个显示；查不到显示"未知"，不显示别人的名字。
 */
async function renderOwner(phone) {
  const el = document.getElementById('selectedOwnerDisplay');
  if (!el) return;
  if (!phone) { el.textContent = '---'; return; }
  el.textContent = '查询中…';
  try {
    const r = await apiFetch(`${BASE_URL}/follower/owner?phone=${encodeURIComponent(phone)}`);
    const d = await r.json();
    if (!d || d.state !== 'success') { el.textContent = '未知'; return; }
    if (Array.isArray(d.recipients) && d.recipients.length > 1) {
      el.textContent = '共享：' + d.recipients.join(' / ');
    } else if (d.recipient) {
      el.textContent = d.recipient;
    } else {
      el.textContent = '未分配';
    }
    const t = d.takeover || (d.takeovers && d.takeovers[RECIPIENT]);
    if (t) {
      el.textContent += '（人工接管中）';
      el.title = '接管人：' + (t.by || '') +
        (t.at ? '｜时间：' + t.at : '') +
        (t.reason ? '｜原因：' + t.reason : '');
    }
  } catch (e) {
    el.textContent = '未知';
  }
}
