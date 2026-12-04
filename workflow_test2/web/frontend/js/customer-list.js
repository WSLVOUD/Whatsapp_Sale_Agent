// ===== 客户列表渲染、拖拽排序、搜索、标签筛选 =====

// 当前筛选状态
let currentFollowStatusFilter = 'all';
let currentStarRatingFilter = 'all';
let searchQuery = '';
let tagDropdown = null;

// 全局客户缓存：按 state 存储最近一次加载的客户列表，供全局搜索使用
const globalCustomersCache = {};  // { 0: [customers], 1: [...], 2: [...], 3: [...], 5: [...], 6: [...] }

/**
 * 从全局缓存中合并所有 state 的客户（去重），用于全局搜索
 */
function getGlobalCustomers() {
  const seen = new Set();
  const all = [];
  [0, 1, 2, 3, 4, 5, 6].forEach(state => {
    const list = globalCustomersCache[state];
    if (Array.isArray(list)) {
      list.forEach(c => {
        if (!seen.has(c.phone_number)) {
          seen.add(c.phone_number);
          all.push(c);
        }
      });
    }
  });
  return all;
}

// 拖拽相关变量
let draggedItem = null;
let draggedPhone = null;

/**
 * 初始化筛选下拉框选项
 */
function initFilterDropdowns() {
  const followFilter = document.getElementById('followStatusFilter');
  const starFilter = document.getElementById('starRatingFilter');

  if (followFilter) {
    // 清空并重建选项
    followFilter.innerHTML = '<option value="all">📋 跟进状态: 全部</option>';
    FOLLOW_STATUS_OPTIONS.forEach(opt => {
      followFilter.innerHTML += `<option value="${opt}">📌 ${opt}</option>`;
    });
  }
  if (starFilter) {
    starFilter.innerHTML = '<option value="all">⭐ 客户星级: 全部</option>';
    STAR_RATING_OPTIONS.forEach(opt => {
      starFilter.innerHTML += `<option value="${opt}">⭐ ${opt}</option>`;
    });
  }
}

/**
 * 根据搜索关键词筛选
 */
function filterCustomersBySearch(customers) {
  const query = searchQuery.trim().toLowerCase();
  if (!query) return customers;
  return customers.filter(customer => {
    const phone = formatPhoneForDisplay(customer.phone_number);
    if (phone.includes(query)) return true;
    const alias = getCustomerAlias(customer.phone_number).toLowerCase();
    if (alias.includes(query)) return true;
    // 搜索服务端持久化的 pushname
    if (customer.pushname && customer.pushname.toLowerCase().includes(query)) return true;
    const remarks = (customer.remarks || '').toLowerCase();
    return remarks.includes(query);
  });
}

/**
 * 根据跟进状态筛选
 */
function filterCustomersByStatus(customers, status) {
  if (status === 'all') return customers;
  return customers.filter(customer => getFollowStatus(customer.phone_number) === status);
}

/**
 * 根据星级筛选
 */
function filterCustomersByStar(customers, star) {
  if (star === 'all') return customers;
  return customers.filter(customer => getStarRating(customer.phone_number) === star);
}

/**
 * 创建标签下拉菜单
 */
function createStatusDropdown(phone, triggerElement, options, currentValue, setterFn) {
  // 移除已有的下拉菜单
  if (tagDropdown) {
    tagDropdown.remove();
    tagDropdown = null;
  }

  const dropdown = document.createElement('div');
  dropdown.className = 'tag-dropdown show';

  options.forEach(opt => {
    const item = document.createElement('div');
    item.className = 'tag-dropdown-item';
    if (opt === currentValue) {
      item.style.fontWeight = '600';
      item.style.color = '#3b82f6';
      item.textContent = `✓ ${opt}`;
    } else {
      item.textContent = opt;
    }
    item.addEventListener('click', async (e) => {
      e.stopPropagation();
      const newVal = opt === currentValue ? '' : opt;
      await setterFn(phone, newVal);
      dropdown.remove();
      tagDropdown = null;
      renderCustomerList();
    });
    dropdown.appendChild(item);
  });

  // 添加清除选项
  if (currentValue) {
    const clearItem = document.createElement('div');
    clearItem.className = 'tag-dropdown-item';
    clearItem.style.color = '#ef4444';
    clearItem.textContent = '✕ 清除';
    clearItem.addEventListener('click', async (e) => {
      e.stopPropagation();
      await setterFn(phone, '');
      dropdown.remove();
      tagDropdown = null;
      renderCustomerList();
    });
    dropdown.appendChild(clearItem);
  }

  // 定位下拉菜单（视口适配：下方空间不足时向上弹出，超出底部/右边界时自动贴边）
  const rect = triggerElement.getBoundingClientRect();
  dropdown.style.position = 'fixed';
  dropdown.style.visibility = 'hidden';
  dropdown.style.left = `${rect.left}px`;
  dropdown.style.top = `${rect.bottom + 2}px`;

  document.body.appendChild(dropdown);
  tagDropdown = dropdown;

  // 测量实际尺寸，进行视口适配
  const ddRect = dropdown.getBoundingClientRect();
  const spaceBelow = window.innerHeight - rect.bottom;
  const spaceAbove = rect.top;

  // 下方空间不足且上方有足够空间 → 向上弹出
  let top = rect.bottom + 2;
  if (spaceBelow < ddRect.height + 2 && spaceAbove > ddRect.height + 2) {
    top = rect.top - ddRect.height - 2;
  }
  // 仍超出底部边界 → 贴住底部，保证面板完整可见（内部可滚动）
  if (top + ddRect.height > window.innerHeight - 4) {
    top = Math.max(4, window.innerHeight - ddRect.height - 4);
  }
  dropdown.style.top = `${top}px`;

  // 超出右边界 → 左移贴边
  if (ddRect.right > window.innerWidth - 4) {
    dropdown.style.left = `${Math.max(4, window.innerWidth - ddRect.width - 4)}px`;
  }
  dropdown.style.visibility = 'visible';

  // 点击其他地方关闭
  const closeDropdown = (e) => {
    if (!dropdown.contains(e.target) && e.target !== triggerElement) {
      dropdown.remove();
      tagDropdown = null;
      document.removeEventListener('click', closeDropdown);
    }
  };
  setTimeout(() => {
    document.addEventListener('click', closeDropdown);
  }, 0);
}

/**
 * 渲染客户列表
 */
function renderCustomerList() {
  const customerListDiv = document.getElementById('customerList');
  customerListDiv.innerHTML = '';

  const isGlobalSearch = !!searchQuery.trim();

  // ===== 全局搜索模式：替换数据来源为全 state 合并结果 =====
  if (isGlobalSearch) {
    const allCustomers = getGlobalCustomers();
    const filtered = filterCustomersBySearch(allCustomers);

    if (!filtered.length) {
      customerListDiv.innerHTML = `<div style="padding:20px;color:#94a3b8;text-align:center;">未找到匹配 "${searchQuery.trim()}" 的客户</div>`;
      const label = document.getElementById('currentStateLabel');
      if (label) label.textContent = '🔍 全局搜索';
      return;
    }

    // 更新标题，替换 customers 数组，跳过状态/星级筛选，走正常渲染
    const label = document.getElementById('currentStateLabel');
    if (label) label.textContent = `🔍 搜索 (${filtered.length})`;

    // 用搜索结果冒充当前 customers，让正常渲染流程处理 UI
    const originalCustomers = customers;
    const originalFollowFilter = currentFollowStatusFilter;
    const originalStarFilter = currentStarRatingFilter;
    customers = filtered;
    currentFollowStatusFilter = 'all';
    currentStarRatingFilter = 'all';

    // 正常渲染
    renderCustomerListInternal(customerListDiv, true);

    // 恢复
    customers = originalCustomers;
    currentFollowStatusFilter = originalFollowFilter;
    currentStarRatingFilter = originalStarFilter;
    return;
  }

  // ===== 正常模式 =====
  const label = document.getElementById('currentStateLabel');
  if (label) label.textContent = `状态${currentState} ${STATE_LABELS[currentState]}`;
  renderCustomerListInternal(customerListDiv, false);
}

/**
 * 实际的客户列表渲染（正常 + 搜索共用）
 * @param {HTMLElement} container - 客户列表容器
 * @param {boolean} isGlobalSearch - 是否全局搜索模式
 */
function renderCustomerListInternal(container, isGlobalSearch) {
  // 老版本的本地置顶 → 补写进数据库（只跑一次，不阻塞渲染）
  if (typeof migrateLocalPinsToDb === 'function') {
    setTimeout(function () { migrateLocalPinsToDb(); }, 300);
  }


  // 获取保存的排序顺序
  const orderKey = `order_${currentState}`;
  const savedOrder = JSON.parse(localStorage.getItem(orderKey) || '[]');

  let sortedCustomers = [...customers];

  const orderMap = savedOrder.length > 0
    ? new Map(savedOrder.map((phone, index) => [phone, index]))
    : null;

  // 排序：最后聊天时间最近的排最上面 → 重点客户 → 未读 → 拖拽顺序
  const _ts = (c) => {
    const v = c && c.last_msg_time;
    if (!v) return 0;
    const t = new Date(String(v).replace(' ', 'T')).getTime();
    return isNaN(t) ? 0 : t;
  };
  sortedCustomers.sort((a, b) => {
    // 1) 置顶的永远排最上面（置顶状态存数据库，所有人看到一致）
    const importantA = isImportantCustomer(a.phone_number) ? 1 : 0;
    const importantB = isImportantCustomer(b.phone_number) ? 1 : 0;
    if (importantA !== importantB) return importantB - importantA;

    // 2) 其余按最后聊天时间倒序（最近的在上）
    const ta = _ts(a), tb = _ts(b);
    if (ta !== tb) return tb - ta;

    // 3) 最后聊天时间相同，再有未读的优先
    const unreadA = unreadMessages[a.phone_number] || 0;
    const unreadB = unreadMessages[b.phone_number] || 0;
    if (unreadA > 0 && unreadB === 0) return -1;
    if (unreadB > 0 && unreadA === 0) return 1;

    if (orderMap) {
      const idxA = orderMap.has(a.phone_number) ? orderMap.get(a.phone_number) : 9999;
      const idxB = orderMap.has(b.phone_number) ? orderMap.get(b.phone_number) : 9999;
      return idxA - idxB;
    }
    return 0;
  });

  // 应用筛选
  let filteredCustomers = filterCustomersByStatus(sortedCustomers, currentFollowStatusFilter);
  filteredCustomers = filterCustomersByStar(filteredCustomers, currentStarRatingFilter);

  if (!filteredCustomers.length) {
    container.innerHTML = '<div style="padding:20px;color:#94a3b8;text-align:center;">暂无匹配客户</div>';
    return;
  }

  // 渲染每个客户项
  filteredCustomers.forEach(customer => {
    const phone = customer.phone_number;
    const remarks = customer.remarks || '';
    const followStatus = getFollowStatus(phone);
    const starRating = getStarRating(phone);
    // 负责业务员：列表必须能直接看到，不能只靠"当前登录是谁"去猜
    const owner = customer.recipient || '';

    const div = document.createElement('div');
    div.className = 'customer-item';
    div.draggable = true;
    div.dataset.phone = phone;

    const important = isImportantCustomer(phone);
    if (selectedCustomer && selectedCustomer.phone_number === phone) {
      div.classList.add('selected');
    }
    if (important) {
      div.classList.add('important');
    }

    const unreadCount = unreadMessages[phone] || 0;
    // AI 提醒数量（这个客户有多少条需要人工回答）
    const aiAlertCount = (window.AIAlerts && window.AIAlerts.countFor)
      ? window.AIAlerts.countFor(phone)
      : 0;
    const alias = getCustomerAlias(phone);
    const displayText = alias || getCustomerDisplayName(phone);

    // 最后一次聊天时间（后端 get_customer_by_sales 返回 last_msg_time）
    // 今天的只显示 时:分，昨天显示「昨天 时:分」，更早显示「月-日」
    let lastMsgText = '';
    let lastMsgFull = '';
    if (customer.last_msg_time) {
      const _d = new Date(String(customer.last_msg_time).replace(' ', 'T'));
      if (!isNaN(_d.getTime())) {
        const _p2 = (n) => String(n).padStart(2, '0');
        const _now = new Date();
        const _hm = `${_p2(_d.getHours())}:${_p2(_d.getMinutes())}`;
        const _sameDay = _d.toDateString() === _now.toDateString();
        const _yest = new Date(_now.getTime() - 86400000).toDateString() === _d.toDateString();
        if (_sameDay) lastMsgText = _hm;
        else if (_yest) lastMsgText = '昨天 ' + _hm;
        else lastMsgText = `${_d.getMonth() + 1}-${_p2(_d.getDate())}`;
        lastMsgFull = `${_d.getFullYear()}-${_p2(_d.getMonth() + 1)}-${_p2(_d.getDate())} ${_hm}`;
      }
    }
    // 卡片上的 AI 徽标，按「当前这个客户由哪个 AI 接管」来显示：
    //   暂停            → AI 停
    //   跟踪反馈 AI 开   → 跟踪反馈
    //   成交后（售后）   → 成交后AI
    //   其余（报价前）   → AI 开
    // 后端需要返回 ai_state / followup_state / agent_mode / state_follow
    let aiClass = 'is-unknown';
    let aiLabel = 'AI ?';
    let aiTip = 'AI 状态未知（后端没返回 ai_state，检查 6003 是否已更新并重启）';
    // 刚点过「暂停AI / 接入AI」时，本地先认这个值（服务端落库有 1~3 秒延迟，
    // 否则卡片会被列表接口返回的旧值改回去，必须刷新页面才对）
    const _ovr = (window.__aiOverride && window.__aiOverride.get)
      ? window.__aiOverride.get(phone) : null;
    if (_ovr && Date.now() - _ovr.t < 60000) {
      customer.ai_state = _ovr.v;
    }
    if (customer.ai_state !== undefined && customer.ai_state !== null && customer.ai_state !== '') {
      const _mode = String(customer.agent_mode || 'auto');
      const _isActivation = _mode === 'activation';
      const _followupOn = !_isActivation &&
        (Number(customer.followup_state || 0) === 1 || _mode === 'followup');
      const _isPostDeal = _mode === 'post_deal' || Number(customer.state_follow || 0) === 3;
      const _isTuring = _mode === 'turing';

      if (Number(customer.ai_state) === 0) {
        aiClass = 'is-off';
        aiLabel = 'AI 停';
        aiTip = 'AI 已暂停：这个客户目前由业务员手动回复';
      } else if (_isActivation) {
        aiClass = 'is-activation';
        aiLabel = '激活客户AI';
        aiTip = '激活客户 AI 已开启：正在按跟踪反馈机制跟进这个客户';
      } else if (_followupOn) {
        aiClass = 'is-followup';
        aiLabel = '跟踪反馈AI';
        aiTip = '跟踪反馈 AI 已开启：正在按客户类型的话术跟进这个客户';
      } else if (_isPostDeal) {
        aiClass = 'is-postdeal';
        aiLabel = '成交后AI';
        aiTip = '成交后 AI 已开启：正在做品类拓展和售后跟进';
      } else if (_isTuring || _mode === 'auto') {
        aiClass = 'is-on';
        aiLabel = 'AI 开';
        aiTip = '报价前 AI 已开启：正在自动回复这个客户';
      } else {
        aiClass = 'is-on';
        aiLabel = 'AI 开';
        aiTip = 'AI 已接入：正在自动回复这个客户';
      }
    }

    // Phase 33：这张卡片的数据全部来自服务端/客户（pushname、follow_lable、
    // recipient 等），必须转义后再拼 HTML，否则客户可以改昵称实现零点击 XSS。
    const _esc = (typeof escapeHtml === 'function')
      ? escapeHtml
      : (x) => String(x === null || x === undefined ? '' : x);
    const _phone = _esc(phone);

    div.innerHTML = `
      <div class="customer-phone-row">
        <span class="drag-handle" title="拖动排序">⋮⋮</span>
        <span class="phone-icon">📞</span>
        <span class="customer-name ${alias ? 'is-alias' : ''}"
            contenteditable="true"
            data-phone="${_phone}"
            title="点击编辑客户名称">${_esc(displayText)}</span>
        <span class="ai-state-badge ${_esc(aiClass)}"
              data-ai-badge="${_phone}"
              title="${_esc(aiTip)}">${_esc(aiLabel)}</span>
        ${aiAlertCount > 0 ? `<span class="ai-alert-dot" data-ai-alert-phone="${_phone}" title="${_esc(aiAlertCount)} 条 AI 提醒需要处理（与未读消息无关）">AI ${aiAlertCount > 99 ? '99+' : _esc(aiAlertCount)}</span>` : ''}
        ${unreadCount > 0 ? `<span class="unread-badge" title="${_esc(unreadCount)} 条未读消息（点开这个客户就清零）">${unreadCount > 99 ? '99+' : _esc(unreadCount)}</span>` : ''}
        ${remarks ? '<span class="note-indicator">📝</span>' : ''}
      </div>
      <div class="customer-tags">
        <span class="status-badge-tag ${followStatus ? '' : 'status-empty'}" data-phone="${_phone}" data-type="status">${followStatus ? '📌 ' + _esc(followStatus) : '📌 +'}</span>
        <span class="star-badge-tag ${starRating ? '' : 'star-empty'}" data-phone="${_phone}" data-type="star">${starRating ? '⭐ ' + _esc(starRating) : '⭐ +'}</span>
        ${owner ? `<span class="owner-tag" title="负责业务员">👤 ${_esc(owner)}</span>` : ''}
        ${lastMsgText ? `<span class="last-msg-time" title="最后一次聊天时间：${_esc(lastMsgFull)}">🕒 ${_esc(lastMsgText)}</span>` : ''}
        <span class="important-toggle" data-phone="${_phone}" title="${important ? '取消置顶' : '置顶客户'}">${important ? '💗' : '🤍'}</span>
      </div>
      <div class="customer-note"
          contenteditable="true"
          data-phone="${_phone}"
          placeholder="添加备注..."></div>
    `;

    // 设置备注内容
    const noteDiv = div.querySelector('.customer-note');
    if (noteDiv) {
      noteDiv.textContent = remarks || '';
      noteDiv.style.whiteSpace = 'pre-wrap';
      noteDiv.style.wordBreak = 'break-word';
      noteDiv.style.lineHeight = '1.4';
    }

    // 点 AI 提醒红点 → 打开该客户的提醒窗口
    const alertDot = div.querySelector('.ai-alert-dot');
    if (alertDot) {
      alertDot.addEventListener('click', (e) => {
        e.stopPropagation();
        e.preventDefault();
        if (window.AIAlerts && window.AIAlerts.openFor) window.AIAlerts.openFor(phone);
      });
      alertDot.addEventListener('mousedown', (e) => e.stopPropagation());
    }

    // 客户名称编辑事件（防误触：未修改/误清空时恢复原文，按 Enter 才确认删除）
    const nameSpan = div.querySelector('.customer-name');
    if (nameSpan) {
      const EMOJI_RE = /[\u{1F600}-\u{1F64F}\u{1F300}-\u{1F5FF}\u{1F680}-\u{1F6FF}\u{2600}-\u{26FF}\u{2700}-\u{27BF}]/gu;
      let origNameText = '';
      let nameSubmitted = false; // Enter 主动提交标记

      nameSpan.addEventListener('click', (e) => e.stopPropagation());
      nameSpan.addEventListener('focus', () => {
        origNameText = nameSpan.textContent || '';
        nameSubmitted = false;
      });
      nameSpan.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') {
          e.preventDefault();
          nameSubmitted = true;
          nameSpan.blur();
        }
      });
      nameSpan.addEventListener('blur', async () => {
        const rawText = nameSpan.textContent || '';
        const cleanText = rawText.replace(EMOJI_RE, '').trim();
        const origClean = origNameText.replace(EMOJI_RE, '').trim();
        const isExplicit = nameSubmitted;
        nameSubmitted = false;

        // 文本未修改（误触 blur）→ 恢复原文，不调用任何 API
        if (cleanText === origClean) {
          nameSpan.textContent = origNameText;
          return;
        }

        // 文本被清空：按 Enter 是主动删除名称；误触清空则恢复原文
        if (!cleanText) {
          if (isExplicit) {
            try {
              await updatePushname(phone, '');
              const cust = customers.find(c => c.phone_number === phone);
              if (cust) cust.pushname = null;
              localStorage.removeItem(`alias_${phone}`);
            } catch (err) {
              alert('更新客户姓名失败: ' + err.message);
            }
          } else {
            nameSpan.textContent = origNameText;
            return;
          }
        } else {
          // 修改了名称 → 保存
          try {
            await updatePushname(phone, cleanText);
            // 更新本地 customers 数组，立即反映到 UI
            const cust = customers.find(c => c.phone_number === phone);
            if (cust) cust.pushname = cleanText;
            // 清除旧的 localStorage 别名，迁移到服务端持久化
            localStorage.removeItem(`alias_${phone}`);
          } catch (err) {
            alert('更新客户姓名失败: ' + err.message);
          }
        }
        renderCustomerList();
      });
    }

    // 点击客户行（排除特定区域）
    div.addEventListener('click', async (e) => {
      if (e.target.closest('.customer-note') ||
          e.target.closest('.customer-name') ||
          e.target.closest('.drag-handle') ||
          e.target.closest('.status-badge-tag') ||
          e.target.closest('.star-badge-tag') ||
          e.target.closest('.important-toggle')) {
        return;
      }
      // 全局搜索模式下：点击结果自动跳转到对应 tab
      if (isGlobalSearch) {
        const targetState = phoneStateMap[phone];
        if (targetState !== undefined && targetState !== currentState) {
          const targetTab = Object.keys(STATE_MAP).find(k => STATE_MAP[k] === targetState);
          if (targetTab) {
            await switchTab(targetTab);
          }
        }
      }
      selectCustomer(customer, phone);
    });

    // 跟进状态标签
    const statusBadgeEl = div.querySelector('.status-badge-tag');
    if (statusBadgeEl) {
      statusBadgeEl.addEventListener('click', (e) => {
        e.stopPropagation();
        createStatusDropdown(phone, statusBadgeEl, FOLLOW_STATUS_OPTIONS, followStatus, setFollowStatus);
      });
    }

    // 星级标签
    const starBadgeEl = div.querySelector('.star-badge-tag');
    if (starBadgeEl) {
      starBadgeEl.addEventListener('click', (e) => {
        e.stopPropagation();
        createStatusDropdown(phone, starBadgeEl, STAR_RATING_OPTIONS, starRating, setStarRating);
      });
    }

    // 重点客户切换
    const importantToggle = div.querySelector('.important-toggle');
    if (importantToggle) {
      importantToggle.addEventListener('click', async (e) => {
        e.stopPropagation();
        await toggleImportantCustomer(phone);   // 写数据库，跨设备同步
        renderCustomerList();
      });
    }

    // 备注编辑事件
    if (noteDiv) {
      noteDiv.addEventListener('click', (e) => e.stopPropagation());
      noteDiv.addEventListener('input', () => {
        const newNote = noteDiv.textContent || '';

        const indicator = div.querySelector('.note-indicator');
        if (newNote && newNote.trim() && !indicator) {
          const phoneRow = div.querySelector('.customer-phone-row');
          const span = document.createElement('span');
          span.className = 'note-indicator';
          span.textContent = '📝';
          phoneRow.appendChild(span);
        } else if ((!newNote || !newNote.trim()) && indicator) {
          indicator.remove();
        }
      });
      noteDiv.addEventListener('blur', async () => {
        const currentNote = noteDiv.textContent || '';
        if (!currentNote.trim()) {
          noteDiv.textContent = '';
          await setCustomerRemarks(phone, '');
          const indicator = div.querySelector('.note-indicator');
          if (indicator) indicator.remove();
        } else {
          await setCustomerRemarks(phone, currentNote);
        }
      });
      noteDiv.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') {
          e.preventDefault();
          const selection = window.getSelection();
          const range = selection.getRangeAt(0);
          const br = document.createTextNode('\n');
          range.deleteContents();
          range.insertNode(br);
          range.setStartAfter(br);
          range.setEndAfter(br);
          selection.removeAllRanges();
          selection.addRange(range);
          const inputEvent = new Event('input', { bubbles: true });
          noteDiv.dispatchEvent(inputEvent);
        }
      });
    }

    // 拖拽事件
    div.addEventListener('dragstart', handleDragStart);
    div.addEventListener('dragover', handleDragOver);
    div.addEventListener('dragleave', handleDragLeave);
    div.addEventListener('drop', handleDrop);
    div.addEventListener('dragend', handleDragEnd);

    container.appendChild(div);
  });

  // 列表接口没带 ai_state 时（后端尚未更新），逐个补查一次，保证颜色能区分
  hydrateAiBadges(container);
}


/* ==================== AI 标识补查 ====================
 * 正常情况下列表接口已经带上 ai_state，这里什么都不用做。
 * 只有当后端还没更新、ai_state 缺失时，才退回用 /follower/ai_state 逐个查，
 * 结果缓存 5 分钟，避免来回请求。
 */
const _AI_STATE_CACHE = new Map();     // phone -> { v: 0|1, t: 时间戳 }
const AI_STATE_TTL = 5 * 60 * 1000;
// 让 ai-switch.js 在暂停/接入后也能同步这个缓存
try { window.__aiStateCache = _AI_STATE_CACHE; } catch (e) { /* ignore */ }

function _paintAiBadge(el, on) {
  if (!el) return;
  // 跟踪反馈 / 售后 / 激活客户 的徽标由列表数据（agent_mode）决定，
  // 不能被「AI 开/停」轮询覆盖。
  if (el.classList.contains('is-followup')
      || el.classList.contains('is-postdeal')
      || el.classList.contains('is-activation')) return;
  el.classList.remove('is-on', 'is-off', 'is-unknown');
  if (on) {
    el.classList.add('is-on');
    el.textContent = 'AI 开';
    el.title = 'AI 已接入：正在自动回复这个客户';
  } else {
    el.classList.add('is-off');
    el.textContent = 'AI 停';
    el.title = 'AI 已暂停：这个客户目前由业务员手动回复';
  }
}

function hydrateAiBadges(container) {
  const badges = container.querySelectorAll('.ai-state-badge.is-unknown[data-ai-badge]');
  if (!badges.length) return;

  const todo = [];
  badges.forEach(el => {
    const phone = el.getAttribute('data-ai-badge');
    if (!phone) return;
    const cached = _AI_STATE_CACHE.get(phone);
    if (cached && Date.now() - cached.t < AI_STATE_TTL) {
      _paintAiBadge(el, cached.v === 1);
    } else {
      todo.push(phone);
    }
  });
  if (!todo.length) return;

  // 并发 4，避免一次打太多请求
  let idx = 0;
  const worker = async () => {
    while (idx < todo.length) {
      const phone = todo[idx++];
      try {
        const resp = await apiFetch(
          `${BASE_URL}/follower/ai_state?phone=${encodeURIComponent(phone)}`
          + `&recipient=${encodeURIComponent(RECIPIENT)}`);
        const data = await resp.json();
        if (data && data.state === 'success' && data.ai_state !== undefined && data.ai_state !== null) {
          const v = Number(data.ai_state) === 1 ? 1 : 0;
          _AI_STATE_CACHE.set(phone, { v, t: Date.now() });
          container.querySelectorAll(`.ai-state-badge[data-ai-badge="${phone}"]`)
            .forEach(el => _paintAiBadge(el, v === 1));
        }
      } catch (e) {
        /* 单个失败不影响其它 */
      }
    }
  };
  for (let i = 0; i < Math.min(4, todo.length); i++) worker();
}

/**
 * 选择客户
 */
async function selectCustomer(customer, phone) {
  // 切换前：保存当前客户的脚本状态到缓存
  if (selectedCustomer && selectedCustomer.phone_number !== phone) {
    saveCurrentScriptState();
  }

  selectedCustomer = customer;

  // 切换客户 → 翻译语言下拉框跟着切到「这个客户上次用的语言」
  try {
    if (typeof syncTranslateLangSelect === 'function') syncTranslateLangSelect();
  } catch (e) { /* ignore */ }

  // 切换客户时清掉上一条引用（否则引用条会留在别的客户窗口里）
  try {
    if (typeof clearChatQuote === 'function') clearChatQuote();
    window.__chatQuote = null;
    const _qb = document.getElementById('chatQuoteBar');
    if (_qb) _qb.style.display = 'none';
  } catch (e) { /* ignore */ }

  // 从缓存恢复新客户的脚本状态
  await loadScriptStateForPhone(phone);

  // Phase 33：await 期间用户又点了别的客户 → 本次选择已过期，
  // 不能再渲染/加载，否则会把新客户的详情和聊天拉回旧客户。
  if (selectedCustomer !== customer) return;

  // 清除该客户的未读消息
  if (unreadMessages[phone]) {
    delete unreadMessages[phone];
    saveUnread();
    updateTabUnreadBadges();
    moveCustomerToTop(phone);
  }

  renderCustomerList();
  renderDetailPanel();
  loadChatHistory(customer.phone_number);
  loadClientInfo(customer.phone_number);
  if (typeof loadCustomerProfile === 'function') {
    loadCustomerProfile(customer.phone_number);
  }
  // 右边「到点会自动发送的计划」跟着客户走：先清空，再拉这个客户的
  if (typeof loadFollowupPlan === 'function') {
    loadFollowupPlan(customer.phone_number);
  } else {
    const _ph = document.getElementById('aiPlanHost');
    if (_ph) _ph.innerHTML = '';
  }
  loadCompanyResearch(customer.phone_number);
  refreshAiSwitch(customer.phone_number);
  if (typeof refreshFollowup === 'function') {
    refreshFollowup(customer.phone_number);
  }
}

// ===== 拖拽处理函数 =====

function handleDragStart(e) {
  if (e.target.closest('.customer-note')) {
    e.preventDefault();
    return false;
  }
  draggedItem = this;
  draggedPhone = this.dataset.phone;
  this.classList.add('dragging');
  e.dataTransfer.effectAllowed = 'move';
  e.dataTransfer.setData('text/plain', this.dataset.phone);
  setTimeout(() => {
    if (draggedItem) {
      draggedItem.style.opacity = '0.5';
    }
  }, 0);
}

function handleDragOver(e) {
  e.preventDefault();
  e.dataTransfer.dropEffect = 'move';
  this.classList.add('drag-over');
}

function handleDragLeave(e) {
  this.classList.remove('drag-over');
}

function handleDrop(e) {
  e.preventDefault();
  e.stopPropagation();
  this.classList.remove('drag-over');

  if (!draggedItem || draggedItem === this) return;

  const targetPhone = this.dataset.phone;
  if (!targetPhone || targetPhone === draggedPhone) return;

  const items = [...customerListDiv.querySelectorAll('.customer-item')];
  const fromIndex = items.indexOf(draggedItem);
  const toIndex = items.indexOf(this);

  if (fromIndex === -1 || toIndex === -1) return;

  if (fromIndex < toIndex) {
    customerListDiv.insertBefore(draggedItem, this.nextSibling);
  } else {
    customerListDiv.insertBefore(draggedItem, this);
  }

  saveCurrentOrder();
}

function handleDragEnd(e) {
  this.classList.remove('dragging');
  this.style.opacity = '1';
  document.querySelectorAll('.customer-item').forEach(item => {
    item.classList.remove('drag-over');
  });
  draggedItem = null;
  draggedPhone = null;
}

/**
 * 保存当前列表排序顺序
 */
function saveCurrentOrder() {
  const items = customerListDiv.querySelectorAll('.customer-item');
  const phoneOrder = [];
  items.forEach(item => {
    const phone = item.dataset.phone;
    if (phone) phoneOrder.push(phone);
  });
  const orderKey = `order_${currentState}`;
  localStorage.setItem(orderKey, JSON.stringify(phoneOrder));
}

/**
 * 将客户移到列表最前面
 */
function moveCustomerToTop(phone) {
  const orderKey = `order_${currentState}`;
  const savedOrder = JSON.parse(localStorage.getItem(orderKey) || '[]');
  const newOrder = savedOrder.filter(p => p !== phone);
  newOrder.unshift(phone);
  localStorage.setItem(orderKey, JSON.stringify(newOrder));
}

/**
 * 更新计数badge
 */
function updateCountBadge(state, count) {
  const key = Object.keys(STATE_MAP).find(k => STATE_MAP[k] === state);
  if (key && countSpans[key]) {
    countSpans[key].textContent = count;
  }
}

/**
 * 在现有数字上做增减（切换客户状态时本地先改，不用等接口）
 * delta: +1 或 -1
 */
function adjustCountBadge(state, delta) {
  const key = Object.keys(STATE_MAP).find(k => STATE_MAP[k] === state);
  if (!key || !countSpans[key]) return;
  const cur = parseInt(countSpans[key].textContent, 10);
  const base = Number.isNaN(cur) ? 0 : cur;
  countSpans[key].textContent = Math.max(0, base + delta);
}

/** 读当前标签上显示的数字（拿不到返回 0） */
function readCountBadge(state) {
  const key = Object.keys(STATE_MAP).find(k => STATE_MAP[k] === state);
  if (!key || !countSpans[key]) return 0;
  const n = parseInt(countSpans[key].textContent, 10);
  return Number.isNaN(n) ? 0 : n;
}

/**
 * 客户状态切换的乐观更新：
 *   ① 标签计数立刻 ±1（不用等接口）
 *   ② 从当前列表里移除这张卡片（立刻消失）
 *   ③ 后台再拉一次列表做校准
 * 返回回滚函数，接口失败时调用。
 */
function applyOptimisticStateChange(phone, oldState, newState) {
  const snapshot = {
    oldCount: readCountBadge(oldState),
    newCount: readCountBadge(newState),
  };

  try {
    if (oldState !== newState) adjustCountBadge(oldState, -1);
    if (newState !== 4) adjustCountBadge(newState, +1);
  } catch (e) { /* 忽略 */ }

  let removedIndex = -1;
  let removedItem = null;
  try {
    if (typeof customers !== 'undefined' && Array.isArray(customers)) {
      removedIndex = customers.findIndex(c => c.phone_number === phone);
      if (removedIndex >= 0) removedItem = customers[removedIndex];
      if (removedIndex >= 0 && newState !== currentState) {
        customers.splice(removedIndex, 1);
        if (typeof renderCustomerList === 'function') renderCustomerList();
      }
      const c = customers.find(x => x.phone_number === phone);
      if (c) c.state_follow = newState;
    }
  } catch (e) { /* 忽略 */ }

  return function rollback() {
    try {
      updateCountBadge(oldState, snapshot.oldCount);
      updateCountBadge(newState, snapshot.newCount);
      if (removedItem && removedIndex >= 0 && typeof customers !== 'undefined'
          && Array.isArray(customers) && !customers.some(c => c.phone_number === phone)) {
        customers.splice(removedIndex, 0, removedItem);
        if (typeof renderCustomerList === 'function') renderCustomerList();
      }
    } catch (e) { /* 忽略 */ }
  };
}

// ===== 创建客户弹窗 =====

/**
 * 显示创建客户对话框
 */
function showCreateCustomerDialog() {
  // 移除已有弹窗
  const existing = document.querySelector('.date-modal-overlay');
  if (existing) existing.remove();

  const overlay = document.createElement('div');
  overlay.className = 'date-modal-overlay';
  overlay.innerHTML = `
    <div class="date-modal">
      <h3>➕ 创建新客户</h3>
      <div>
        <label class="modal-label">📞 客户电话</label>
        <input type="text" class="modal-input" id="newCustomerPhone" placeholder="例: 8613800138000">
      </div>
      <div style="margin-bottom:12px;">
        <label class="modal-label">👤 客户姓名（选填）</label>
        <input type="text" class="modal-input" id="newCustomerName" placeholder="例: 张三">
      </div>
      <div class="date-modal-actions">
        <button class="btn-cancel" id="btnCreateCancel">取消</button>
        <button class="btn-save" id="btnCreateConfirm">确认创建</button>
      </div>
      <div id="createCustomerTip" style="display:none;margin-top:10px;font-size:13px;line-height:1.5;"></div>
    </div>
  `;

  document.body.appendChild(overlay);

  // 点击遮罩关闭
  overlay.addEventListener('click', (e) => {
    if (e.target === overlay) overlay.remove();
  });

  // 取消
  overlay.querySelector('#btnCreateCancel').addEventListener('click', () => {
    overlay.remove();
  });

  // 确认创建
  overlay.querySelector('#btnCreateConfirm').addEventListener('click', async () => {
    const phoneInput = overlay.querySelector('#newCustomerPhone');
    const nameInput = overlay.querySelector('#newCustomerName');
    const tip = overlay.querySelector('#createCustomerTip');
    const rawPhone = phoneInput.value.trim();
    const pushname = nameInput.value.trim();

    const showTip = (text, isError) => {
      if (!tip) return;
      tip.textContent = text;
      tip.style.display = 'block';
      tip.style.color = isError ? '#d93025' : '#0b8043';
    };

    if (!rawPhone) {
      showTip('请输入客户电话', true);
      phoneInput.focus();
      return;
    }

    // 号码先规整：去掉 +、空格、横线、括号
    const digits = rawPhone.replace(/[^0-9]/g, '');
    if (digits.length < 6 || digits.length > 20) {
      showTip('电话号码不合法，只能填数字（可带国家码）', true);
      phoneInput.focus();
      return;
    }

    const confirmBtn = overlay.querySelector('#btnCreateConfirm');
    confirmBtn.disabled = true;
    confirmBtn.textContent = '创建中...';
    showTip('正在创建...', false);

    try {
      const result = await createCustomer(digits, pushname || digits, RECIPIENT, currentState);
      if (result && result.status === 'success') {
        const _msg = result.message || '创建成功';
        showTip('✅ ' + _msg + '，正在打开聊天', false);
        if (typeof loadCustomers === 'function') {
          try { await loadCustomers(currentState); } catch (e) { console.warn('刷新列表失败', e); }
        }

        // 创建完直接打开这个客户的聊天，不用业务员自己去翻列表
        try {
          const normalizedPhone = digits + '@c.us';
          const matchPhone = (v) => String(v || '').replace(/[^0-9]/g, '') === digits;

          let target = (typeof customers !== 'undefined' && Array.isArray(customers))
            ? customers.find(c => matchPhone(c.phone_number))
            : null;

          // 列表里没找到（比如状态筛选/接口慢）→ 用最小对象直接打开，保证一定能进去
          if (!target) {
            target = {
              phone_number: normalizedPhone,
              pushname: pushname || normalizedPhone,
              state_follow: currentState
            };
            console.warn('[创建客户] 列表里没找到，直接用最小对象打开:', normalizedPhone);
          }

          if (typeof selectCustomer === 'function') {
            await selectCustomer(target, target.phone_number);
            console.log('[创建客户] 已自动打开聊天:', target.phone_number);

            // 卡片高亮 + 滚到可见（列表可能还没渲染出这条）
            setTimeout(() => {
              const el = document.querySelector(
                '.customer-item[data-phone="' + target.phone_number + '"]');
              if (el) {
                el.classList.add('selected');
                el.scrollIntoView({ block: 'center' });
              }
            }, 300);
          } else {
            console.warn('[创建客户] selectCustomer 不存在，无法自动打开');
          }
        } catch (e) {
          console.warn('[创建客户] 自动打开聊天失败（不影响创建）:', e);
          if (typeof showAiSwitchToast === 'function') {
            showAiSwitchToast('客户已创建，但自动打开聊天失败，请手动点一下该客户');
          }
        }
        overlay.remove();
      } else {
        // 失败时不要关弹窗，让业务员看到原因
        showTip('⚠️ ' + ((result && result.message) || '创建失败'), true);
        confirmBtn.disabled = false;
        confirmBtn.textContent = '确认创建';
      }
    } catch (err) {
      showTip('❌ 创建失败：' + (err && err.message ? err.message : '网络错误'), true);
      confirmBtn.disabled = false;
      confirmBtn.textContent = '确认创建';
    }
  });

  // 自动聚焦电话输入
  setTimeout(() => {
    const phoneInput = overlay.querySelector('#newCustomerPhone');
    if (phoneInput) phoneInput.focus();
  }, 100);
}

// 绑定创建客户按钮
document.addEventListener('click', (e) => {
  if (e.target.closest('#btnCreateCustomer')) {
    showCreateCustomerDialog();
  }
});


/* ==================== 左侧卡片 AI 标识：自动同步 ====================
 * 以前点了「暂停AI」，卡片要刷新页面才变「AI 停」——
 * 因为卡片用的是列表接口返回的旧值，而服务端落库有 1~3 秒延迟。
 * 现在：
 *   ① 点暂停/接入时把结果写进 window.__aiOverride，渲染时优先用它（60 秒内有效）
 *   ② 每 15 秒静默拉一次当前可见卡片的 ai_state，服务端跟上后自动清掉覆盖值
 */
if (!window.__aiOverride) window.__aiOverride = new Map();

let _aiBadgeTimer = null;

async function syncAiBadges() {
  try {
    if (document.hidden) return;
    const els = Array.from(document.querySelectorAll('.ai-state-badge[data-ai-badge]')).slice(0, 30);
    if (!els.length) return;

    let idx = 0;
    const worker = async () => {
      while (idx < els.length) {
        const el = els[idx++];
        const phone = el.getAttribute('data-ai-badge');
        if (!phone) continue;
        try {
          const r = await apiFetch(
            `${BASE_URL}/follower/ai_state?phone=${encodeURIComponent(phone)}`
            + `&recipient=${encodeURIComponent(RECIPIENT)}`);
          const d = await r.json();
          if (!d || d.state !== 'success') continue;
          const v = d.ai_on ? 1 : 0;
          const ovr = window.__aiOverride.get(phone);
          // 服务端已经和我们本地的结果一致 → 覆盖值可以撤掉
          if (ovr && ovr.v === v) window.__aiOverride.delete(phone);
          // 还在覆盖期内、且服务端没跟上 → 保持本地结果，别改回去
          if (ovr && ovr.v !== v && Date.now() - ovr.t < 60000) continue;
          // 跟踪反馈 / 售后 / 激活客户 这类标识由列表刷新负责，这里只改 AI 开/停
          if (el.classList.contains('is-followup') || el.classList.contains('is-postdeal')
              || el.classList.contains('is-activation')) continue;
          _paintAiBadge(el, v === 1);
          _AI_STATE_CACHE.set(phone, { v, t: Date.now() });
        } catch (e) { /* 静默 */ }
      }
    };
    await Promise.all([worker(), worker(), worker()]);
  } catch (e) { /* 静默 */ }
}

function startAiBadgeSync() {
  // Phase 33：登记到 AppTasks；首次 3 秒后补一次，之后每 15 秒（隐藏页暂停、恢复补跑）。
  if (window.AppTasks) {
    AppTasks.register('ai-badge-sync', {
      intervalMs: 15000,
      pauseWhenHidden: true,
      catchUpOnVisible: true,
      run: syncAiBadges
    });
    if (AppTasks.started) AppTasks.start('ai-badge-sync');
  } else if (!_aiBadgeTimer) {
    _aiBadgeTimer = setInterval(syncAiBadges, 15000);
  }
  setTimeout(syncAiBadges, 3000);
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', startAiBadgeSync);
} else {
  startAiBadgeSync();   // 脚本在 DOM 之后加载时立刻启动
}
