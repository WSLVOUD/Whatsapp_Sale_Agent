// ===== 主入口：全局状态、标签切换、所有事件绑定、初始化 =====

// 当前状态
let currentTab = 'follow';
let currentState = 0;
// Phase 34.5：客户列表由 CustomerState 持有（window.customers 是访问器别名）。
// 这里不再声明 let customers，避免出现第二个所有者。

// 聊天分页状态
let chatState = {
  conversationId: null,
  pageSize: 30,
  hasMoreLocal: false,
  oldestTimestamp: null,
  loading: false,
  allLoaded: false
};

// DOM元素缓存
const tabContainer = document.getElementById('tabContainer');
const customerListDiv = document.getElementById('customerList');
const detailPanel = document.getElementById('detailPanel');
const emptyPlaceholder = document.getElementById('emptyPlaceholder');
const actionDetailContent = document.getElementById('actionDetailContent');
const notargetDetailContent = document.getElementById('notargetDetailContent');
const selectedPhoneDisplay = document.getElementById('selectedPhoneDisplay');
const aiChatBox = document.getElementById('aiChatBox');
const stateButtonsContainer = document.getElementById('stateButtonsContainer');
const generateAiBtn = document.getElementById('generateAiBtn');
const feedbackBtn = document.getElementById('feedbackBtn');
const currentStateLabel = document.getElementById('currentStateLabel');
const feedbackContainer = document.getElementById('feedbackContainer');
const feedbackTextarea = document.getElementById('feedbackTextarea');
const reminderRow = document.getElementById('reminderRow');
const reminderDateText = document.getElementById('reminderDateText');
const setReminderBtn = document.getElementById('setReminderBtn');
const clearReminderBtn = document.getElementById('clearReminderBtn');
const notificationBtn = document.getElementById('notificationBtn');
const notificationBadge = document.getElementById('notificationBadge');
const notificationDropdown = document.getElementById('notificationDropdown');

const countSpans = {
  follow: document.getElementById('followCount'),
  activate: document.getElementById('activateCount'),
  pressure: document.getElementById('pressureCount'),
  deal: document.getElementById('dealCount'),
  important: document.getElementById('importantCount'),
  notarget: document.getElementById('notargetCount')
};

// ===== 标签切换 =====
function switchTab(tabKey) {
  currentTab = tabKey;
  currentState = STATE_MAP[tabKey];
  saveCurrentScriptState();
  selectedCustomer = null;
  aiGeneratedText = '';
  generatedImageUrl = '';
  selectedCustomerType = null;
  selectedDealThanksTag = null;
  currentFollowStatusFilter = 'all';
  currentStarRatingFilter = 'all';
  searchQuery = '';

  const followFilter = document.getElementById('followStatusFilter');
  const starFilter = document.getElementById('starRatingFilter');
  const searchInput = document.getElementById('customerSearchInput');
  const searchClearBtn = document.getElementById('searchClearBtn');

  if (followFilter) followFilter.value = 'all';
  if (starFilter) starFilter.value = 'all';
  if (searchInput) searchInput.value = '';
  if (searchClearBtn) searchClearBtn.classList.remove('visible');

  // 更新tab激活样式
  document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
  const activeTab = document.querySelector(`.tab[data-tab="${tabKey}"]`);
  if (activeTab) activeTab.classList.add('active');

  // 隐藏反馈区域
  feedbackContainer.style.display = 'none';
  updateFeedbackButtonState();

  currentStateLabel.textContent = `状态${currentState} ${STATE_LABELS[currentState]}`;

  // 创建客户按钮仅在 跟进/激活/逼单/成交/重点客户 (state 0-3, 6) 下显示
  const createBtn = document.getElementById('btnCreateCustomer');
  if (createBtn) {
    createBtn.classList.toggle('hidden', ![0, 1, 2, 3, 6].includes(currentState));
  }

  return loadCustomers(currentState, { useCache: true }).then(() => {
    renderDetailPanel();
  });
}


// ===== 加载客户列表 =====
// Phase 36：实现移到 js/customer-list-loader.js（缓存优先渲染 + 丢弃过期响应）。
// 标签切换传 { useCache: true }：先用 preloadAllStateMaps() 已取回的缓存瞬时渲染，
// 再后台拉一次真实数据校准；状态变更等其它调用不传，保持「以服务端为准」。


// ===== 生成AI话术（主入口） =====
generateAiBtn.addEventListener('click', () => {
  // 客户画像识别出的类型会自动带入（右上角标签会高亮）；
  // 业务员也可以先点「客户类型」里别的标签换一个，再点生成。
  // 点当前高亮的标签可以取消选择 → 生成通用话术。
  const type = (typeof selectedCustomerType !== 'undefined') ? selectedCustomerType : null;
  doGenerateAiScript(null, null, type, RECIPIENT);
});

// ===== 反馈按钮 =====
feedbackBtn.addEventListener('click', () => {
  if (feedbackContainer.style.display === 'block') {
    submitFeedback();
  } else {
    toggleFeedback();
  }
});

feedbackTextarea.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
    e.preventDefault();
    submitFeedback();
  }
});

// ===== AI话术框内容变化监听 =====
aiChatBox.addEventListener('input', () => {
  const text = aiChatBox.innerText.trim();
  if (text && !text.startsWith('💬 点击') && !text.startsWith('⏳ 正在生成')) {
    aiGeneratedText = text;
    updateFeedbackButtonState();
  }
});

// ===== 标签切换事件 =====
tabContainer.addEventListener('click', (e) => {
  const tabBtn = e.target.closest('.tab');
  if (!tabBtn) return;
  const tabKey = tabBtn.dataset.tab;
  if (tabKey && TAB_KEYS.includes(tabKey)) {
    switchTab(tabKey);
  }
});

// ===== 筛选下拉框事件 =====
document.getElementById('followStatusFilter').addEventListener('change', function () {
  currentFollowStatusFilter = this.value;
  renderCustomerList();
});
document.getElementById('starRatingFilter').addEventListener('change', function () {
  currentStarRatingFilter = this.value;
  renderCustomerList();
});

// ===== 发送消息（聊天面板底部输入栏） =====
const chatMessageInput = document.getElementById('chatMessageInput');
const chatSendBtn = document.getElementById('chatSendBtn');

function doSendChatMessage() {
  if (!selectedCustomer) {
    alert('请选择客户');
    return;
  }
  const messageText = chatMessageInput.value.trim();
  if (!messageText) {
    return;
  }
  const toNumber = chatIdOf(selectedCustomer.phone_number);
  if (!toNumber) {
    alert('无效的电话号码');
    return;
  }
  if (INSTANCE_ID === 'YOUR_INSTANCE_ID' || TOKEN === 'YOUR_TOKEN') {
    alert('请先配置 INSTANCE_ID 和 TOKEN');
    return;
  }

  chatSendBtn.disabled = true;
  chatSendBtn.textContent = '⏳';

  // 引用用「> 」文本方案：客户在 WhatsApp 里能直接看到在回哪一句
  const _outText = buildOutgoingText(messageText);
  // 引用条显示文本可能同名（同名文件/同一句话）；把被引用行的稳定主键
  // 一并落库，点击引用条才能精确跳转，而不是跳到最近的同名消息。
  const _quotedMsgId = (window.__chatQuote && window.__chatQuote.msgId) || '';
  sendMessage(toNumber, _outText, _quotedMsgId)
    .then(result => {
      chatMessageInput.value = '';
      clearChatQuote();
      autoResizeChatInput();
      chatMessageInput.focus();
      moveCustomerToTop(selectedCustomer.phone_number);
      renderCustomerList();

      // 立刻在聊天里画出来，不等 UltraMsg 回显（回显通常 1~3 秒，偶尔还丢）
      try {
        const _msgId = (result && (result.id || result.msgId)) || '';
        // 发送方稳定身份：服务端会用它写库并推送，本地这条必须同 id 才能合并
        const _clientId = (result && result.client_id) || '';
        const _now = new Date().toISOString();
        const _convId = toNumber + '+' + RECIPIENT;
        const _localId = _msgId || ('local_' + Date.now() + '_' + Math.random().toString(36).substr(2, 6));
        appendMessageToChat({
          id: _localId,
          chat: _outText,
          role: 'agent',
          time: _now,
          msg_id: _msgId,
          client_id: _clientId,
          quoted_msgid: _quotedMsgId,
          local: true
        });
        if (typeof ChatDB !== 'undefined') {
          ChatDB.saveMessage({
            id: _localId,
            conversation_id: _convId,
            phone_number: toNumber,
            chat: _outText,
            role: 'agent',
            time: _now,
            timestamp: Date.now(),
            msg_id: _msgId,
            client_id: _clientId,
            quoted_msgid: _quotedMsgId
          }).catch(() => {});
        }
      } catch (e) { /* 本地补画失败不影响发送 */ }
    })
    .catch(err => {
      console.error(err);
      alert('发送请求出错');
    })
    .finally(() => {
      chatSendBtn.disabled = false;
      chatSendBtn.textContent = '➤';
    });
}

chatSendBtn.addEventListener('click', doSendChatMessage);
const chatTranslateBtn = document.getElementById('chatTranslateBtn');

// ===== 翻译：目标语言可下拉选择，默认跟随客户语言 =====
const TRANSLATE_LANGS = [
  ['auto', '自动（客户语言）'],

  // 亚洲（按客户分布排序，常用的放前面）
  ['zh', '中文（简体）'], ['zh-TW', '中文（繁体）'],
  ['ja', '日语'], ['ko', '韩语'], ['vi', '越南语'], ['th', '泰语'],
  ['id', '印尼语'], ['ms', '马来语'], ['tl', '菲律宾语'],
  ['hi', '印地语'], ['ur', '乌尔都语'], ['bn', '孟加拉语'],
  ['ta', '泰米尔语'], ['my', '缅甸语'], ['km', '高棉语'],
  ['lo', '老挝语'], ['ne', '尼泊尔语'], ['si', '僧伽罗语'],
  ['mn', '蒙古语'], ['fa', '波斯语'],

  // 其它常用
  ['en', '英语'], ['ar', '阿拉伯语'], ['tr', '土耳其语'],
  ['ru', '俄语'], ['es', '西班牙语'], ['pt', '葡萄牙语'],
  ['fr', '法语'], ['de', '德语'], ['it', '意大利语']
];

/** 粗略判断一段文本是什么语言（只用于选默认目标语言，猜错也能手动改） */
function detectTextLang(text) {
  const t = String(text || '');
  if (!t.trim()) return 'en';
  // ---- 按字符集就能确定的语言（亚洲为主）----
  if (/[\u3040-\u30ff]/.test(t)) return 'ja';                 // 日文假名
  if (/[\uac00-\ud7af\u1100-\u11ff]/.test(t)) return 'ko';  // 韩文
  if (/[\u0e00-\u0e7f]/.test(t)) return 'th';                 // 泰文
  if (/[\u0e80-\u0eff]/.test(t)) return 'lo';                 // 老挝文
  if (/[\u1000-\u109f]/.test(t)) return 'my';                 // 缅甸文
  if (/[\u1780-\u17ff]/.test(t)) return 'km';                 // 高棉文
  if (/[\u0980-\u09ff]/.test(t)) return 'bn';                 // 孟加拉文
  if (/[\u0b80-\u0bff]/.test(t)) return 'ta';                 // 泰米尔文
  if (/[\u0d80-\u0dff]/.test(t)) return 'si';                 // 僧伽罗文
  if (/[\u0900-\u097f]/.test(t)) return 'hi';                 // 天城文（印地/尼泊尔/马拉地）
  if (/[\u4e00-\u9fa5]/.test(t)) return 'zh';
  if (/[\u0400-\u04ff]/.test(t)) return 'ru';
  if (/[\u0600-\u06ff]/.test(t)) return 'ar';   // 阿拉伯/乌尔都/波斯同字符集，先归阿拉伯

  const low = ' ' + t.toLowerCase() + ' ';
  const HINTS = {
    es: [' el ', ' la ', ' los ', ' las ', ' que ', ' para ', ' precio ', ' cuanto ', ' gracias ', ' hola ', ' necesito ', ' quiero ', ' usted ', ' está '],
    pt: [' o ', ' os ', ' as ', ' para ', ' preço ', ' quanto ', ' obrigado ', ' olá ', ' você ', ' preciso ', ' quero ', ' está ', ' não '],
    fr: [' le ', ' les ', ' que ', ' pour ', ' prix ', ' combien ', ' merci ', ' bonjour ', ' vous ', ' besoin ', ' je ', ' est '],
    id: [' yang ', ' untuk ', ' harga ', ' apa ', ' terima ', ' kasih ', ' saya ', ' butuh ', ' mau '],
    de: [' der ', ' die ', ' das ', ' und ', ' für ', ' preis ', ' wie ', ' danke ', ' hallo ', ' sie '],
    it: [' il ', ' lo ', ' gli ', ' che ', ' per ', ' prezzo ', ' quanto ', ' grazie ', ' ciao ', ' lei '],
    // 亚洲拉丁化语言（没有专属字符，只能靠常用词）
    vi: [' khong ', ' được ', ' duoc ', ' cua ', ' cho ', ' giá ', ' gia ', ' cảm ơn ', ' cam on ', ' tôi ', ' toi ', ' bao nhiêu '],
    id: [' yang ', ' untuk ', ' harga ', ' apa ', ' terima ', ' kasih ', ' saya ', ' butuh ', ' mau ', ' bisa '],
    ms: [' yang ', ' untuk ', ' harga ', ' apa ', ' terima ', ' kasih ', ' saya ', ' boleh ', ' hendak '],
    tl: [' ang ', ' ng ', ' para ', ' presyo ', ' salamat ', ' kumusta ', ' gusto ', ' kailangan '],
    tr: [' ve ', ' için ', ' fiyat ', ' merhaba ', ' teşekkür ', ' nasıl ', ' istiyorum ', ' bir '],
    ur: [' hai ', ' ke ', ' liye ', ' kya ', ' price ', ' shukriya ', ' salam ', ' chahiye '],
    fa: [' و ', ' برای ', ' قیمت ', ' سلام ', ' ممنون ', ' است ', ' می ']
  };
  let best = 'en', bestN = 0;
  Object.keys(HINTS).forEach(function (k) {
    let n = 0;
    HINTS[k].forEach(function (w) { if (low.indexOf(w) >= 0) n++; });
    if (n > bestN) { bestN = n; best = k; }
  });
  return bestN >= 2 ? best : 'en';
}

/** 用客户最近几条消息判断他说的语言 */
function detectCustomerLang() {
  try {
    const rows = document.querySelectorAll('.chat-bubble-row.received');
    if (!rows.length) return 'en';
    const txt = Array.prototype.slice.call(rows, -6)
      .map(function (r) { return r.dataset.chatText || ''; }).join(' ');
    return detectTextLang(txt);
  } catch (e) { return 'en'; }
}

function translateLangKey() {
  return 'translateLang:' + ((selectedCustomer && selectedCustomer.phone_number) || 'default');
}

/** 语言代码 → 中文名 */
function translateLangLabel(code) {
  for (let i = 0; i < TRANSLATE_LANGS.length; i++) {
    if (TRANSLATE_LANGS[i][0] === code) return TRANSLATE_LANGS[i][1];
  }
  return code || '';
}

/**
 * 刷新「自动到底会译成哪种语言」的显示：
 *   · 下拉里那一项写成「自动（客户语言：西班牙语）」
 *   · 右侧小字写「→ 西班牙语」
 * 这样业务员一眼就能看到实际目标语言，不用点下去猜。
 */
function updateTranslateLangHint() {
  const sel = document.getElementById('translateLangSelect');
  if (!sel) return;

  const autoOpt = sel.querySelector('option[value="auto"]');
  const detected = detectCustomerLang();

  if (autoOpt) {
    autoOpt.textContent = detected
      ? '自动（客户语言：' + translateLangLabel(detected) + '）'
      : '自动（客户语言）';
  }

  const hint = document.getElementById('translateEffectiveLang');
  if (hint) {
    const effective = (sel.value === 'auto') ? detected : sel.value;
    hint.textContent = effective ? '→ ' + translateLangLabel(effective) : '';
    hint.title = effective
      ? (sel.value === 'auto'
          ? '自动识别：会把内容翻译成「' + translateLangLabel(effective) + '」'
          : '手动指定：会把内容翻译成「' + translateLangLabel(effective) + '」')
      : '';
  }
}

/** 把下拉框同步成「这个客户上次用的语言」，没记录就显示自动 */
function syncTranslateLangSelect() {
  const sel = document.getElementById('translateLangSelect');
  if (!sel) return;
  if (!sel.options.length) {
    TRANSLATE_LANGS.forEach(function (p) {
      const o = document.createElement('option');
      o.value = p[0];
      o.textContent = p[1];
      sel.appendChild(o);
    });
  }
  let saved = 'auto';
  try { saved = localStorage.getItem(translateLangKey()) || 'auto'; } catch (e) {}
  sel.value = saved;

  updateTranslateLangHint();
  // 切客户时聊天记录还没渲染完，稍后再算一次（客户语言靠消息内容判断）
  setTimeout(updateTranslateLangHint, 600);
  setTimeout(updateTranslateLangHint, 1800);
}

syncTranslateLangSelect();

// 聊天内容变化（切换客户 / 加载历史）后重算一次目标语言
(function watchChatForLangHint() {
  const box = document.getElementById('chatHistoryMessages');
  if (!box || !window.MutationObserver) return;
  let timer = null;
  new MutationObserver(function () {
    clearTimeout(timer);
    timer = setTimeout(updateTranslateLangHint, 150);
  }).observe(box, { childList: true });
})();

(function bindTranslateLangChange() {
  const sel = document.getElementById('translateLangSelect');
  if (!sel) return;
  sel.addEventListener('change', function () {
    try { localStorage.setItem(translateLangKey(), sel.value); } catch (e) {}
    updateTranslateLangHint();
  });
})();

chatTranslateBtn.addEventListener('click', async () => {
  if (!selectedCustomer) {
    alert('请先选择客户');
    return;
  }
  const inputText = chatMessageInput.value.trim();
  if (!inputText) {
    alert('请先输入要翻译的内容');
    return;
  }

  const sel = document.getElementById('translateLangSelect');
  let target = sel ? sel.value : 'auto';
  if (!target || target === 'auto') {
    target = detectCustomerLang();
  }
  try { localStorage.setItem(translateLangKey(), sel ? sel.value : 'auto'); } catch (e) {}

  // 按钮文字永远保持「译」，只做禁用状态
  chatTranslateBtn.disabled = true;
  chatTranslateBtn.classList.add('is-loading');

  try {
    const data = await translateText(inputText, target);
    if (data.state === 'success') {
      chatMessageInput.value = data.message;
      autoResizeChatInput();
      chatMessageInput.focus();
    } else {
      alert('翻译失败: ' + JSON.stringify(data));
    }
  } catch (err) {
    alert('翻译请求失败，请检查网络');
  } finally {
    chatTranslateBtn.disabled = false;
    chatTranslateBtn.classList.remove('is-loading');
  }
});

// ===== 发送🤝表情（内部约定触发后端逻辑） =====
document.getElementById('sendHandshakeBtn').addEventListener('click', () => {
  if (!selectedCustomer) {
    alert('请选择客户');
    return;
  }
  const toNumber = chatIdOf(selectedCustomer.phone_number);
  if (!toNumber) {
    alert('无效的电话号码');
    return;
  }
  if (INSTANCE_ID === 'YOUR_INSTANCE_ID' || TOKEN === 'YOUR_TOKEN') {
    alert('请先配置 INSTANCE_ID 和 TOKEN');
    return;
  }

  const btn = document.getElementById('sendHandshakeBtn');
  btn.disabled = true;
  btn.textContent = '⏳';
  sendMessage(toNumber, '🤝')
    .then(() => {
      moveCustomerToTop(selectedCustomer.phone_number);
      renderCustomerList();
      // n8n 收到含 🤝 的消息会走"表情分支"，不会存进聊天记录，
      // 这里补一条本地回显，否则 CRM 聊天框里看不到这条消息
      if (typeof appendMessageToChat === 'function') {
        appendMessageToChat({ chat: '🤝', role: 'ai', time: new Date().toISOString() });
      }
      // 握手消息已发出 → 立刻把 AI 开关按钮切回「🤝🤝 接入AI」
      markAiPaused(selectedCustomer.phone_number);
    })
    .catch(err => {
      console.error(err);
      alert('发送请求出错');
    })
    .finally(() => {
      btn.disabled = false;
      btn.textContent = '🤝 暂停AI';
    });
});
chatMessageInput.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault();
    doSendChatMessage();
  }
});

// 输入框自动撑高
function autoResizeChatInput() {
  chatMessageInput.style.height = 'auto';
  chatMessageInput.style.height = chatMessageInput.scrollHeight + 'px';
}
chatMessageInput.addEventListener('input', autoResizeChatInput);

// ===== 表情选择器 =====
(function initEmojiPicker() {
  const emojiBtn = document.getElementById('chatEmojiBtn');
  const picker = document.getElementById('emojiPicker');
  const tabsContainer = document.getElementById('emojiTabs');
  const gridContainer = document.getElementById('emojiGrid');

  if (!emojiBtn || !picker || !tabsContainer || !gridContainer) return;

  // 表情分类（微信常用表情）
  const EMOJI_CATEGORIES = [
    { name: '表情', icon: '😀', emojis: [
      '😀','😃','😄','😁','😆','😅','🤣','😂','🙂','😊','😇','😍','🤩','😘','😗','😚',
      '😋','😛','😜','🤪','😝','🤑','🤗','🤭','🤫','🤔','🤐','😐','😑','😶','😏','😒',
      '🙄','😬','😮‍💨','😌','😔','😪','🤤','😴','😷','🤒','🤕','🤢','🤮','🥴','😵','😵‍💫',
      '🤯','🥳','🥺','😢','😭','😤','😠','😡','🤬','💀','☠️','💩','🤡','👹','👺','👻',
      '👽','🤖','😺','😸','😹','😻','😼','😽','🙀','😿','😾'
    ]},
    { name: '手势', icon: '👍', emojis: [
      '👍','👎','👌','✌️','🤞','🤟','🤘','🤙','👈','👉','👆','👇','☝️','✋','🤚','🖐️',
      '🖖','👋','🤏','✍️','🙌','👏','🙏','🤝','💪','🦾','🖕','✊','👊','🤛','🤜','🫶',
      '🫵'
    ]},
    { name: '爱心', icon: '❤️', emojis: [
      '❤️','🧡','💛','💚','💙','💜','🖤','🤍','🤎','💔','❣️','💕','💞','💓','💗','💖',
      '💘','💝','💟','♥️','🫀','💑','💏','👩‍❤️‍👨','👨‍❤️‍👨','👩‍❤️‍👩','😍','🥰','😘','🌹','💐',
      '💌','🎀'
    ]},
    { name: '庆祝', icon: '🎉', emojis: [
      '🎉','🎊','🎈','🎂','🍰','🎁','🏆','🥇','🥈','🥉','🎖️','🏅','🎗️','🎪','🎭','🎨',
      '👏','🙌','🥳','🍾','🥂','🍻','🎵','🎶','🎤','🎧','💃','🕺','✨','🌟','⭐','🔥',
      '💯','✅','☑️','✔️','🎯'
    ]},
    { name: '商务', icon: '💼', emojis: [
      '💼','📁','📂','📊','📈','📉','📋','📌','📍','📎','✂️','🖊️','🖋️','✒️','📝','✏️',
      '📅','📆','🔔','🔕','📢','📣','💡','💰','💵','💴','💶','💷','🏦','📱','💻','🖥️',
      '⌨️','🖱️','🖨️','📠','📞','☎️','📧','📨','📩','📤','📥','🗂️','🔒','🔓','🔑'
    ]},
    { name: '符号', icon: '💬', emojis: [
      '💬','🗨️','🗯️','💭','📣','👁️‍🗨️','❗','❓','⁉️','‼️','💯','🔴','🟠','🟡','🟢',
      '🔵','🟣','🟤','⚫','⚪','🔶','🔷','🔸','🔹','🔺','🔻','🔼','🔽','⏫','⏬',
      '➡️','⬅️','⬆️','⬇️','↗️','↘️','↙️','↖️','🔄','🔃','ℹ️','🚫','⛔','✅','❌'
    ]}
  ];

  let activeCategory = 0;
  let pickerVisible = false;

  // 构建分类标签（仅在面板打开时调用一次）
  function buildTabs() {
    tabsContainer.innerHTML = '';
    EMOJI_CATEGORIES.forEach((cat, i) => {
      const tab = document.createElement('button');
      tab.className = 'emoji-tab' + (i === activeCategory ? ' active' : '');
      tab.dataset.catIndex = i;
      tab.textContent = cat.icon;
      tab.title = cat.name;
      tab.addEventListener('click', (e) => {
        e.stopPropagation();
        if (activeCategory === i) return;
        activeCategory = i;
        // 只更新 active 样式，不重建 DOM
        tabsContainer.querySelectorAll('.emoji-tab').forEach((t, idx) => {
          t.classList.toggle('active', idx === activeCategory);
        });
        buildGrid();
      });
      tabsContainer.appendChild(tab);
    });
  }

  // 构建表情网格
  function buildGrid() {
    gridContainer.innerHTML = '';
    const emojis = EMOJI_CATEGORIES[activeCategory].emojis;
    emojis.forEach(emoji => {
      const btn = document.createElement('button');
      btn.className = 'emoji-item';
      btn.textContent = emoji;
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        insertEmoji(emoji);
      });
      gridContainer.appendChild(btn);
    });
  }

  // 在光标处插入表情
  function insertEmoji(emoji) {
    const textarea = document.getElementById('chatMessageInput');
    if (!textarea) return;

    const start = textarea.selectionStart;
    const end = textarea.selectionEnd;
    const before = textarea.value.substring(0, start);
    const after = textarea.value.substring(end);

    textarea.value = before + emoji + after;
    textarea.selectionStart = textarea.selectionEnd = start + emoji.length;
    textarea.focus();

    // 触发 input 事件以更新输入框高度
    textarea.dispatchEvent(new Event('input', { bubbles: true }));
  }

  // 显示/隐藏面板
  function showPicker() {
    pickerVisible = true;
    picker.style.display = 'flex';
    emojiBtn.classList.add('active');
    buildTabs();
    buildGrid();
  }

  function hidePicker() {
    pickerVisible = false;
    picker.style.display = 'none';
    emojiBtn.classList.remove('active');
  }

  // 表情按钮点击
  emojiBtn.addEventListener('click', (e) => {
    e.stopPropagation();
    if (pickerVisible) {
      hidePicker();
    } else {
      showPicker();
    }
  });

  // 点击面板外部关闭
  document.addEventListener('click', (e) => {
    if (pickerVisible && !picker.contains(e.target) && e.target !== emojiBtn) {
      hidePicker();
    }
  });

  // Escape 关闭
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && pickerVisible) {
      hidePicker();
      document.getElementById('chatMessageInput')?.focus();
    }
  });
})();

// ===== 文生图 =====
document.getElementById('toggleImageGenBtn').addEventListener('click', () => {
  if (!selectedCustomer) {
    alert('请先选择一个客户');
    return;
  }
  const section = document.getElementById('imageGenSection');
  section.style.display = (section.style.display === 'none' || !section.style.display) ? 'block' : 'none';
});

document.getElementById('generateImageBtn').addEventListener('click', async () => {
  const prompt = document.getElementById('imagePromptInput').value.trim();
  if (!prompt) {
    alert('请输入图片描述文字');
    return;
  }
  const loadingEl = document.getElementById('imageGenLoading');
  const previewContainer = document.getElementById('imagePreviewContainer');
  const btn = document.getElementById('generateImageBtn');

  loadingEl.style.display = 'block';
  previewContainer.style.display = 'none';
  btn.disabled = true;

  try {
    const data = await generateImage(prompt);
    if (data.state === 'success') {
      generatedImageUrl = data.response;
      document.getElementById('imagePreview').src = generatedImageUrl;
      previewContainer.style.display = 'block';
    } else {
      alert('图片生成失败: ' + JSON.stringify(data));
    }
  } catch (err) {
    alert('图片生成请求失败，请检查网络');
  } finally {
    loadingEl.style.display = 'none';
    btn.disabled = false;
  }
});

document.getElementById('sendImageBtn').addEventListener('click', async () => {
  if (!selectedCustomer) {
    alert('请先选择一个客户');
    return;
  }
  if (!generatedImageUrl) {
    alert('请先生成图片');
    return;
  }
  try {
    const _chatPhone = chatIdOf(selectedCustomer.phone_number);
    const data = await sendImageToChat(_chatPhone, generatedImageUrl);
    if (data && data.state === 'failed') {
      alert('❌ 发送图片失败\n' + (data.response || data.message || '未知原因'));
      return;
    }

    // 发送成功后把「我们自己的永久图片URL」写进本地缓存，
    // 这样聊天窗口能一直显示图片（UltraMsg 的 S3 临时链接会过期，不能依赖它）
    try {
      const phone = _chatPhone;
      const _convId = phone + '+' + RECIPIENT;
      await ChatDB.saveMessage({
        id: `img_${Date.now()}_${Math.random().toString(36).substr(2, 6)}`,
        conversation_id: _convId,
        phone_number: phone,
        chat: generatedImageUrl,
        role: 'agent',
        time: new Date().toISOString(),
        timestamp: Date.now(),
        msg_id: ''
      });

      // 立刻把这张图追加到当前聊天窗口（不刷新页面也能看到）
      const container = document.getElementById('chatHistoryMessages');
      if (container && container.style.display !== 'none') {
        renderChatMessages([{
          id: `local_img_${Date.now()}`,
          conversation_id: _convId,
          recipient: RECIPIENT,
          phone_number: phone,
          chat: generatedImageUrl,
          role: 'agent',
          time: new Date().toISOString(),
          timestamp: Date.now(),
          local: true
        }], 'append');
        container.scrollTop = container.scrollHeight;
      }
    } catch (e) { /* 本地缓存失败不影响发送 */ }

    alert('✅ ' + (data.message || '图片已发送'));
    moveCustomerToTop(selectedCustomer.phone_number);
    renderCustomerList();
  } catch (err) {
    alert('发送图片请求失败，请检查网络');
  }
});

document.getElementById('imagePromptInput').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') document.getElementById('generateImageBtn').click();
});

// ===== 发送文件：拖拽上传 + 📎按钮 =====
const chatFileInput = document.getElementById('chatFileInput');
const chatInputBar = document.getElementById('chatInputBar');
let dragCounter = 0; // 用于处理子元素 dragenter/dragleave 的计数器

/**
 * 格式化文件大小
 */
function formatFileSize(bytes) {
  if (!bytes && bytes !== 0) return '';
  if (bytes < 1024) return bytes + ' B';
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB';
  return (bytes / (1024 * 1024)).toFixed(1) + ' MB';
}

/**
 * 通用文件发送逻辑（先弹确认窗，防止误发送）
 */
function handleChatFiles(files) {
  if (!files || files.length === 0) return;
  if (!selectedCustomer) {
    alert('请先选择一个客户');
    return;
  }
  if (INSTANCE_ID === 'YOUR_INSTANCE_ID' || TOKEN === 'YOUR_TOKEN') {
    alert('请先配置 INSTANCE_ID 和 TOKEN');
    return;
  }

  // 移除已有确认弹窗
  const existing = document.querySelector('.file-send-modal-overlay');
  if (existing) existing.remove();

  let fileList = Array.from(files);

  // 空文件（0 字节）发出去客户打开也是空的，UltraMsg 也不会返回预览地址
  // → 这里直接拦掉，只保留有内容的文件
  const emptyOnes = fileList.filter(f => !f.size);
  fileList = fileList.filter(f => f.size);
  if (emptyOnes.length) {
    const names = emptyOnes.map(f => f.name).join('、');
    if (typeof showAiSwitchToast === 'function') {
      showAiSwitchToast('⚠️ 这些文件是空的，已跳过：' + names);
    } else {
      alert('这些文件是空的，已跳过：' + names);
    }
  }
  if (fileList.length === 0) return;

  const toNumber = chatIdOf(selectedCustomer.phone_number);

  const overlay = document.createElement('div');
  overlay.className = 'file-send-modal-overlay';
  overlay.innerHTML = `
    <div class="file-send-modal">
      <div class="file-send-modal-header">
        <span>📎 确认发送文件</span>
        <button class="file-send-modal-close" id="fileSendModalClose" title="关闭">✕</button>
      </div>
      <div class="file-send-modal-phone">收件人：${formatPhoneForDisplay(toNumber)}</div>
      <div class="file-send-modal-list">
        ${fileList.map(f => `
          <div class="file-send-modal-item">
            <span class="file-send-item-icon">📄</span>
            <span class="file-send-item-name" title="${escapeHtml(f.name)}">${escapeHtml(f.name)}</span>
            <span class="file-send-item-size">${formatFileSize(f.size)}</span>
          </div>
        `).join('')}
      </div>
      <div class="file-send-modal-actions">
        <button class="btn-cancel" id="fileSendModalCancel">取消</button>
        <button class="btn-save" id="fileSendModalConfirm">📨 确认发送（${fileList.length} 个文件）</button>
      </div>
    </div>
  `;
  document.body.appendChild(overlay);

  // 关闭弹窗
  const closeModal = () => overlay.remove();
  document.getElementById('fileSendModalClose').addEventListener('click', closeModal);
  document.getElementById('fileSendModalCancel').addEventListener('click', closeModal);
  overlay.addEventListener('click', (e) => {
    if (e.target === overlay) closeModal();
  });

  // 确认发送：立刻关掉弹窗，文件在后台传，业务员可以继续操作
  document.getElementById('fileSendModalConfirm').addEventListener('click', () => {
    const _phone = toNumber;
    const _files = fileList;
    closeModal();
    chatFileInput.value = '';
    // 不 await：交给后台任务，界面马上可用
    sendFilesInBackground(_phone, _files);
  });
}

/**
 * 后台发送多个文件：
 *   · 关掉弹窗后立刻开始，不阻塞界面
 *   · 右下角小浮层显示进度（第 N/M 个、文件名）
 *   · 失败的集中提示，不弹 alert 打断操作
 */
async function sendFilesInBackground(toNumber, fileList) {
  const total = fileList.length;
  if (!total) return;
  let done = 0;
  let okCount = 0;
  const failed = [];

  const panel = _createFileSendPanel(total);

  for (const file of fileList) {
    _updateFileSendPanel(panel, done, total, file.name);
    try {
      const result = await sendFile(toNumber, file);
      if (result && result.success) {
        okCount++;
        // 写入本地缓存，刷新后不丢（chat = 媒体URL）
        try {
          const apiResp = result.api_response || {};
          const fileInfo = result.file_info || {};
          // 文档类 UltraMsg 不返回 url，后端会用自己的 nginx 副本地址记一条
          const mediaUrl = apiResp.url || apiResp.media_url || fileInfo.record_url || '';
          // UltraMsg 返回的 id 是它自己的队列号（如 1452），不是 WhatsApp 的
          // true_... 消息 ID。以前把它当 msg_id 写进本地气泡，导致同一条文件
          // 在「本地气泡」和「服务端记录」上带着两个不同主键，重绘时无法合并。
          // 本地气泡的正确身份是 client_id（后端写入归档行的同一值）。
          const clientId = apiResp.client_id || fileInfo.client_id || '';
          const localId = clientId
            ? ('local_' + clientId)
            : `file_${Date.now()}_${Math.random().toString(36).substr(2, 6)}`;
          const conversationId = toNumber + '+' + RECIPIENT;
          // UltraMsg 发「文件」时通常不返回 url（图片/视频才有），
          // 没有 url 就用文件名占位，至少让聊天里出现一条气泡
          const chatText = mediaUrl || ('📎 ' + (file.name || '文件') + '（已发送）');
          ChatDB.saveMessage({
            id: localId,
            conversation_id: conversationId,
            phone_number: toNumber,
            chat: chatText,
            role: 'agent',
            time: new Date().toISOString(),
            timestamp: Date.now(),
            msg_id: '',
            client_id: clientId,
            local: true,
            filename: file.name || ''
          }).catch(() => {});
          // 直接画到聊天里，不等刷新
          try {
            renderChatMessages([{
              id: localId,
              conversation_id: conversationId,
              recipient: RECIPIENT,
              phone_number: toNumber,
              chat: chatText,
              role: 'agent',
              time: new Date().toISOString(),
              msg_id: '',
              client_id: clientId,
              filename: file.name || '',
              local: true
            }], 'append');
          } catch (e2) { /* 渲染失败不影响发送 */ }

          // 把原始文件名补到服务器那条记录上：
          // UltraMsg 回显的 S3 链接没有名字，不补的话刷新后只显示「文件」
          if (mediaUrl && file.name) {
            _pushFileNameToServer(mediaUrl, file.name, 0);
          }
        } catch (e) { /* 缓存失败不影响发送 */ }
      } else {
        failed.push((file.name || '未知文件') + '：' + ((result && result.message) || '发送失败'));
      }
    } catch (err) {
      failed.push((file.name || '未知文件') + '：网络/请求失败');
    }
    done++;
    _updateFileSendPanel(panel, done, total, '');
  }

  _finishFileSendPanel(panel, okCount, total, failed);

  if (okCount > 0) {
    try {
      moveCustomerToTop(toNumber);
      renderCustomerList();
    } catch (e) { /* 忽略 */ }
  }
}

/** 把原始文件名补到服务器记录（回显可能还没到，失败就隔几秒重试） */
function _pushFileNameToServer(url, filename, tries) {
  try {
    const q = new URLSearchParams({ url: url, filename: filename });
    apiFetch(`${BASE_URL}/follower/file_name?${q.toString()}`, { method: 'POST' })
      .then(r => r.json())
      .then(d => {
        const updated = (d && d.updated) || 0;
        if (!updated && (tries || 0) < 3) {
          setTimeout(() => _pushFileNameToServer(url, filename, (tries || 0) + 1), 4000);
        }
      })
      .catch(() => { /* 补名字失败不影响用户 */ });
  } catch (e) { /* 忽略 */ }
}

/** 右下角发送进度浮层 */
function _createFileSendPanel(total) {
  const old = document.getElementById('fileSendPanel');
  if (old) old.remove();

  const el = document.createElement('div');
  el.id = 'fileSendPanel';
  el.style.cssText = [
    'position:fixed', 'right:20px', 'bottom:20px', 'z-index:9999',
    'min-width:260px', 'max-width:340px', 'background:#fff',
    'border:1px solid #e2e8f0', 'border-radius:12px',
    'box-shadow:0 8px 24px rgba(15,23,42,.16)', 'padding:12px 14px',
    'font-size:13px', 'color:#0f172a'
  ].join(';');
  el.innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
      <strong style="font-size:13px;">📨 正在发送文件</strong>
      <span id="fileSendPanelCount" style="color:#64748b;">0/${total}</span>
    </div>
    <div id="fileSendPanelName" style="color:#64748b;margin-top:6px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">准备中…</div>
    <div style="height:4px;background:#e2e8f0;border-radius:2px;margin-top:8px;overflow:hidden;">
      <div id="fileSendPanelBar" style="height:100%;width:0%;background:#6366f1;transition:width .2s;"></div>
    </div>
    <div style="color:#94a3b8;margin-top:6px;font-size:12px;">可以继续操作其它客户</div>
  `;
  document.body.appendChild(el);
  return el;
}

function _updateFileSendPanel(panel, done, total, name) {
  if (!panel) return;
  const c = panel.querySelector('#fileSendPanelCount');
  const n = panel.querySelector('#fileSendPanelName');
  const b = panel.querySelector('#fileSendPanelBar');
  if (c) c.textContent = done + '/' + total;
  if (n && name) n.textContent = '正在发送：' + name;
  if (b) b.style.width = Math.round((done / Math.max(1, total)) * 100) + '%';
}

function _finishFileSendPanel(panel, okCount, total, failed) {
  if (!panel) return;
  const nameEl = panel.querySelector('#fileSendPanelName');
  const bar = panel.querySelector('#fileSendPanelBar');
  const title = panel.querySelector('strong');
  if (title) {
    title.textContent = okCount === total
      ? '✅ 文件已全部发出'
      : '⚠️ 部分文件发送失败';
    title.style.color = okCount === total ? '#059669' : '#dc2626';
  }
  if (nameEl) {
    nameEl.style.whiteSpace = 'normal';
    nameEl.textContent = failed.length
      ? ('失败 ' + failed.length + ' 个：' + failed.slice(0, 2).join('；')
         + (failed.length > 2 ? ' 等' : ''))
      : (okCount + ' 个文件已发出');
  }
  if (bar) {
    bar.style.width = '100%';
    bar.style.background = okCount === total ? '#10b981' : '#f59e0b';
  }
  setTimeout(() => { try { panel.remove(); } catch (e) {} }, failed.length ? 12000 : 4000);
}

// 📎 按钮点击 → 打开文件选择器
document.getElementById('chatAttachBtn').addEventListener('click', () => {
  if (!selectedCustomer) {
    alert('请先选择一个客户');
    return;
  }
  if (INSTANCE_ID === 'YOUR_INSTANCE_ID' || TOKEN === 'YOUR_TOKEN') {
    alert('请先配置 INSTANCE_ID 和 TOKEN');
    return;
  }
  chatFileInput.click();
});

// 文件选择器 change → 发送
chatFileInput.addEventListener('change', () => {
  if (chatFileInput.files.length > 0) {
    handleChatFiles(chatFileInput.files);
  }
});

// ===== 拖拽上传 =====
chatInputBar.addEventListener('dragenter', (e) => {
  e.preventDefault();
  e.stopPropagation();
  dragCounter++;
  chatInputBar.classList.add('drag-over');
});

chatInputBar.addEventListener('dragleave', (e) => {
  e.preventDefault();
  e.stopPropagation();
  dragCounter--;
  if (dragCounter <= 0) {
    dragCounter = 0;
    chatInputBar.classList.remove('drag-over');
  }
});

chatInputBar.addEventListener('dragover', (e) => {
  e.preventDefault();
  e.stopPropagation();
});

chatInputBar.addEventListener('drop', (e) => {
  e.preventDefault();
  e.stopPropagation();
  dragCounter = 0;
  chatInputBar.classList.remove('drag-over');

  const files = e.dataTransfer.files;
  if (files.length > 0) {
    handleChatFiles(files);
  }
});

// ===== 搜索栏 =====
const searchInput = document.getElementById('customerSearchInput');
const searchClearBtn = document.getElementById('searchClearBtn');

searchInput.addEventListener('input', async () => {
  searchQuery = searchInput.value;
  if (searchQuery.trim()) {
    searchClearBtn.classList.add('visible');
    // 公海客户（state=4）不在跟进列表缓存里，全局搜索时补拉一次
    try {
      if (typeof globalCustomersCache !== 'undefined'
          && !Array.isArray(globalCustomersCache[4])
          && typeof fetchCustomersFromServer === 'function') {
        globalCustomersCache[4] = await fetchCustomersFromServer(4);
      }
    } catch (e) { /* 公海拉取失败不阻塞现有搜索 */ }
  } else {
    searchClearBtn.classList.remove('visible');
  }
  renderCustomerList();
});

searchClearBtn.addEventListener('click', () => {
  searchInput.value = '';
  searchQuery = '';
  searchClearBtn.classList.remove('visible');
  renderCustomerList();
  searchInput.focus();
});

// ===== 提醒日期按钮 =====
setReminderBtn.addEventListener('click', () => {
  if (!selectedCustomer) {
    alert('请先选择一个客户');
    return;
  }
  showDatePickerModal();
});

clearReminderBtn.addEventListener('click', () => {
  if (!selectedCustomer) return;
  if (confirm('确定要清除该客户的提醒日期吗？')) {
    clearReminderDate(selectedCustomer.phone_number);
    updateReminderDisplay();
    updateNotificationBadge();
  }
});

// ===== 通知按钮 =====
notificationBtn.addEventListener('click', (e) => {
  e.stopPropagation();
  toggleNotificationDropdown();
});

document.addEventListener('click', (e) => {
  if (!notificationDropdown.contains(e.target) && e.target !== notificationBtn) {
    notificationDropdown.style.display = 'none';
  }
});

// ===== 退出登录 =====
document.getElementById('logoutBtn').addEventListener('click', () => {
  if (confirm('确定要退出登录吗？')) {
    localStorage.removeItem('auth_token');
    window.location.href = '/login.html';
  }
});

// ===== 管理员切换视角 =====
(function initViewSwitch() {
  if (!IS_ADMIN) return;
  const btn = document.getElementById('viewSwitchBtn');
  const dropdown = document.getElementById('viewSwitchDropdown');
  if (!btn || !dropdown) return;

  // 显示按钮 + 当前视角名
  btn.style.display = 'inline-flex';
  const nameSpan = document.getElementById('viewSwitchName');
  if (nameSpan) nameSpan.textContent = CURRENT_VIEW;

  // 渲染账号列表：管理员自己 + 所有普通账号
  function renderDropdown() {
    const esc = (typeof escapeHtml === 'function') ? escapeHtml : (x) => String(x == null ? '' : x);
    const items = [];
    // 管理员自己（点击切回管理员身份）
    items.push(`<div class="view-switch-item ${CURRENT_VIEW === window.__AUTH_USER__ ? 'active' : ''}" data-view="${esc(window.__AUTH_USER__)}">👤 ${esc(window.__AUTH_USER__)}（管理员）</div>`);
    // 普通账号
    ACCOUNTS.forEach(acc => {
      items.push(`<div class="view-switch-item ${CURRENT_VIEW === acc.name ? 'active' : ''}" data-view="${esc(acc.name)}">👁 ${esc(acc.name)}</div>`);
    });
    dropdown.innerHTML = items.join('');
  }
  renderDropdown();

  // 点击按钮切换下拉显示
  btn.addEventListener('click', (e) => {
    e.stopPropagation();
    dropdown.style.display = dropdown.style.display === 'none' ? 'block' : 'none';
  });

  // 点击账号切换视角
  dropdown.addEventListener('click', (e) => {
    const item = e.target.closest('.view-switch-item');
    if (!item) return;
    const view = item.dataset.view;
    if (view === CURRENT_VIEW) {
      dropdown.style.display = 'none';
      return;
    }
    try {
      const authData = JSON.parse(localStorage.getItem('auth_token') || '{}');
      if (view === window.__AUTH_USER__) {
        delete authData.current_view; // 切回管理员身份
      } else {
        authData.current_view = view; // 切换视角到所选账号
      }
      localStorage.setItem('auth_token', JSON.stringify(authData));
    } catch (e) {
      console.error('切换视角失败:', e);
      return;
    }
    window.location.reload();
  });

  // 点击其他地方关闭
  document.addEventListener('click', (e) => {
    if (dropdown.style.display !== 'none' && !dropdown.contains(e.target) && e.target !== btn) {
      dropdown.style.display = 'none';
    }
  });
})();

// ===== 聊天记录功能 =====
// ===== 引用覆盖表 =====
// 为什么需要：CRM 面板优先渲染 IndexedDB 里的缓存，而缓存里的老消息没有 quoted_text；
// n8n 只把引用写进了 chat_history_archive，conversations 里可能是空的。
// 打开会话时从 /db/chat_history 拉一次，按「角色 + 正文 + 时间」建索引，渲染时用来补齐引用。
const QUOTE_OVERLAY = {};   // conversationId -> Map("role|chat|time" -> {sender, text})
const QUOTE_OVERLAY_LOADED = {};

function _quoteKey(role, chat, time) {
  const r = String(role || '').toLowerCase() === 'user' ? 'user' : 'ai';
  let c = String(chat || '').split('\n')[0].trim();
  c = c.replace(/^(ai|user|assistant)\s*:\s*/i, '').trim();
  // 必须带时间：客户连续回几条 "ok" 时，只按正文会把最新一条的引用套到所有 "ok" 上
  const t = String(time || '').replace('T', ' ').slice(0, 19);
  return r + '|' + c + '|' + t;
}

function _quoteFromOverlay(msg) {
  try {
    const cid = (typeof chatState !== 'undefined' && chatState.conversationId) || '';
    const map = QUOTE_OVERLAY[cid];
    if (!map) return null;
    const hit = map.get(_quoteKey(msg.role, msg.chat, msg.time || msg.message_time));
    return hit || null;
  } catch (e) { return null; }
}

async function refreshQuoteOverlay(phone) {
  const cid = phone + '+' + RECIPIENT;
  if (QUOTE_OVERLAY_LOADED[cid]) return;
  QUOTE_OVERLAY_LOADED[cid] = true;
  try {
    const url = `${CHAT_API_BASE}/db/chat_history?userID=${encodeURIComponent(phone)}`
      + `&table=conversations&list_data=true&time=true&limit=60`
      + `&recipient=${encodeURIComponent(RECIPIENT)}`;
    const res = await apiFetch(url);
    const data = await res.json();
    const list = (data && data.list_data) || [];
    const map = new Map();
    list.forEach(item => {
      const t = (item.quoted_text || '').trim();
      if (!t) return;
      map.set(_quoteKey(item.role, item.chat, item.time), { text: t, sender: item.quoted_sender || '' });
    });
    QUOTE_OVERLAY[cid] = map;
    if (map.size && typeof loadChatHistory === 'function') {
      // 有引用数据 → 重画一次（只重画一次，避免循环）
      Promise.resolve().then(() => {
        try { loadChatHistory(phone); } catch (e) {}
      });
    }
  } catch (e) {
    QUOTE_OVERLAY_LOADED[cid] = false;   // 失败允许下次再试
  }
}

let chatLoader = null;

/** 会话加载器（单一实例，负责旧请求失效）。 */
function getChatLoader() {
  if (!chatLoader && typeof ChatLoader !== 'undefined') {
    chatLoader = ChatLoader.createLoader();
  }
  return chatLoader;
}

async function loadChatHistory(phone) {
  const messagesContainer = document.getElementById('chatHistoryMessages');
  const emptyEl = document.getElementById('chatHistoryEmpty');
  const loadingEl = document.getElementById('chatHistoryLoading');
  const phoneLabel = document.getElementById('chatHistoryPhone');
  const loadMoreEl = document.getElementById('chatLoadMore');

  if (!phone) {
    resetChatPanel();
    return;
  }

  // 聊天身份是 chat_id（保留 @lid/@g.us），不是显示用的裸号码。
  const rawPhone = String(phone);
  phone = chatIdOf(phone) || rawPhone;
  const conversationId = phone + '+' + RECIPIENT;

  // Phase 34.3：每次切换客户创建新会话（自动 abort 上一个会话的在途请求）。
  const conv = (typeof ConversationSession !== 'undefined')
    ? ConversationSession.begin({
        customerId: phone,
        phone: phone,
        recipient: RECIPIENT,
        conversationId: conversationId
      })
    : null;

  chatState = {
    conversationId: conversationId,
    pageSize: conv ? conv.pageSize : 30,
    hasMoreLocal: false,
    oldestTimestamp: null,
    loading: false,
    allLoaded: false
  };

  if (conv) chatState.generation = conv.generation;

  // Phase 33/34.3：本次加载的代次。await 期间用户切了客户 → 整体放弃。
  const loader = getChatLoader();
  const session = loader ? loader.begin(conversationId) : null;
  const isLive = () => (!conv || ConversationSession.isCurrent(conv))
    && (!loader || loader.isActive(session));

  // 打开会话后启动 20 秒一次的后台对账（幂等，只会创建一个定时器）
  startChatAutoRefresh();

  // 后台拉一次服务器的「引用」数据：本地缓存里的老消息没有 quoted_text，
  // 但服务器有。拉回来放进 QUOTE_OVERLAY，下一次渲染就能显示引用条。
  refreshQuoteOverlay(phone).catch(() => {});

  emptyEl.style.display = 'none';
  loadingEl.style.display = 'flex';
  messagesContainer.style.display = 'none';
  if (loadMoreEl) loadMoreEl.style.display = 'none';
  phoneLabel.textContent = getCustomerDisplayName(rawPhone);
  refreshChatOwner(phone);

  // 渲染回调：只有仍是最新会话时才允许写 DOM。
  const renderLoaded = (cachedMessages) => {
    if (!isLive()) return;
    if (cachedMessages.length > 0) {
      chatState.oldestTimestamp = cachedMessages[0].timestamp;
      chatState.hasMoreLocal = cachedMessages.length >= chatState.pageSize;
      if (conv) ConversationSession.update(conv, {
        oldestTimestamp: chatState.oldestTimestamp,
        hasMoreLocal: chatState.hasMoreLocal
      });

      loadingEl.style.display = 'none';
      messagesContainer.style.display = 'flex';
      messagesContainer.innerHTML = '';
      renderChatMessages(cachedMessages, 'append');
      // 「去回复」跳转期间不要抢滚动条（否则刚定位到老消息又被拉回底部）
      if (!(window.__scrollLockUntil && Date.now() < window.__scrollLockUntil)) {
        messagesContainer.scrollTop = messagesContainer.scrollHeight;
      }
    } else {
      // 无缓存也无服务端接口，提示空状态
      loadingEl.style.display = 'none';
      emptyEl.innerHTML = '📭 暂无聊天记录';
      emptyEl.style.display = 'flex';
      messagesContainer.style.display = 'none';
    }
  };

  try {
    // 拉取离线消息
    fetchOfflineMessagesHandler(conversationId, phone);

    if (loader) {
      const result = await loader.run(session, {
        getPage: () => ChatDB.getMessages(conversationId, chatState.pageSize),
        pull: async () => {
          // 本地一条都没有（换了浏览器 / 新客户 / 缓存被清）→ 自动从服务器拉一次，
          // 不再需要手动点「📥 从本地服务器获取聊天记录」
          if (loadingEl) {
            loadingEl.innerHTML = '<span>正在从服务器加载聊天记录…</span>';
            loadingEl.style.display = 'flex';
          }
          await pullConversationFromServer(conversationId, conv ? ConversationSession.signal(conv) : undefined);
        },
        render: renderLoaded,
      });
      if (result.status === 'superseded' || !isLive()) return;   // 旧会话，丢弃本次结果
    } else {
      // 兜底：chat-loader.js 未加载时保持旧行为（无代次保护）
      let cachedMessages = await ChatDB.getMessages(conversationId, chatState.pageSize);
      if (!isLive()) return;
      if (cachedMessages.length === 0) {
        if (loadingEl) {
          loadingEl.innerHTML = '<span>正在从服务器加载聊天记录…</span>';
          loadingEl.style.display = 'flex';
        }
        try {
          const pulled = await pullConversationFromServer(
            conversationId, conv ? ConversationSession.signal(conv) : undefined);
          if (!isLive()) return;
          if (pulled) cachedMessages = await ChatDB.getMessages(conversationId, chatState.pageSize);
        } catch (e) {
          console.warn('[聊天] 自动拉取失败，稍后重试:', e);
        }
      }
      renderLoaded(cachedMessages);
    }

    if (!isLive()) return;

    // 后台静默补元数据（文件名 / 引用内容），补到就自动重绘
    syncChatMetadata(conversationId, phone, conv);

    // 服务器优先校准：服务端删过的记录，本地缓存也要跟着消失
    // （不加这个的话，后台清了库，浏览器 IndexedDB 里那份还会一直显示）
    reconcileChatCacheWithServer(conversationId, phone, conv).catch(() => {});
  } catch (err) {
    if (!isLive()) return;   // 旧会话的错误不要覆盖新窗口
    console.error('加载聊天记录失败:', err);
    loadingEl.style.display = 'none';
    emptyEl.innerHTML = '❌ 加载失败，请检查网络';
    emptyEl.style.display = 'flex';
    messagesContainer.style.display = 'none';
  }
}

/**
 * 服务器校准（只补不删）
 * ------------------------------------------------------------
 * 背景：聊天记录在浏览器 IndexedDB 里存了一份，用于秒开。
 * 打开会话后拉一次服务器的完整记录（/db/all_chat），把服务器多出来的消息补进缓存。
 *
 * ⚠️ 以前这里是「条数不一致就 deleteByConversation 再按服务器重建」。
 * 这会误删两类**服务器还没收到**的消息：
 *   ① 刚发出、n8n / 6001 还没落库的客户消息（WebSocket 先推到了前端）
 *   ② 刚在面板里发出去、服务器还在回显途中的消息
 * 一刷新就被整段清掉，正是「消息消失」的直接原因。
 *
 * 现在的规则：
 *   · 服务器有、本地没有        → 补进本地
 *   · 两边都有（按 msg_id / 正文+时间匹配）→ 以服务器字段为准，但保留本地 id
 *   · 本地有、服务器没有        → **保留**（多半是还没落库的新消息）
 *   · 只有当「服务器一条都没有，且本地最后一条也已超过 1 小时」时，
 *     才认为后台确实清空了会话，这时才清缓存。
 */
async function reconcileChatCacheWithServer(conversationId, phone, conv) {
  if (!conversationId) return;
  const live = () => (!conv || (typeof ConversationSession === 'undefined')
    || ConversationSession.isCurrent(conv));
  if (!live()) return;
  let data;
  try {
    data = await fetchAllChat(conversationId,
      (conv && typeof ConversationSession !== 'undefined' && ConversationSession.signal(conv))
        ? { signal: ConversationSession.signal(conv) } : undefined);
  } catch (e) {
    console.warn('[聊天] 服务器校准请求失败，保留本地缓存:', e);
    return;
  }
  if (!live()) return;
  if (!data || data.status !== 'success' || !Array.isArray(data.messages)) return;

  // 期间切换了客户 → 丢弃这次结果
  if (!chatState || chatState.conversationId !== conversationId) return;

  const server = data.messages;
  let cached = [];
  try {
    cached = await ChatDB.getAllMessages(conversationId);
  } catch (e) { /* 忽略 */ }
  if (!live()) return;

  const parseTs = function (v) {
    if (!v) return 0;
    if (typeof v === 'number') return v;
    const n = new Date(String(v).replace(' ', 'T')).getTime();
    return isNaN(n) ? 0 : n;
  };
  const chatKey = function (role, chat) {
    // 本地乐观消息用 agent，服务器出站用 ai / 业务员名字；匹配时统一成 out，
    // 否则同一条图片会因为没有 msg_id 而被当成两条。
    const side = String(role || '').toLowerCase() === 'user' ? 'user' : 'out';
    return side + '|' + String(chat || '').split('\n')[0].slice(0, 120);
  };

  const localRows = cached.slice().sort(function (a, b) {
    return (a.timestamp || 0) - (b.timestamp || 0);
  });
  const byMsgId = new Map();
  const byClientId = new Map();
  const byContent = new Map();
  localRows.forEach(function (m) {
    if (m.msg_id) byMsgId.set(String(m.msg_id), m);
    if (m.client_id) byClientId.set(String(m.client_id), m);
    const k = chatKey(m.role, m.chat);
    if (!byContent.has(k)) byContent.set(k, []);
    byContent.get(k).push(m);
  });

  const toSave = [];
  let changed = false;

  server.forEach(function (msg) {
    const ts = parseTs(msg.time || msg.message_time || msg.timestamp);
    let local = msg.msg_id ? byMsgId.get(String(msg.msg_id)) : null;
    // 稳定身份优先：同一次发送的推送/回显/历史行 client_id 相同，
    // 即使这一行还没有真实 msgid 也能精确归并到本地已有记录。
    if (!local && msg.client_id) local = byClientId.get(String(msg.client_id)) || null;
    if (!local) {
      const arr = byContent.get(chatKey(msg.role, msg.chat)) || [];
      // 同正文 + 时间相差 5 秒内，视为同一条（用于没有 msg_id 的本地乐观消息）
      local = arr.find(function (m) {
        return Math.abs((m.timestamp || 0) - ts) <= 5000;
      }) || null;
    }

    const rec = Object.assign({}, local || {}, msg, {
      // 用本地 id 覆盖，避免同一条消息出现「本地 id + 服务器 id」两条
      id: (local && local.id) || (window.MessageModel
          && typeof MessageModel.archiveKey === 'function'
        ? MessageModel.archiveKey(msg) : String(msg.msg_id || msg.id ||
          ('fetched_' + Date.now() + '_' + Math.random().toString(36).substr(2, 6)))),
      conversation_id: conversationId,
      timestamp: ts || (local && local.timestamp) || Date.now(),
      msg_id: msg.msg_id || (local && local.msg_id) || '',
      recipient: RECIPIENT,
      source: 'reconcile',
      status: String(msg.role || '').toLowerCase() === 'user' ? 'received' : 'sent'
    });

    if (!local) changed = true;
    else if ((local.quoted_text || '') !== (rec.quoted_text || '') ||
             (local.filename || '') !== (rec.filename || '') ||
             // 表情只在服务端更新（客户在 WhatsApp 里点），本地缓存不会自己变；
             // 不算进 changed 就不会重绘，刷新后第一屏永远没有 badge。
             (local.reaction || '') !== (rec.reaction || '')) changed = true;
    toSave.push(rec);
  });

  // 本地有、服务器没有的消息：默认全部保留（可能是还没落库的新消息）
  let clearCache = false;
  if (!server.length && localRows.length) {
    const newest = localRows[localRows.length - 1].timestamp || 0;
    // 只有本地缓存也已经很旧，才认为后台确实清空了会话
    if (!newest || Date.now() - newest > 60 * 60 * 1000) clearCache = true;
  }

  try {
    if (clearCache) {
      await ChatDB.deleteByConversation(conversationId);
    } else if (toSave.length) {
      await ChatDB.saveMessages(toSave);
    }
  } catch (e) {
    console.warn('[聊天] 合并服务器记录失败，保留本地缓存:', e);
    return;
  }

  if (!changed && !clearCache) return;
  if (!live()) return;

  // 重绘当前会话
  if (!chatState || chatState.conversationId !== conversationId) return;
  const container = document.getElementById('chatHistoryMessages');
  const emptyEl = document.getElementById('chatHistoryEmpty');
  const loadingEl = document.getElementById('chatHistoryLoading');
  if (!container) return;

  const msgs = await ChatDB.getMessages(conversationId, chatState.pageSize || 30);
  if (msgs.length) {
    chatState.oldestTimestamp = msgs[0].timestamp;
    chatState.hasMoreLocal = msgs.length >= (chatState.pageSize || 30);
    // 服务器补进更早的缓存后，之前因“本地暂无更多”置上的 allLoaded 必须复位，
    // 否则 loadMore/引用跳转再也翻不出这些新补的老消息。
    chatState.allLoaded = false;
    if (loadingEl) loadingEl.style.display = 'none';
    if (emptyEl) emptyEl.style.display = 'none';
    container.style.display = 'flex';
    container.innerHTML = '';
    renderChatMessages(msgs, 'append');
    if (!(window.__scrollLockUntil && Date.now() < window.__scrollLockUntil)) {
      container.scrollTop = container.scrollHeight;
    }
  } else {
    container.innerHTML = '';
    container.style.display = 'none';
    if (loadingEl) loadingEl.style.display = 'none';
    if (emptyEl) {
      emptyEl.innerHTML = '📭 暂无聊天记录';
      emptyEl.style.display = 'flex';
    }
  }
}

/**
 * 从服务器拉取一个会话的完整聊天记录并写入 IndexedDB
 * （原来只有「📥」按钮会做，现在打开客户时缓存为空会自动调这个）
 * @returns {Promise<boolean>} 是否拉到数据
 */
async function pullConversationFromServer(conversationId, signal) {
  if (!conversationId) return false;
  const data = await fetchAllChat(conversationId, signal ? { signal: signal } : undefined);
  if (!data || data.status !== 'success' || !data.messages || !data.messages.length) return false;

  const enriched = data.messages.map(msg => ({
    ...msg,
    // 与 cursor 通道共用同一个归档主键（无 msgid 时 srv-<行id>），
    // 否则同一条 DB 行会以两个主键进缓存，重绘时变成两条气泡。
    id: (window.MessageModel && typeof MessageModel.archiveKey === 'function')
      ? (MessageModel.archiveKey(msg) || msg.id)
      : (msg.msg_id || msg.id || `fetched_${Date.now()}_${Math.random().toString(36).substr(2, 6)}`),
    conversation_id: conversationId,
    timestamp: new Date(String(msg.time).replace(' ', 'T')).getTime(),
    recipient: RECIPIENT,
    source: 'pull',
    status: String(msg.role || '').toLowerCase() === 'user' ? 'received' : 'sent'
  }));
  await ChatDB.saveMessages(enriched);
  return true;
}

/**
 * 打开着的会话每 5 秒和服务器对一次，把漏掉的消息补进来
 * （WebSocket 偶尔会断，或消息是别的设备/AI 发的，靠这个兜底）
 *
 * Phase 33：登记到 AppTasks 统一调度 —— 隐藏页暂停、恢复可见立即补跑、
 * 同名任务不会并发重入；不再各自维护一个永不清理的 setInterval。
 */
let _chatAutoRefreshTimer = null;   // 兼容旧引用（已不再使用）

(function registerChatReconcileTask() {
  if (!window.AppTasks) return;
  AppTasks.register('chat-reconcile', {
    intervalMs: 5000,
    pauseWhenHidden: true,
    catchUpOnVisible: true,
    run: async function () {
      try {
        if (typeof selectedCustomer === 'undefined' || !selectedCustomer) return;
        if (!chatState.conversationId) return;
        if (chatState.loading) return;

        const conversationId = chatState.conversationId;
        const phone = chatIdOf(selectedCustomer.phone_number);
        const _conv = (typeof ConversationSession !== 'undefined') ? ConversationSession.get() : null;
        const stillCurrent = () => (typeof ConversationSession === 'undefined')
          || (ConversationSession.isCurrent(_conv) && ConversationSession.matchesPhone(phone));
        const data = await fetchAllChat(conversationId,
          (_conv && typeof ConversationSession !== 'undefined' && ConversationSession.signal(_conv))
            ? { signal: ConversationSession.signal(_conv) } : undefined);
        if (!stillCurrent()) return;
        if (!data || data.status !== 'success' || !data.messages || !data.messages.length) return;

        const cached = await ChatDB.getAllMessages(conversationId);
        if (!stillCurrent()) return;
        const have = new Set(cached.map(m => String(m.id)));
        const haveMsg = new Set(cached.map(m => String(m.msg_id || '')));
        const fresh = data.messages.filter(m => {
          const id = String(m.msg_id || m.id || '');
          return id && !have.has(id) && !haveMsg.has(id);
        });
        if (!fresh.length) return;

        // 客户在这几秒里切换了 → 丢弃
        if (!stillCurrent() || !selectedCustomer || chatIdOf(selectedCustomer.phone_number) !== phone) return;

        const enriched = fresh.map(msg => ({
          ...msg,
          id: (window.MessageModel && typeof MessageModel.archiveKey === 'function')
            ? (MessageModel.archiveKey(msg) || msg.id)
            : (msg.msg_id || msg.id || `fetched_${Date.now()}_${Math.random().toString(36).substr(2, 6)}`),
          conversation_id: conversationId,
          timestamp: new Date(String(msg.time).replace(' ', 'T')).getTime(),
          recipient: RECIPIENT,
          source: 'reconcile',
          status: String(msg.role || '').toLowerCase() === 'user' ? 'received' : 'sent'
        }));
        await ChatDB.saveMessages(enriched);
        if (!stillCurrent()) return;
        await fetchOfflineMessagesHandler(conversationId, phone);
      } catch (e) {
        /* 静默 */
      }
    }
  });
})();

function startChatAutoRefresh() {
  // 任务在脚本加载时已登记，由 AppTasks.startAll() 统一调度；保留此函数以兼容既有调用点。
  if (window.AppTasks && AppTasks.started) AppTasks.start('chat-reconcile');
}

/**
 * 后台静默补元数据：文件名 + 引用内容。
 * 这些字段经常是消息落库「之后」才补上的（UltraMsg 回调不带文件名、引用要单独写），
 * 而聊天面板读的是 IndexedDB 缓存 —— 旧缓存永远缺这些字段，所以换台设备/刷新都看不到。
 * 这里按会话拉一次「只有元数据」的轻量接口，补进缓存后自动重绘，不用再点 💾。
 */
const _metaSyncing = {};

async function syncChatMetadata(conversationId, phone, conv) {
  if (!conversationId || _metaSyncing[conversationId]) return;
  const live = () => (!conv || (typeof ConversationSession === 'undefined')
    || ConversationSession.isCurrent(conv));
  _metaSyncing[conversationId] = true;
  try {
    const resp = await apiFetch(
      `${CHAT_API_BASE}/db/chat_meta?conversation_id=${encodeURIComponent(conversationId)}`);
    const data = await resp.json();
    const rows = (data && data.status === 'success' && data.data) || [];
    if (!rows.length || !live()) return;

    const cached = await ChatDB.getAllMessages(conversationId);
    if (!live()) return;
    // 缓存里的 id 不一定等于数据库 id（实时推送保存的消息用的是微信/UltraMsg 的 id），
    // 所以三级匹配：数据库 id → msg_id → (时间+正文前缀)
    const byId = new Map(cached.map(m => [String(m.id), m]));
    const byMsgId = new Map();
    const byTimeText = new Map();
    const _sec = (t) => {
      const n = Number(t);
      if (!isFinite(n) || !n) return '';
      return String(Math.floor(n / 1000));     // 兼容毫秒/秒时间戳
    };
    cached.forEach(m => {
      if (m.msg_id) byMsgId.set(String(m.msg_id), m);
      const k = _sec(m.timestamp) + '|' + String(m.chat || '').slice(0, 40);
      if (!byTimeText.has(k)) byTimeText.set(k, m);
    });
    let changed = 0;

    for (const r of rows) {
      const cur = byId.get(String(r.id))
        || (r.msg_id ? byMsgId.get(String(r.msg_id)) : null)
        || byTimeText.get(String(r.time_sec || '') + '|' + String(r.chat_preview || ''));
      if (!cur) continue;                     // 只补已有缓存，不新增（避免和实时推送重复）
      const patch = {};
      if (!(cur.filename || '').trim() && r.filename) patch.filename = r.filename;
      if (!(cur.quoted_text || '').trim() && r.quoted_text) patch.quoted_text = r.quoted_text;
      if (!(cur.quoted_sender || '').trim() && r.quoted_sender) patch.quoted_sender = r.quoted_sender;
      if (Object.keys(patch).length) {
        await ChatDB.saveMessage(Object.assign({}, cur, patch));
        changed++;
      }
    }

    if (!changed) return;
    console.log(`[meta-sync] 补了 ${changed} 条记录的文件名/引用`);

    // 还停在这个客户身上就重绘一次
    if (live() && chatState.conversationId === conversationId &&
        selectedCustomer && chatIdOf(selectedCustomer.phone_number) === phone) {
      const msgs = await ChatDB.getMessages(conversationId, chatState.pageSize);
      if (!live() || chatState.conversationId !== conversationId) return;
      const container = document.getElementById('chatHistoryMessages');
      if (container && msgs.length) {
        container.innerHTML = '';
        renderChatMessages(msgs, 'append');
        container.scrollTop = container.scrollHeight;
      }
    }
  } catch (e) {
    console.debug('[meta-sync] 跳过:', e);
  } finally {
    delete _metaSyncing[conversationId];
  }
}

async function fetchOfflineMessagesHandler(conversationId, phone) {
  // 预加载已处理API调用，这里只检查IndexedDB并更新聊天面板
  try {
    if (!selectedCustomer || chatIdOf(selectedCustomer.phone_number) !== phone) return;

    const container = document.getElementById('chatHistoryMessages');
    if (!container) return;
    // 注意：这里不能因为 display:none 就 return。
    // 首次加载失败时容器会被隐藏，5 秒后的 reconcile 即使已经从服务器
    // 拉到数据，也会因为隐藏永远不重绘（面板卡在“加载失败”）。

    const existingIds = new Set();
    const existingClientIds = new Set();
    Array.from(container.querySelectorAll('.chat-bubble-row')).forEach(el => {
      if (el.dataset.msgId) existingIds.add(String(el.dataset.msgId));
      if (el.dataset.msgIdReal === '1' && el.dataset.msgId) existingIds.add(String(el.dataset.msgId));
      if (el.dataset.clientId) existingClientIds.add(String(el.dataset.clientId));
    });
    const cached = await ChatDB.getMessages(conversationId, 100);
    // Phase 34.3：await 期间切换了客户 → 不得再把旧会话消息追加到新窗口
    if (!selectedCustomer || chatIdOf(selectedCustomer.phone_number) !== phone) return;
    if (typeof ConversationSession !== 'undefined'
        && !ConversationSession.matchesPhone(phone)) return;
    // 身份判定必须同时看 msg_id 和 client_id：同一条消息在缓存里可能还带着
    // 本地主键（local_/file_/srv-），只看 msgId 会把它再画一遍。
    const newMsgs = cached.filter(m => {
      if (existingIds.has(String(m.id || ''))) return false;
      if (m.msg_id && existingIds.has(String(m.msg_id))) return false;
      if (m.client_id && existingClientIds.has(String(m.client_id))) return false;
      return true;
    });

    if (newMsgs.length > 0) {
      // 之前可能停在“加载失败/暂无记录”的隐藏态：有数据就必须恢复显示
      container.style.display = 'flex';
      const _empty = document.getElementById('chatHistoryEmpty');
      const _loading = document.getElementById('chatHistoryLoading');
      if (_empty) _empty.style.display = 'none';
      if (_loading) _loading.style.display = 'none';
      const _loadMore = document.getElementById('chatLoadMore');
      if (_loadMore) _loadMore.style.display = 'none';
      renderChatMessages(newMsgs, 'append');
      container.scrollTop = container.scrollHeight;
    }
  } catch (e) {
    console.error('[离线消息] 更新聊天面板失败:', e);
  }
}

async function loadMoreChatHistory() {
  if (chatState.loading || chatState.allLoaded || !chatState.conversationId) return;

  chatState.loading = true;
  const loadMoreEl = document.getElementById('chatLoadMore');
  if (loadMoreEl) loadMoreEl.style.display = 'flex';

  try {
    if (chatState.hasMoreLocal) {
      const olderMessages = await ChatDB.getMessages(
        chatState.conversationId,
        chatState.pageSize,
        chatState.oldestTimestamp
      );
      if (olderMessages.length > 0) {
        chatState.oldestTimestamp = olderMessages[0].timestamp;
        chatState.hasMoreLocal = olderMessages.length >= chatState.pageSize;
        renderChatMessages(olderMessages, 'prepend');
      } else {
        chatState.hasMoreLocal = false;
      }
    }

    if (!chatState.hasMoreLocal) {
      chatState.allLoaded = true;
    }
  } catch (err) {
    console.error('加载更多失败:', err);
  } finally {
    chatState.loading = false;
    if (loadMoreEl) loadMoreEl.style.display = 'none';
  }
}

function renderChatMessages(messages, mode) {
  const container = document.getElementById('chatHistoryMessages');
  const oldScrollHeight = container.scrollHeight;
  const fragment = document.createDocumentFragment();

  // 统一按「消息时间」升序渲染。
  // 之前直接按数组顺序画，缓存/服务器/WebSocket 三路来源顺序不一致时，
  // 就会出现"新消息跑到上面、旧消息掉到下面"的错乱。
  messages = (messages || []).slice().sort((a, b) => {
    const ta = Date.parse(a.time || a.message_time || '') || Number(a.timestamp) || 0;
    const tb = Date.parse(b.time || b.message_time || '') || Number(b.timestamp) || 0;
    if (ta !== tb) return ta - tb;
    const ia = Number(a.id), ib = Number(b.id);
    if (!Number.isNaN(ia) && !Number.isNaN(ib) && ia !== ib) return ia - ib;
    return String(a.id || '').localeCompare(String(b.id || ''));
  });

  // ===== 渲染前统一交给 MessageStore =====
  // 负责：recipient 隔离、同 msgid 去重、不同 msgid 保留、
  // 本地乐观消息 + 服务端回显合并、无 id 的真实消息不误删。
  if (window.MessageStore && typeof MessageStore.merge === 'function') {
    messages = MessageStore.merge(messages,
      (typeof RECIPIENT !== 'undefined' ? RECIPIENT : ''));
  }

  messages.forEach(msg => {
    const isReceived = msg.role === 'user';
    const rowClass = isReceived ? 'received' : 'sent';
    // 收到的消息都要有头像：群成员用发送者名字首字母，单聊/频道用客户名（没名字用手机号）
    // UltraMsg 不给真实头像，所以用「首字符 + 固定颜色」的生成式头像区分来源。
    const _senderRaw = (msg.sender_name || '').trim();
    let avatarIcon = isReceived ? '👤' : '💼';
    let avatarStyle = '';
    let avatarTitle = '';
    if (isReceived) {
      const _label = getAvatarLabel(msg.phone_number, _senderRaw);
      const _palette = ['#6366f1', '#0ea5e9', '#10b981', '#f59e0b', '#ef4444',
                        '#8b5cf6', '#14b8a6', '#ec4899', '#84cc16', '#f97316'];
      let _h = 0;
      const _seed = String(msg.phone_number || _label);
      for (let _i = 0; _i < _seed.length; _i++) _h = (_h * 31 + _seed.charCodeAt(_i)) % 997;
      avatarIcon = escapeHtml(getAvatarChar(msg.phone_number, _senderRaw));
      avatarTitle = _label ? ` title="${escapeHtml(_label)}"` : '';
      avatarStyle = `background:${_palette[_h % _palette.length]};color:#fff;` +
                    `font-weight:600;font-size:15px;display:flex;align-items:center;` +
                    `justify-content:center;border-radius:50%;`;
    }

    const row = document.createElement('div');
    const isRevoked = msg.revoked === true;
    row.className = `chat-bubble-row ${rowClass}${isRevoked ? ' revoked' : ''}`;
    row.dataset.msgId = msg.msg_id || msg.id || '';
    // 发送方稳定身份：多路推送靠它精确合并（见 websocket.js reconcileChatRows）
    row.dataset.clientId = msg.client_id || '';
    // 只有真的拿到了服务端消息 ID 才标记（msg.id 可能只是本地生成的主键）；
    // websocket.js 的实时去重靠这个标记判断「这条是否已经被服务端确认」。
    row.dataset.msgIdReal = msg.msg_id ? '1' : '';
    row.dataset.dbId = msg.id || '';
    // 渲染时间戳：WebSocket 回推同一条时用它做「15 秒内同内容」去重
    row.dataset.ts = String(Date.now());
    // 消息本身的真实时间（用于「按时间排序」，和到达时间不是一回事）
    row.dataset.msgTime = String(
      chatTimeMs(msg.time || msg.message_time || msg.timestamp) || 0);
    // 原始消息文本（点「引用」时用它，避免把气泡里的按钮/翻译文字一起抓走）
    row.dataset.chatText = msg.chat || '';
    // 原始文件名（有名字的优先保留，媒体去重时用它判断该留哪条）
    row.dataset.filename = msg.filename || '';
    // 消息方向：媒体去重时只合并同一侧的消息（避免误删客户刚发的那条）
    row.dataset.role = rowClass === 'received' ? 'user' : 'ai';
    // 媒体类型：图片/视频/文件去重时必须同类型，否则名片会被视频回显误删
    row.dataset.mediaKind = mediaKindOf(msg.chat || '', msg.filename || '');
    // 本地乐观消息：等回显到达时用它升级原气泡，而不是再加一条
    row.dataset.local = msg.local ? '1' : '';

    let bubbleContent = '';
    let mediaUrl = '';
    let mediaCaption = '';   // 图片/视频/文件自带的说明文字（入库时拼在 URL 后面，第二行起）
    let inlineQuote = '';   // 正文里自带的 WhatsApp 文本引用块（以 "> " 开头的那几行）
    // 先 trim 再判断：后端偶尔会把地址写成「地址 + 换行」，带换行时 $ 结尾匹配不到，
    // 整条会被当成文字消息，界面上就出现一条裸 URL 气泡（客户其实只收到图片）。
    const _chatRaw = String(msg.chat || '').trim();
    const _nameMedia = /\.(jpg|jpeg|png|gif|webp|bmp|heic|mp4|mov|webm|pdf|docx?|xlsx?|pptx?|zip)$/i
      .test(String(msg.filename || '').trim());
    if (isRevoked) {
      bubbleContent = '你撤回了一条消息';
    } else if (isMediaUrl(_chatRaw)
               || (_nameMedia && /^https?:\/\//i.test(_chatRaw))) {
      // 图片 / 视频 / PDF / 文件统一交给 media-viewer 渲染（气泡生成后再填充）
      // 名片这类被 UltraMsg 转存到 S3 的链接，先换回我们自己的地址
      // 说明文字（caption）存在地址的下一行，必须拆开，否则整串当 URL 会渲染成文件卡片
      const _mc = splitMediaChat(_chatRaw);
      mediaUrl = resolveMediaUrl(_mc.url);
      mediaCaption = _mc.caption;
    } else {
      const _split = splitLeadingQuote(msg.chat);
      // 引用条开头的 "Customer:" 换成客户真实称呼（没名字就用手机号）
      inlineQuote = localizeQuoteLabel(_split.quote, msg.phone_number);
      bubbleContent = escapeHtml(_split.body);
    }

    // 格式化时间
    const timeStr = msg.time ? formatMessageTime(msg.time) : '';

    // 群聊：显示具体发送者名字（后端 sender_name 字段，私聊为空）
    const senderName = (msg.sender_name || '').trim();
    const senderHtml = senderName
      ? `<div class="chat-sender-name">${escapeHtml(senderName)}</div>`
      : '';

    // 引用消息：优先用数据库里的 quoted_text，其次用正文里的 "> " 引用块
    // 兜一层「引用覆盖表」：本地缓存里的老消息没有引用字段，
    // 但服务器 /db/chat_history 有，打开会话时会拉一次覆盖它（见 QUOTE_OVERLAY）
    let quotedText = (msg.quoted_text || '').trim();
    let quotedSenderRaw = (msg.quoted_sender || '').trim();
    // 缓存里可能存的是一条 msgid（true_xxx / false_xxx）——那等于没解析成功，
    // 当成「没有引用文字」处理，去覆盖表里取服务器还原后的值。
    const _isRawId = /^(true|false)_/.test(quotedText);
    if (!quotedText || _isRawId) {
      const _ov = _quoteFromOverlay(msg);
      if (_ov && _ov.text) {
        quotedText = _ov.text;
        quotedSenderRaw = quotedSenderRaw || _ov.sender || '';
      } else if (_isRawId) {
        quotedText = '';   // 服务器也没解析出来 → 宁可不显示，也不要露出 id
      }
    }
    const _isImgQuoteLabel = function (label) {
      return /^(图片|照片|image|photo|img)$/i.test(String(label || '').trim());
    };
    const quotedSender = (quotedSenderRaw || '').trim();
    const quotedMsgid = String(msg.quoted_msgid || '').trim();
    const quoteBody = quotedText || inlineQuote;
    // 引用的是图片/视频/文件时，n8n 存的是 "[图片] https://..."：
    // 拆出标签和地址，引用条里画缩略图，而不是把那串文字直接怼出来
    let quoteLabel = '';
    let quoteMedia = '';
    let quoteTextOnly = quoteBody;
    const _qm = /^\[([^\]]+)\]\s*(https?:\/\/\S+)?\s*$/.exec(quoteBody);
    if (_qm) {
      quoteLabel = _qm[1];
      quoteMedia = (_qm[2] || '').trim();
      quoteTextOnly = '';
    }
    const _isImgQuote = _isImgQuoteLabel(quoteLabel) || /\.(jpg|jpeg|png|gif|webp|bmp|heic)$/i.test(quoteMedia);
    const quoteInner = quoteMedia
      ? (_isImgQuote
          ? `<img class="chat-quote-thumb" src="${escapeHtml(quoteMedia)}" alt="${escapeHtml(quoteLabel)}">`
          : `<div class="chat-quote-text">${escapeHtml('[' + quoteLabel + ']')}</div>`)
      : `<div class="chat-quote-text">${escapeHtml(quoteTextOnly || quoteBody)}</div>`;
    const quotedHtml = (quoteBody || quoteMedia)
      ? `<div class="chat-quote" data-quote-jump="1" data-quoted-msgid="${escapeHtml(quotedMsgid)}" title="点击跳到原消息">` +
        (quotedSender ? `<div class="chat-quote-name">${escapeHtml(quotedSender)}</div>` : '') +
        quoteInner + `</div>`
      : '';

    const _reaction = String(msg.reaction || '').trim();
    const _reactionHtml = _reaction
      ? `<span class="chat-reaction" title="客户表情">${escapeHtml(_reaction)}</span>` : '';

    row.innerHTML = `
      <div class="chat-avatar"${avatarStyle ? ` style="${avatarStyle}"` : ''}${avatarTitle}>${avatarIcon}</div>
      <div class="chat-bubble-wrapper">
        ${senderHtml}
        <div class="chat-bubble">${quotedHtml}<div class="chat-bubble-text">${bubbleContent}</div>${_reactionHtml}</div>
        ${timeStr ? `<div class="chat-time">${timeStr}</div>` : ''}
      </div>
    `;

    // 引用条 → 点击跳到原消息
    const _quoteEl = row.querySelector('.chat-quote[data-quote-jump]');
    if (_quoteEl) {
      _quoteEl.addEventListener('click', (e) => {
        e.stopPropagation();
        const _qid = _quoteEl.getAttribute('data-quoted-msgid') || quotedMsgid || '';
        Promise.resolve(jumpToQuotedMessage(row, quoteBody, _qid))
          .catch((err) => console.error('[引用跳转] 失败', err));
      });
    }

    if (mediaUrl) {
      // 文件名优先取数据库 filename；没有就用这条消息自己的说明文字
      // （我们发文件时文件名就是说明文字，客户发文件时 n8n 也把它拼在地址后面）。
      // trustName=true 表示名字和链接来自同一条消息，可以直接用它判断文件类型。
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
      // 完全没名字（UltraMsg 回调不带文件名）→ 向服务器查一次真实文件名
      if (!_mediaName) resolveMissingFilename(row, msg);
    } else if (!isRevoked) {
      // 长消息（比如感谢信）折叠显示
      applyLongMessageCollapse(row.querySelector('.chat-bubble'));

      // 文字消息（客户发来的 + 我方发出的）都加「译」按钮
      attachTranslate(row, msg);
    }
    fragment.appendChild(row);
  });

  if (mode === 'prepend') {
    container.insertBefore(fragment, container.firstChild);
    container.scrollTop = container.scrollHeight - oldScrollHeight;
  } else {
    container.appendChild(fragment);
  }

  // 不管从哪条路进来（缓存/服务器/WebSocket/离线队列），最后统一按时间重排一次，
  // 保证「晚到的旧消息」也会回到它该在的位置，而不是堆在底部。
  if (mode !== 'prepend') sortChatHistoryDom();
  if (mode !== 'prepend') dedupeChatHistoryDom();
  if (mode !== 'prepend') hideVideoEchoDuplicates();
  // 图片/文件也有同样的回显重复：我们自己发的那条（带 .png / 文件名）
  // 和 UltraMsg 回显的 S3 无后缀链接，必须在每次追加后都合并一次。
  if (mode !== 'prepend') dedupeSameMedia();
  // 回显可能比本地原图晚 1~5 秒到达；再延迟清理一次，避免“先渲染两条”。
  if (mode !== 'prepend') {
    setTimeout(function () { try { dedupeSameMedia(); } catch (e) {} }, 1500);
    setTimeout(function () { try { dedupeSameMedia(); } catch (e) {} }, 4000);
  }
}

/**
 * 视频回显去重：
 *   视频通过 UltraMsg 发出后，UltraMsg 会把它转存到 S3 并回显一条「无扩展名」的链接，
 *   而我们自己也会记一条 .mp4 的地址。两条其实是同一个视频 → 聊天里会出现两个视频气泡。
 *   规则：若同一客户先有 .mp4 记录，那么它之后 60 秒内出现的「无扩展名 S3 链接」
 *        判定为同一条视频的回显，直接隐藏。
 *   （名片图片是 S3 无扩展名、但出现在视频之前，不受影响）
 */
function _rowMediaKind(el) {
  if (!el) return 'unknown';
  let kind = el.dataset.mediaKind;
  if (!kind) {
    kind = mediaKindOf(el.dataset.chatText || '', el.dataset.filename || '');
    el.dataset.mediaKind = kind;
  }
  return kind;
}

/**
 * 两条 DOM 行是否可证明是同一条消息。
 * 只认稳定身份：相同 client_id，或相同真实 msg_id。
 * 绝不使用「同内容 + 时间窗 + 文件名有无」猜测——那会把客户刚发来的
 * 媒体误当成我方回显删掉（库里有、界面永远看不到）。
 */
function _sameMessageIdentity(a, b) {
  if (!a || !b || a === b) return false;
  const ca = String(a.dataset.clientId || '').trim();
  const cb = String(b.dataset.clientId || '').trim();
  if (ca && cb && ca === cb) return true;
  const ma = a.dataset.msgIdReal === '1' ? String(a.dataset.msgId || '').trim() : '';
  const mb = b.dataset.msgIdReal === '1' ? String(b.dataset.msgId || '').trim() : '';
  if (ma && mb && ma === mb) return true;
  return false;
}

function _isNamedMediaRow(el) {
  if (!el) return false;
  if ((el.dataset.filename || '').trim()) return true;
  const txt = String(el.dataset.chatText || '').split('\n')[0];
  return /\.(jpg|jpeg|png|gif|webp|bmp|heic|mp4|mov|webm|pdf|ogg|mp3|m4a)$/i.test(txt);
}

function hideVideoEchoDuplicates() {
  const container = document.getElementById('chatHistoryMessages');
  if (!container) return;
  const rows = Array.prototype.slice.call(
    container.querySelectorAll('.chat-bubble-row'));
  if (rows.length < 2) return;

  let removed = 0;
  rows.forEach(function (el) {
    if (!el.parentNode) return;
    const txt = String(el.dataset.chatText || '').trim();
    if (!isUltraMsgEchoUrl(txt)) return;
    if ((el.dataset.filename || '').trim()) return;
    if (_rowMediaKind(el) !== 'unknown') return;
    // 只有能证明「同一条消息」时才隐藏；没有 client_id/msg_id 一律保留。
    const original = rows.find(function (other) {
      return other !== el && other.parentNode
        && _isNamedMediaRow(other) && _sameMessageIdentity(el, other);
    });
    if (original) {
      el.remove();
      removed++;
    }
  });
  if (removed) console.log('[聊天] 隐藏视频回显重复气泡 ' + removed + ' 条');
  dedupeSameMedia();
}

/**
 * 同一条媒体消息出现多次（我们自己写的 + UltraMsg 回显），只保留一条：
 *   · 同一个 URL，15 分钟内出现多次 → 只留一条
 *   · 优先保留「有文件名」的那条（否则卡片会显示成「文件」）
 */
function dedupeSameMedia() {
  const container = document.getElementById('chatHistoryMessages');
  if (!container) return;
  const rows = Array.prototype.slice.call(
    container.querySelectorAll('.chat-bubble-row'));
  if (rows.length < 2) return;

  const groups = {};
  rows.forEach(function (el) {
    const txt = String(el.dataset.chatText || '').trim();
    if (!/^https?:\/\//i.test(txt)) return;
    const key = txt.split('?')[0];
    (groups[key] = groups[key] || []).push(el);
  });

  const WINDOW = 15 * 60 * 1000;
  let removed = 0;
  Object.keys(groups).forEach(function (k) {
    const list = groups[k];
    if (list.length < 2) return;
    list.sort(function (a, b) {
      const fa = (a.dataset.filename || '').trim() ? 1 : 0;
      const fb = (b.dataset.filename || '').trim() ? 1 : 0;
      if (fa !== fb) return fb - fa;               // 有文件名的排前面
      return (Number(a.dataset.msgTime) || 0) - (Number(b.dataset.msgTime) || 0);
    });
    const keep = list[0];
    const keepTime = Number(keep.dataset.msgTime) || 0;
    const keepId = String(keep.dataset.msgId || '').trim();
    for (let i = 1; i < list.length; i++) {
      // 两条都有真实 msgid 且不同 → 是同一媒体的两条独立消息，绝不能合并。
      const otherId = String(list[i].dataset.msgId || '').trim();
      if (keepId && otherId && keepId !== otherId) continue;
      // 两边都没有 id、也都不是本地乐观消息 → 无法证明是回显，保留两条。
      const keepLocal = keep.dataset.local === '1' || /^(local_|img_|file_)/.test(keepId);
      const otherLocal = list[i].dataset.local === '1' || /^(local_|img_|file_)/.test(otherId);
      if (!keepId && !otherId && !keepLocal && !otherLocal) continue;
      const t = Number(list[i].dataset.msgTime) || 0;
      if (keepTime && t && Math.abs(t - keepTime) <= WINDOW) {
        list[i].remove();
        removed++;
      }
    }
  });
  if (removed) console.log('[聊天] 合并重复媒体气泡 ' + removed + ' 条');

  // ===== 第二遍：UltraMsg 回显造成的「图片 + 文件」重复 =====
  // 我们自己记一条（有文件名），UltraMsg 又回显一条（S3 链接、没文件名），
  // 两条 URL 不同，上面的按 URL 去重抓不到。这里按「同一方 + 时间相近 + 都是媒体」
  // 再合并一次：保留有文件名的那条，另一条删掉。
  const left = Array.prototype.slice.call(
    container.querySelectorAll('.chat-bubble-row')).filter(function (el) {
    return /^https?:\/\//i.test(String(el.dataset.chatText || '').trim());
  });
  let removed2 = 0;
  const NEAR = 10 * 1000;  // 10 秒内的同侧媒体视为同一条（UltraMsg 回显通常 1~5 秒）
  for (let i = 0; i < left.length; i++) {
    const a = left[i];
    if (!a.parentNode) continue;
    const ta = Number(a.dataset.msgTime) || 0;
    if (!ta) continue;
    for (let j = i + 1; j < left.length; j++) {
      const b = left[j];
      if (!b.parentNode) continue;
      const tb = Number(b.dataset.msgTime) || 0;
      if (!tb) continue;
      if (Math.abs(tb - ta) > NEAR) break;
      const sameSide = String(a.dataset.role || '') === String(b.dataset.role || '');
      const fa = (a.dataset.filename || '').trim();
      const fb = (b.dataset.filename || '').trim();
      if (!sameSide) continue;
      // 只有稳定身份相同（client_id / 真实 msg_id）才可能是同一条的回显；
      // 没有身份证据就保留两条，宁可多一条也不误删客户媒体。
      if (!_sameMessageIdentity(a, b)) continue;
      // 类型不同 → 一定是两条独立媒体（典型：名片图片 + 案例视频），
      // 不能因为时间相近就把其中一条当回显删掉。
      const ka = _rowMediaKind(a);
      const kb = _rowMediaKind(b);
      if (ka !== 'unknown' && kb !== 'unknown' && ka !== kb) continue;
      // 两条都有真实 msgid 且不同 → 是两条独立媒体，不能按回显合并。
      const ida = String(a.dataset.msgId || '').trim();
      const idb = String(b.dataset.msgId || '').trim();
      if (ida && idb && ida !== idb) continue;
      // ① 一个有文件名一个没有 → 删掉没名字的（UltraMsg 回显）。
      //    但「没名字」的那条必须在后面：回显只会出现在发送之后，
      //    早于原图的无名媒体是另一条消息（例如先发名片、后发视频）。
      if (fa && !fb) {
        if (tb < ta) continue;
        b.remove(); removed2++; break;
      }
      if (fb && !fa) {
        if (ta < tb) continue;
        a.remove(); removed2++; break;
      }
      // ② 两个都没有名字：看链接有没有扩展名。
      //    我们自己 nginx 的链接带 .png/.mp4，UltraMsg 回显的 S3 链接没有后缀，
      //    所以「有后缀的那条」才是原图，没有后缀的是回显 → 删掉。
      if (!fa && !fb) {
        const EXT = /\.(jpg|jpeg|png|gif|webp|bmp|heic|mp4|mov|webm|pdf|ogg|mp3)$/i;
        const ea = EXT.test(String(a.dataset.chatText || '').split('\n')[0]);
        const eb = EXT.test(String(b.dataset.chatText || '').split('\n')[0]);
        if (ea && !eb) { b.remove(); removed2++; break; }
        if (eb && !ea) { a.remove(); removed2++; break; }
      }
    }
  }
  if (removed2) console.log('[聊天] 合并回显媒体 ' + removed2 + ' 条');

  // ===== 第三遍：跨 URL 的 S3 回显 =====
  // UltraMsg 会把我们发的媒体另存成一条无扩展名 S3 链接，和发送时的 URL 不同。
  // 只认稳定身份：回显行与原图行必须共享 client_id 或真实 msg_id。
  // 不再用「60 秒内同侧有带 filename 的媒体」猜测——那会误删客户刚发来的图片。
  const remaining = Array.prototype.slice.call(
    container.querySelectorAll('.chat-bubble-row'));
  const originals = remaining.map(function (el) {
    return {
      el: el,
      filename: (el.dataset.filename || '').trim(),
    };
  }).filter(function (o) { return o.el.parentNode && o.filename; });
  let removed3 = 0;
  remaining.forEach(function (el) {
    if (!el.parentNode) return;
    const url = String(el.dataset.chatText || '').trim();
    if (!isUltraMsgEchoUrl(url)) return;
    const best = originals.find(function (o) {
      return o.el !== el && o.el.parentNode && _sameMessageIdentity(el, o.el);
    });
    if (best) {
      el.remove();
      removed3++;
    }
  });
  if (removed3) console.log('[聊天] 隐藏 S3 回显 ' + removed3 + ' 条');
}

/* ==================== 聊天消息时间解析 + DOM 排序 ==================== */

/** 把各种时间格式统一成毫秒时间戳（解析不出来返回 0） */
function chatTimeMs(v) {
  if (v === null || v === undefined || v === '') return 0;
  if (typeof v === 'number') return v > 1e12 ? v : v * 1000;
  if (v instanceof Date) return v.getTime();
  let s = String(v).trim();
  if (!s) return 0;
  if (/^\d{10}$/.test(s)) return Number(s) * 1000;      // 秒级时间戳
  if (/^\d{13}$/.test(s)) return Number(s);             // 毫秒时间戳
  s = s.replace(/\s+/, 'T').replace(/\.\d+$/, '');      // "2026-11-03 17:08:00.123" → ISO
  let t = Date.parse(s);
  if (!Number.isNaN(t)) return t;
  t = Date.parse(s.replace('T', ' '));                  // 兜底：还原空格格式
  return Number.isNaN(t) ? 0 : t;
}

/**
 * 按 data-msg-time 重排聊天区的消息 DOM。
 * 没有任何变化时不动 DOM（避免滚动跳动、避免打断选中）。
 */
function sortChatHistoryDom() {
  const container = document.getElementById('chatHistoryMessages');
  if (!container) return;
  const rows = Array.prototype.slice.call(
    container.querySelectorAll('.chat-bubble-row'));
  if (rows.length < 2) return;

  const FALLBACK = 8.64e15;   // 没有时间的消息排最后（保持原有相对顺序）
  const keyed = rows.map(function (el, i) {
    const t = Number(el.dataset.msgTime) || 0;
    return {
      el: el,
      i: i,
      t: t > 0 ? t : FALLBACK + i,
      id: Number(el.dataset.dbId) || 0,
    };
  });
  keyed.sort(function (a, b) {
    if (a.t !== b.t) return a.t - b.t;
    if (a.id !== b.id) return a.id - b.id;
    return a.i - b.i;
  });

  let changed = false;
  for (let i = 0; i < keyed.length; i++) {
    if (rows[i] !== keyed[i].el) { changed = true; break; }
  }
  if (!changed) return;

  const nearBottom = container.scrollHeight - container.scrollTop - container.clientHeight < 120;
  const frag = document.createDocumentFragment();
  keyed.forEach(function (k) { frag.appendChild(k.el); });
  container.appendChild(frag);
  if (nearBottom) container.scrollTop = container.scrollHeight;
}

/**
 * 聊天区 DOM 去重：同一条消息可能被「WebSocket 推送」和「服务器/缓存拉取」
 * 各画了一次（两次的 id 不一样），结果气泡出现两遍。
 *
 * 判定为同一条的条件（三个都满足）：
 *   · 同角色（都是我方 / 都是客户）
 *   · 文本完全相同
 *   · 时间在同一分钟内
 * 保留「有真实 msg_id」的那条（没有 msgid 的通常是本地回显），删掉重复的。
 */
function dedupeChatHistoryDom() {
  const container = document.getElementById('chatHistoryMessages');
  if (!container) return;

  // 规则只有一份：websocket.js 的 reconcileChatRows（含"同 msgid"与"无 id 推送副本"两条合并规则）。
  // 这里保留同名函数，只做转发，避免两条路径各写一套去重逻辑又逐渐跑偏。
  if (typeof reconcileChatRows === 'function') {
    reconcileChatRows();
    return;
  }

  const rows = Array.prototype.slice.call(
    container.querySelectorAll('.chat-bubble-row'));
  if (rows.length < 2) return;

  // 兜底（websocket.js 未加载时）：只合并同一真实 msgid
  const seen = {};
  let removed = 0;
  rows.forEach(function (el) {
    const id = String(el.dataset.msgId || '').trim();
    if (!id) return;
    if (seen[id]) {
      if (el.parentNode) { el.parentNode.removeChild(el); removed++; }
      return;
    }
    seen[id] = true;
  });
  if (removed) console.log('[聊天] 移除同 msgid 重复气泡 ' + removed + ' 条');
}

// ===== 客户消息翻译 =====
const TRANSLATE_CACHE = {};

/**
 * 点击引用条 → 跳到被引用的那条消息并高亮
 * 数据库里没有 quoted_msgid，只能按引文内容在已加载的聊天里往前找；
 * 找不到（原消息在更早分页）就提示，不静默失败。
 */
/**
 * 点击引用条 → 跳到被引用的那条消息并高亮
 *
 * 难点：数据库里没有 quoted_msgid，只能靠引文内容反查。
 *   · 文字引用  → 按文本匹配
 *   · 图片/视频/文件引用 → 引文是 "📸 Photo" / "🎬 Video" / 文件名，
 *     跟原消息的 URL 对不上，必须按「媒体类型 + 最近位置」找。
 */
async function jumpToQuotedMessage(fromRow, quoteText, quotedMsgid) {
  const target = String(quoteText || '').trim();
  if (!target) return;

  const container = document.getElementById('chatHistoryMessages');
  if (!container) return;

  const norm = (v) => String(v || '')
    .replace(/^\s*(user|ai|assistant|customer):\s*/i, '')
    .replace(/\s+/g, ' ')
    .trim()
    .toLowerCase();

  let rows = Array.from(container.querySelectorAll('.chat-bubble-row'));
  let idx = rows.indexOf(fromRow);

  const focus = (r) => {
    r.scrollIntoView({ behavior: 'smooth', block: 'center' });
    r.classList.add('chat-jump-target');
    setTimeout(() => r.classList.remove('chat-jump-target'), 2000);
    return true;
  };
  const findById = (qid) => rows.find((r) =>
    String(r.dataset.msgId || '') === qid || String(r.dataset.dbId || '') === qid);

  // 1) 有真实 quoted_msgid：只按 id 定位，绝不回退到文本猜。
  //    目标可能还在更早分页里（例如 14:06 的文件），先按需加载更多。
  const _qid = String(quotedMsgid || '').trim();
  if (_qid) {
    let hit = findById(_qid);
    if (hit) return focus(hit);

    // 自动往上翻，直到找到或被加载完。
    // 注意：不能只信 chatState.allLoaded —— 用户可能在上次缓存还没补全时
    // 触发过一次 loadMore，把 allLoaded 永久置 true；之后服务器补回来的
    // 更早消息就再也翻不出来（引用 13:48 的文件跳到 14:08 就是这个原因）。
    for (let guard = 0; guard < 20; guard++) {
      if (typeof loadMoreChatHistory !== 'function') break;
      if (typeof chatState !== 'undefined') {
        chatState.allLoaded = false;
        if (!chatState.hasMoreLocal) chatState.hasMoreLocal = true; // 强制探一次
      }
      const before = rows.length;
      try {
        await loadMoreChatHistory();
      } catch (e) { break; }
      rows = Array.from(container.querySelectorAll('.chat-bubble-row'));
      idx = rows.indexOf(fromRow);
      hit = findById(_qid);
      if (hit) return focus(hit);
      if (rows.length === before) break;
    }

    // 明确知道被引用的是哪一条，但当前记录里没有：不能拿同名文件/同文本猜。
    if (typeof showAiSwitchToast === 'function') {
      showAiSwitchToast('被引用的原消息不在已加载的聊天记录里，请往上翻加载更多后再试');
    }
    return;
  }

  // ---------- 以下只给「老数据没有 quoted_msgid」兜底 ----------
  // 群聊引用会带发送者前缀，例如 "MIKE: shadow test"。
  // 先按完整引文找，再尝试去掉前缀后的正文。
  const needle = norm(target);
  const needleVariants = [needle];
  const stripped = norm(target.replace(/^[^:\n]{1,40}:\s*/, ''));
  if (stripped && stripped !== needle) needleVariants.push(stripped);
  const textHit = (r) => {
    // 只比「这条消息自己的正文」，不能把气泡里的引用块也算进来。
    // 否则：A 引用某文件 → B 再引用同一文件时，B 的正文里带着
    // "> *Me*: 📄 xxx.pdf"，会被当成原消息，跳到 A 的位置。
    const raw = String(r.dataset.chatText || '');
    const own = raw ? splitLeadingQuote(raw).body : '';
    const txt = norm(own || (raw ? '' : r.textContent) || '');
    if (!txt) return false;
    return needleVariants.some((n) => {
      const short = n.slice(0, 60);
      return txt === n || txt.includes(short) || n.startsWith(txt.slice(0, 60));
    });
  };
  const textCandidates = [];
  for (let i = idx - 1; i >= 0; i--) {
    if (textHit(rows[i])) textCandidates.push(rows[i]);
  }
  if (textCandidates.length) {
    // 引用的通常是对方消息；带 "MIKE: ..." 前缀时，优先跳对方角色。
    const hasSenderPrefix = /^\s*(?:>\s*)?\*?[^*:\n]{1,40}\*?\s*:/.test(target);
    if (hasSenderPrefix) {
      // 引用条前缀说明「这句是谁说的」：
      //   "Me: ..." / "我: ..."        → 是我们自己发的（role=ai）
      //   "Customer:" / 客户名 / 群成员 → 客户侧（role=user）
      // 以前一律当成"对方说的"，所以引用自己发出的消息永远跳不过去。
      const wantRole = (typeof quotePrefixSide === 'function') ? quotePrefixSide(target) : '';
      if (wantRole) {
        const expected = textCandidates.find((r) => r.dataset.role === wantRole);
        if (expected) return focus(expected);
        // 明确是某一侧但没找到（例如我方消息还没落库）→ 交给后面的兜底，别直接放弃
      } else {
        const fromRole = String(fromRow.dataset.role || '');
        const expectedRole = fromRole === 'user' ? 'ai' : 'user';
        const expected = textCandidates.find((r) => r.dataset.role === expectedRole);
        if (expected) return focus(expected);
      }
    }
    const userHit = textCandidates.find((r) => r.dataset.role === 'user');
    return focus(userHit || textCandidates[0]);
  }

  // ---------- 1.5) 引文里带 URL → 直接按 URL 找 ----------
  // 图片/文件的引用条现在存的是 "[图片] http://...xxx.png"，
  // 直接比 URL 最准，不依赖媒体类型 class / 文件名解析。
  const _urlMatch = target.match(/https?:\/\/[^\s)]+/i);
  if (_urlMatch) {
    const _want = _urlMatch[0].split('?')[0].replace(/[.,;]+$/, '');
    for (let i = idx - 1; i >= 0; i--) {
      const _ct = String(rows[i].dataset.chatText || '').split('?')[0].trim()
        .replace(/[.,;]+$/, '');
      // 只和「本身也是 URL」的正文比。
      // 不能写成 _want.includes(_ct)：客户发一句 "4"，而 URL 里恰好有 "4"，
      // 就会把 "4" 当成原消息跳过去（之前就是这么跳错的）。
      if (_ct.startsWith('http') && (_ct === _want || _ct.includes(_want) || _want.includes(_ct))) {
        return focus(rows[i]);
      }
    }
  }

  // ---------- 2) 媒体引用 ----------
  // 引用条里的媒体类型（UltraMsg / 我们拼的文案）
  const quoteLow = target.toLowerCase();
  let kind = '';
  if (/photo|image|图片|📸|📷|🖼/.test(quoteLow)) kind = 'image';
  else if (/video|视频|🎬|▶/.test(quoteLow)) kind = 'video';
  else if (/\.pdf|document|file|文件|📄|📎/.test(quoteLow)) kind = 'file';

  // 引文里可能带文件名（"...TW11_OD_Series_v2.6.pdf"）
  const nameMatch = target.match(/([\w\-（）()\u4e00-\u9fff]{4,}\.[A-Za-z0-9]{2,5})/);
  const quoteFile = nameMatch ? nameMatch[1].toLowerCase() : '';

  // 只给了文件名、没给类型词 → 按扩展名判断
  if (!kind && quoteFile) {
    if (/\.(pdf|docx?|xlsx?|csv|zip|rar)$/.test(quoteFile)) kind = 'file';
    else if (/\.(mp4|mov|avi|mkv|webm)$/.test(quoteFile)) kind = 'video';
    else if (/\.(png|jpe?g|gif|webp|bmp)$/.test(quoteFile)) kind = 'image';
  }

  const mediaKindOf = (r) => {
    const box = r.querySelector('.media-bubble');
    if (!box) return '';
    for (const cls of box.classList) {
      if (cls.startsWith('media-type-')) return cls.slice('media-type-'.length);
    }
    return '';
  };
  const isMediaRow = (r) => !!r.querySelector('.media-bubble') ||
                             /^https?:\/\//.test((r.dataset.chatText || '').trim());

  const mediaHit = (r) => {
    if (!isMediaRow(r)) return false;
    const k = mediaKindOf(r);
    // 引用条里带了文件名 → 必须文件名能对上，不能退化成「同为文件类型」。
    // 否则引用 docker启动.txt 会跳到最近的 PDF（生产 2026-11-27 现象）。
    if (quoteFile) {
      const cand = norm(r.dataset.chatText || '') + ' ' +
        norm(r.dataset.filename || '') + ' ' + norm(r.textContent || '');
      return cand.includes(quoteFile);
    }
    if (!kind) return false;                // 认不出类型：不要随便跳到任意媒体
    if (kind === 'file') return k === 'file' || k === 'pdf';
    return k === kind;
  };

  // 先往前找（引用的通常是上面那条）
  for (let i = idx - 1; i >= 0; i--) {
    if (mediaHit(rows[i])) return focus(rows[i]);
  }
  // 再全局找最近的一条
  for (let i = rows.length - 1; i >= 0; i--) {
    if (i !== idx && mediaHit(rows[i])) return focus(rows[i]);
  }

  // ---------- 3) 兜底：放宽成"任意一条包含引文片段" ----------
  for (let i = idx - 1; i >= 0; i--) {
    const raw = String(rows[i].dataset.chatText || '');
    const own = raw ? splitLeadingQuote(raw).body : '';
    const txt = norm(own || (raw ? '' : rows[i].textContent) || '');
    if (txt && needle && txt.includes(needle.slice(0, 20))) return focus(rows[i]);
  }

  if (typeof showAiSwitchToast === 'function') {
    showAiSwitchToast('原消息不在当前聊天记录里（可能更早，往上翻加载更多）');
  }
}

function attachTranslate(row, msg) {
  const text = (msg.chat || '').trim();
  if (!text || isMediaUrl(text)) return;

  const bubble = row.querySelector('.chat-bubble');
  if (!bubble) return;

  // 含中文 → 翻成英文；其它语言 → 翻成中文
  const toLang = /[\u4e00-\u9fa5]/.test(text) ? 'en' : 'zh';
  const key = (msg.msg_id || msg.id || text) + '|' + toLang;

  // 已经翻过了 → 直接显示
  if (TRANSLATE_CACHE[key]) {
    renderTranslation(bubble, TRANSLATE_CACHE[key]);
    return;
  }

  const btn = document.createElement('button');
  btn.type = 'button';
  btn.className = 'chat-msg-translate-btn';
  btn.textContent = '译';
  btn.title = '翻译这条消息';
  btn.addEventListener('click', async (e) => {
    e.stopPropagation();
    if (btn.disabled) return;
    btn.disabled = true;
    btn.textContent = '翻译中';
    try {
      const url = `${BASE_URL}/agents/translate?text=${encodeURIComponent(text)}&to=${toLang}`;
      const resp = await apiFetch(url, { method: 'POST' });
      const data = await resp.json();
      const result = (data && (data.translation || data.message) || '').trim();
      if (!result) throw new Error('翻译结果为空');
      TRANSLATE_CACHE[key] = result;
      renderTranslation(bubble, result);
      btn.remove();
    } catch (err) {
      console.error('翻译失败:', err);
      btn.disabled = false;
      btn.textContent = '译';
      alert('翻译失败，请稍后再试');
    }
  });

  bubble.appendChild(btn);
}

function renderTranslation(bubble, text) {
  let box = bubble.querySelector('.chat-translation');
  if (!box) {
    box = document.createElement('div');
    box.className = 'chat-translation';
    bubble.appendChild(box);
  }
  box.textContent = text;
}


// ===== 右键撤回消息 =====
let contextMenuEl = null;

function createContextMenu() {
  if (contextMenuEl) return contextMenuEl;
  const menu = document.createElement('div');
  menu.className = 'chat-context-menu';
  menu.style.display = 'none';
  menu.innerHTML = '<div class="chat-context-menu-item" data-action="revoke">✂️ 撤回消息</div>';
  document.body.appendChild(menu);
  contextMenuEl = menu;
  return menu;
}

function hideContextMenu() {
  if (contextMenuEl) {
    contextMenuEl.style.display = 'none';
    contextMenuEl._targetRow = null;
  }
}

// 右键菜单事件委托
document.getElementById('chatHistoryMessages').addEventListener('contextmenu', (e) => {
  const row = e.target.closest('.chat-bubble-row');
  if (!row || !row.classList.contains('sent')) {
    hideContextMenu();
    return;
  }
  const msgId = row.dataset.msgId;
  if (!msgId) {
    hideContextMenu();
    return;
  }

  e.preventDefault();
  const menu = createContextMenu();
  menu._targetRow = row;
  menu.style.display = 'block';
  menu.style.left = e.clientX + 'px';
  menu.style.top = e.clientY + 'px';

  // 防止菜单溢出视口
  const rect = menu.getBoundingClientRect();
  if (rect.right > window.innerWidth) {
    menu.style.left = (e.clientX - rect.width) + 'px';
  }
  if (rect.bottom > window.innerHeight) {
    menu.style.top = (e.clientY - rect.height) + 'px';
  }
});

// 点击菜单项执行撤回
document.addEventListener('click', async (e) => {
  const menuItem = e.target.closest('.chat-context-menu-item');
  if (menuItem && menuItem.dataset.action === 'revoke') {
    const menu = menuItem.closest('.chat-context-menu');
    const row = menu._targetRow;
    if (!row) return;
    const msgId = row.dataset.msgId;
    hideContextMenu();

    if (!confirm('确定要撤回这条消息吗？')) return;

    try {
      const result = await deleteMessage(msgId);
      if (result.ok) {
        // 替换气泡内容为撤回提示
        const bubble = row.querySelector('.chat-bubble');
        if (bubble) {
          bubble.textContent = '你撤回了一条消息';
        }
        row.classList.add('revoked');
        // 清除 msgId 防止重复撤回
        row.dataset.msgId = '';
        // 持久化到 IndexedDB，防止刷新后恢复原内容
        const dbId = row.dataset.dbId;
        if (dbId) {
          ChatDB.markMessageRevoked(dbId).catch(() => {});
        }
      } else {
        alert('撤回失败: ' + (result.message || result.state || '未知错误'));
      }
    } catch (err) {
      console.error('撤回消息失败:', err);
      alert('撤回消息失败，请检查网络后重试');
    }
    return;
  }

  // 点击菜单外部关闭
  if (contextMenuEl && !contextMenuEl.contains(e.target)) {
    hideContextMenu();
  }
});

// 滚动时关闭菜单
document.getElementById('chatHistoryMessages').addEventListener('scroll', hideContextMenu);

// ===== 获取完整聊天记忆 =====
document.getElementById('fetchAllChatBtn').addEventListener('click', async () => {
  if (!selectedCustomer) {
    alert('请先选择一个客户');
    return;
  }

  const conversationId = chatIdOf(selectedCustomer.phone_number) + '+' + RECIPIENT;
  const btn = document.getElementById('fetchAllChatBtn');
  const messagesContainer = document.getElementById('chatHistoryMessages');
  const loadingEl = document.getElementById('chatHistoryLoading');
  const emptyEl = document.getElementById('chatHistoryEmpty');
  const loadMoreEl = document.getElementById('chatLoadMore');

  if (!confirm(`确定要获取 ${formatPhoneForDisplay(selectedCustomer.phone_number)} 的完整聊天记忆吗？\n这将清除本地缓存并重新从服务器拉取。`)) {
    return;
  }

  btn.disabled = true;
  btn.textContent = '⏳';
  loadingEl.style.display = 'flex';
  messagesContainer.style.display = 'none';
  emptyEl.style.display = 'none';
  if (loadMoreEl) loadMoreEl.style.display = 'none';

  try {
    // 1. 先获取完整聊天记忆
    const data = await fetchAllChat(conversationId);

    if (data.status === 'success' && data.messages && data.messages.length > 0) {
      // 2. 有数据才删除旧缓存，再写入新数据
      await ChatDB.deleteByConversation(conversationId);

      const enrichedMessages = data.messages.map(msg => ({
        ...msg,
        id: (window.MessageModel && typeof MessageModel.archiveKey === 'function')
          ? (MessageModel.archiveKey(msg) || msg.id)
          : (msg.msg_id || msg.id || `fetched_${Date.now()}_${Math.random().toString(36).substr(2, 6)}`),
        conversation_id: conversationId,
        timestamp: new Date(msg.time).getTime()
      }));

      await ChatDB.saveMessages(enrichedMessages);

      // 3. 重置分页状态并渲染
      chatState = {
        conversationId: conversationId,
        pageSize: 30,
        hasMoreLocal: false,
        oldestTimestamp: enrichedMessages[0].timestamp,
        loading: false,
        allLoaded: true
      };

      loadingEl.style.display = 'none';
      messagesContainer.style.display = 'flex';
      messagesContainer.innerHTML = '';
      renderChatMessages(enrichedMessages, 'append');
      messagesContainer.scrollTop = messagesContainer.scrollHeight;
    } else {
      // 4. 无数据时不覆盖 IndexedDB，保持原有缓存
      loadingEl.style.display = 'none';
      const isExpired = data.expired_cleaned > 0;
      const expiredMsg = isExpired
        ? '⚠️ 服务端聊天记录已过期（12天热数据），本地缓存保持不变。'
        : '📭 暂无聊天记录，本地缓存保持不变。';
      emptyEl.innerHTML = expiredMsg;
      emptyEl.style.display = 'flex';
      messagesContainer.style.display = 'none';
    }
  } catch (err) {
    console.error('获取完整聊天记忆失败:', err);
    loadingEl.style.display = 'none';
    emptyEl.innerHTML = '❌ 获取失败，本地缓存保持不变。';
    emptyEl.style.display = 'flex';
    messagesContainer.style.display = 'none';
  } finally {
    btn.disabled = false;
    btn.textContent = '💾';
  }
});

// 聊天面板滚动加载更多
(function initChatScroll() {
  const container = document.getElementById('chatHistoryMessages');
  if (!container) return;
  container.addEventListener('scroll', () => {
    if (container.scrollTop <= 50) {
      loadMoreChatHistory();
    }
  });
})();

// ===== 自动检测超期客户 =====
async function checkStaleCustomers() {
  const SEVEN_DAYS_MS = 60 * 24 * 60 * 60 * 1000;
  const now = Date.now();

  let phoneTimestamps;
  try {
    phoneTimestamps = await ChatDB.getLatestTimestampsByPhone(RECIPIENT);
  } catch (err) {
    console.error('读取IndexedDB时间戳失败，跳过超期检测:', err);
    return;
  }

  // 收集 state 0/1/2 的客户（成交客户 state=3 不自动掉落公海）
  const allCustomers = [];
  for (const state of [0, 1, 2]) {
    try {
      const list = await fetchCustomersFromServer(state);
      allCustomers.push(...list);
    } catch (err) {
      console.error(`加载 state=${state} 客户列表失败:`, err);
    }
  }

  // 去重
  const seen = new Set();
  const stalePhones = [];
  for (const c of allCustomers) {
    const phone = c.phone_number;
    if (!phone || seen.has(phone)) continue;
    seen.add(phone);

    const latestTs = phoneTimestamps[phone];
    if (latestTs && (now - latestTs) > SEVEN_DAYS_MS) {
      stalePhones.push(phone);
    }
  }

  if (stalePhones.length === 0) return;

  console.log(`检测到 ${stalePhones.length} 个超期客户，开始自动掉落公海...`);
  let dropped = 0;

  for (const phone of stalePhones) {
    try {
      const conversationId = phone + '+' + RECIPIENT;
      const rawMessages = await ChatDB.getAllMessages(conversationId);
      const messages = rawMessages.map(m => ({
        phone_number: m.phone_number || phone,
        chat_time: m.timestamp,
        chat: m.chat,
        role: m.role,
        recipient: RECIPIENT
      }));

      const result = await updateCustomerState(phone, 4, RECIPIENT, messages);
      if (result.state === 'success') {
        dropped++;
        console.log(`已自动掉落公海: ${phone}`);
      }
    } catch (err) {
      console.error(`掉落公海失败 ${phone}:`, err);
    }
  }

  if (dropped > 0) {
    await loadCustomers(currentState);
    console.log(`自动掉落公海完成: ${dropped}/${stalePhones.length}`);
  }
}

// ===== 预加载所有客户离线消息（单次API调用） =====
async function preloadAllOfflineMessages() {
  console.log('[预加载] 拉取离线消息...');
  try {
    const data = await fetchOfflineMessages(RECIPIENT);
    if (data.status === 'success' && data.messages && data.messages.length > 0) {
      const enriched = data.messages.map(msg => ({
        ...msg,
        id: (window.MessageModel && typeof MessageModel.archiveKey === 'function')
          ? (MessageModel.archiveKey(msg) || msg.id)
          : (msg.msg_id || msg.id || `offline_${Date.now()}_${Math.random().toString(36).substr(2, 6)}`),
        conversation_id: msg.conversation_id,
        phone_number: msg.phone_number,
        timestamp: new Date(msg.time).getTime()
      }));
      await ChatDB.saveMessages(enriched);

      // 只有本地持久化成功后才 ACK；服务端收到 ACK 才删除队列记录。
      // 写库失败会抛异常跳到 catch，此时不发 ACK，消息下一轮还能再领到。
      try {
        // ACK 用服务端原始 id（不是本地缓存主键 srv-*），否则队列记录删不掉
        const ack = await ackOfflineMessages(
          RECIPIENT, data.batch_id,
          data.messages.map(m => m.msg_id || m.id).filter(Boolean));
        if (ack && ack.acked) {
          console.log(`[预加载] 已 ACK ${ack.acked} 条离线消息`);
        }
      } catch (ackErr) {
        console.warn('[预加载] ACK 失败，消息将在租约到期后重新投递:', ackErr);
      }

      // 统计每个客户的离线消息：更新未读计数 + 置顶
      const isViewingPhone = selectedCustomer ? chatIdOf(selectedCustomer.phone_number) : null;
      const activityPhones = new Set();

      enriched.forEach(msg => {
        const phone = msg.phone_number;
        if (!phone) return;
        activityPhones.add(phone);
        // 客户发来的消息（role === 'user'）且未在查看 → 计入未读
        if (msg.role === 'user' && phone !== isViewingPhone) {
          unreadMessages[phone] = (unreadMessages[phone] || 0) + 1;
        }
      });

      saveUnread();

      // 所有有离线消息的客户都置顶（不论谁发的）
      activityPhones.forEach(phone => {
        moveCustomerToTop(phone);
      });

      renderCustomerList();
      console.log(`[预加载] 完成，${data.total} 条消息，${activityPhones.size} 个客户有活动`);
    } else {
      console.log('[预加载] 无离线消息');
    }
  } catch (err) {
    console.error('[预加载] 离线消息拉取失败:', err);
  }
}

// ===== 异步后端 token 验证 =====
async function verifyAuthWithBackend() {
  try {
    const resp = await apiFetch(`${BASE_URL}/follower/verify_token?token=${encodeURIComponent(window.__AUTH_TOKEN__)}`);
    const data = await resp.json();
    if (!data.success) {
      console.warn('后端 token 验证失败:', data.message);
      localStorage.removeItem('auth_token');
      window.location.href = '/login.html';
      return false;
    }
    return true;
  } catch (err) {
    // 网络错误时记录警告但允许继续（避免后端不可用时完全无法使用）
    console.warn('Token 后端验证网络错误，继续使用本地凭证:', err);
    return true;
  }
}

/**
 * 后台预热邮箱：提前触发 IMAP 连接 + 缓存收件箱数据
 * 用户点击邮箱按钮时，页面秒开
 */
function prewarmEmailCache() {
  // 延迟 3 秒再预热，避免与首屏加载竞争资源
  setTimeout(() => {
    // 1. 触发收件箱查询（后端会缓存结果 + 建立 IMAP 连接）
    apiFetch(`${BASE_URL}/email/inbox?recipient=${encodeURIComponent(RECIPIENT)}&page=1&page_size=30`)
      .catch(() => {});
    // 2. 确保邮箱监听服务已启动（维持 IMAP 长连接）
    apiFetch(`${BASE_URL}/email/start_monitor?recipient=${encodeURIComponent(RECIPIENT)}`)
      .catch(() => {});
  }, 3000);
}

// ===== 初始化 =====
let _appInited = false;

async function init() {
  // Phase 33：初始化幂等，重复调用不会重复建 WebSocket / 重复注册任务
  if (_appInited) return;
  _appInited = true;

  // 安全检查：确保已通过登录认证
  if (!window.__AUTH_USER__ || !window.__AUTH_TOKEN__) {
    window.location.href = '/login.html';
    return;
  }

  // 异步后端验证 token（第二道防线）
  const verified = await verifyAuthWithBackend();
  if (!verified) { _appInited = false; return; }

  // Phase 33：统一启动所有登记过的定时任务（隐藏页暂停、恢复补跑、同名防重入）
  try { if (window.AppTasks) AppTasks.startAll(); } catch (e) { console.warn('[tasks] 启动失败', e); }

  initFilterDropdowns();

  // 设置用户名显示
  document.getElementById('userDisplayName').textContent = RECIPIENT;
  document.title = `WhatsApp 客户跟进管理 | ${RECIPIENT}`;

  // 初始加载（立即渲染UI）
  switchTab('follow');

  // 后台预加载所有活跃状态的客户列表，构建完整的 phone → state 映射（用于跨标签未读计数）
  preloadAllStateMaps();

  // 检查通知
  updateNotificationBadge();
  updateEmailBadge();
  // 从服务器同步真实的未读邮件数（处理离线期间收到的邮件）
  fetchEmailUnreadCount();

  // 建立 WebSocket 连接
  connectWebSocket();

  // 后台串行执行：先预加载离线消息，再检测超期客户
  preloadAllOfflineMessages().then(() => checkStaleCustomers());

  // 后台预热邮箱缓存：提前建立 IMAP 连接 + 缓存收件箱数据，加速后续邮箱页面打开
  prewarmEmailCache();
}

/**
 * 后台预加载所有状态 (1-6) 的客户列表
 * state 0 已在 switchTab('follow') 中加载
 * 目的：初始化 phoneStateMap + 更新所有 tab 的客户计数 badge
 */
async function preloadAllStateMaps() {
  const states = [1, 2, 3, 5, 6];
  try {
    const results = await Promise.allSettled(
      states.map(s => fetchCustomersFromServer(s))
    );
    results.forEach((r, i) => {
      const state = states[i];
      if (r.status === 'fulfilled' && Array.isArray(r.value)) {
        updatePhoneStateMap(state, r.value);
        updateCountBadge(state, r.value.length);
        globalCustomersCache[state] = r.value;  // 填充全局搜索缓存
      }
    });
    updateTabUnreadBadges();
  } catch (err) {
    // 静默失败，不影响主流程
    console.warn('预加载 state map 失败:', err);
  }
}

// ===== 手动导入聊天记录：按钮 → 弹窗 =====
(function initImportChat() {
  const btn = document.getElementById('btnImportChat');
  const store = document.getElementById('manualChatContent');
  const indicator = document.getElementById('importChatIndicator');

  if (!btn || !store) return;

  function updateIndicator() {
    const has = store.value.trim().length > 0;
    if (has) {
      btn.classList.add('has-content');
      if (indicator) indicator.style.display = 'inline';
    } else {
      btn.classList.remove('has-content');
      if (indicator) indicator.style.display = 'none';
    }
  }

  btn.addEventListener('click', () => {
    if (!selectedCustomer) {
      alert('请先选择一个客户');
      return;
    }

    // 移除已有弹窗
    const existing = document.querySelector('.import-chat-modal-overlay');
    if (existing) existing.remove();

    const overlay = document.createElement('div');
    overlay.className = 'import-chat-modal-overlay';
    overlay.innerHTML = `
      <div class="import-chat-modal">
        <h3>📋 导入 WhatsApp 聊天记录</h3>
        <div class="import-hint">
          💡 适用于<strong>老客户</strong>（系统内无聊天记录）。<br>
          从 WhatsApp 复制完整聊天内容粘贴到下方，AI 将基于此内容生成话术。
        </div>
        <textarea class="import-chat-textarea" id="importChatModalTextarea"
          placeholder="在此粘贴 WhatsApp 完整聊天记录...&#10;&#10;格式示例：&#10;[2024-01-15 14:30] 客户: 你好，我想咨询LED屏幕价格&#10;[2024-01-15 14:32] 业务员: 您好！请问需要什么规格的呢？&#10;[2024-01-15 14:35] 客户: P3室内屏，3米×2米，多少钱？"></textarea>
        <div class="import-chat-modal-footer">
          <div class="footer-left">
            <button class="btn btn-outline" id="importChatClearBtn" style="font-size:0.8rem;padding:6px 14px;">✕ 清除</button>
            <span class="import-chat-char-count" id="importChatCharCount">0 字符</span>
          </div>
          <div class="footer-right">
            <button class="btn btn-outline" id="importChatCancelBtn" style="font-size:0.8rem;">取消</button>
            <button class="btn btn-primary" id="importChatConfirmBtn" style="font-size:0.8rem;">✅ 确认导入</button>
          </div>
        </div>
      </div>
    `;
    document.body.appendChild(overlay);

    const modalTextarea = document.getElementById('importChatModalTextarea');
    const charCount = document.getElementById('importChatCharCount');
    const clearBtn = document.getElementById('importChatClearBtn');
    const cancelBtn = document.getElementById('importChatCancelBtn');
    const confirmBtn = document.getElementById('importChatConfirmBtn');

    // 回填已有内容
    modalTextarea.value = store.value;
    charCount.textContent = modalTextarea.value.length + ' 字符';

    // 实时字数统计
    modalTextarea.addEventListener('input', () => {
      charCount.textContent = modalTextarea.value.length + ' 字符';
    });

    // 清除
    clearBtn.addEventListener('click', () => {
      modalTextarea.value = '';
      charCount.textContent = '0 字符';
      modalTextarea.focus();
    });

    // 取消
    const closeModal = () => overlay.remove();
    cancelBtn.addEventListener('click', closeModal);
    overlay.addEventListener('click', (e) => {
      if (e.target === overlay) closeModal();
    });

    // 确认导入
    confirmBtn.addEventListener('click', () => {
      store.value = modalTextarea.value;
      updateIndicator();
      overlay.remove();
      alert('✅ 聊天记录已导入！点击客户类型标签即可基于此内容生成 AI 话术。');
    });

    // Ctrl+Enter 快捷确认
    modalTextarea.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
        e.preventDefault();
        confirmBtn.click();
      }
    });

    modalTextarea.focus();
  });

  // 初始状态
  updateIndicator();
})();

// 启动应用
init();

// ==================== 引用回复 ====================
window.__chatQuote = null;

function setChatQuote(msgId, text, who, media) {
  window.__chatQuote = {
    msgId: msgId || '',
    text: text || '',
    who: who || '',
    media: media || null,     // { type: 'image'|'video'|'pdf'|'file'|'audio', url, name }
  };
  const bar = document.getElementById('chatQuoteBar');
  const txt = document.getElementById('chatQuoteText');
  if (bar) bar.style.display = 'flex';
  if (txt) {
    const whoLabel = who === 'user' ? '客户' : '我';
    let html = '';
    if (media && media.type) {
      const icon = media.type === 'image' ? '🖼️'
        : media.type === 'video' ? '🎥'
        : media.type === 'pdf' ? '📄'
        : media.type === 'audio' ? '🎤' : '📎';
      const label = media.type === 'image' ? '图片'
        : media.type === 'video' ? '视频'
        : media.type === 'pdf' ? (media.name || 'PDF 文档')
        : media.type === 'audio' ? '语音'
        : (media.name || '文件');
      // 图片显示小缩略图
      if (media.type === 'image' && media.url) {
        html = `<b>${whoLabel}：</b><img src="${escapeHtml(media.url)}"
                 style="height:22px;border-radius:3px;vertical-align:middle;margin-right:4px;"
                 onerror="this.style.display='none'">${icon} ${escapeHtml(label)}`;
      } else {
        html = `<b>${whoLabel}：</b>${icon} ${escapeHtml(label)}`;
        // 附件带个可点链接
        if (media.url && media.type !== 'image') {
          html += ` <a href="${escapeHtml(media.url)}" target="_blank" rel="noopener"
                    style="color:#2563eb;text-decoration:none;">查看</a>`;
        }
      }
    } else {
      const preview = (text || '').replace(/\s+/g, ' ').slice(0, 80);
      html = `<b>${whoLabel}：</b>${escapeHtml(preview)}${(text || '').length > 80 ? '…' : ''}`;
    }
    txt.innerHTML = html;
  }
  const input = document.getElementById('chatMessageInput');
  if (input) input.focus();
}

function clearChatQuote() {
  window.__chatQuote = null;
  const bar = document.getElementById('chatQuoteBar');
  if (bar) bar.style.display = 'none';
}

// ==================== 引用：发出去的「> 」文本引用块 ====================
// 为什么用文本而不是 UltraMsg 的 quotedMsgId：
//   quotedMsgId 只是把「引用关系」交给 WhatsApp，经常因为 id 过期/不是真 id 而引用不上；
//   而 "> " 文本是 WhatsApp 原生会渲染成灰色引用条的格式，对方一定能看见（缺点是不能点击跳转）。
// 格式：
//   > *Customer*: I want LED screen quotation
//   >
//   The price is xxx USD
const QUOTE_TEXT_MAX = 180;

function buildWhatsappQuoteBlock(quote) {
  if (!quote) return '';
  // 客户那头看到的是「客户自己的名字」；引用我方消息时用 Me
  const who = quote.who === 'user'
    ? getQuoteCustomerLabel(selectedCustomer && selectedCustomer.phone_number)
    : 'Me';
  let line = '';
  if (quote.media) {
    const icon = quote.media.type === 'image' ? '🖼️'
      : quote.media.type === 'video' ? '🎥'
      : quote.media.type === 'audio' ? '🎤' : '📄';
    let name;
    if (quote.media.type === 'image') {
      name = 'Photo';
    } else if (quote.media.type === 'video') {
      name = 'Video';
    } else if (quote.media.type === 'audio') {
      name = 'Voice message';
    } else {
      // 文件的真实名字最有信息量；还是中文占位（"文件"/"PDF 文档"）就退成 Document
      const placeholders = ['', '文件', '图片', '视频', '语音', 'PDF 文档', 'Document', 'File'];
      name = String(quote.media.name || '').trim();
      if (placeholders.includes(name)) name = 'Document';
    }
    line = `${icon} ${name}`;
  } else {
    line = String(quote.text || '').replace(/\s+/g, ' ').trim();
  }
  if (!line) return '';
  if (line.length > QUOTE_TEXT_MAX) line = line.slice(0, QUOTE_TEXT_MAX - 1) + '…';
  return `> *${who}*: ${line}\n>\n`;
}

/** 把当前引用块拼到要发送的文本前面（没有引用就原样返回） */
function buildOutgoingText(messageText) {
  const block = buildWhatsappQuoteBlock(window.__chatQuote);
  return block ? block + messageText : messageText;
}

document.addEventListener('DOMContentLoaded', () => {
  const closeBtn = document.getElementById('chatQuoteClose');
  if (closeBtn) closeBtn.addEventListener('click', clearChatQuote);

  // 鼠标划过 AI/客户气泡时显示「引用」按钮
  // 注意：CRM 的聊天容器是 chatHistoryMessages（不是 test 页的 chat）
  const chat = document.getElementById('chatHistoryMessages')
    || document.getElementById('chat');
  if (!chat) {
    console.warn('[引用] 找不到聊天容器，引用按钮不可用');
    return;
  }

  chat.addEventListener('mouseover', (e) => {
    const row = e.target.closest('.chat-bubble-row');
    if (!row) return;
    if (row.querySelector('.chat-quote-btn')) return;

    const bubble = row.querySelector('.chat-bubble');
    if (!bubble) return;

    // 文本引用不依赖 WhatsApp 消息ID：老消息、客户消息、媒体消息都能引用

    const btn = document.createElement('button');
    btn.className = 'chat-quote-btn';
    btn.textContent = '↩ 引用';
    btn.title = '引用这句话回复';
    btn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      ev.preventDefault();
      // 客户消息在左侧 received，我发的在右侧 sent
      const who = row.classList.contains('received') ? 'user' : 'ai';
      const msgId = row.dataset.msgId || '';

      // 先判断这条是不是媒体（图片/视频/PDF/文件/语音）
      let media = null;
      const bar = bubble.querySelector('.media-bubble');
      const img = bubble.querySelector('img.media-image');
      const video = bubble.querySelector('video');
      const audio = bubble.querySelector('audio');
      const card = bubble.querySelector('.media-card');
      const link = bubble.querySelector('a[href]');

      const guessType = (u) => {
        const s = String(u || '').toLowerCase();
        if (/\.(png|jpe?g|gif|webp|bmp)/.test(s)) return 'image';
        if (/\.(mp4|mov|avi|mkv|webm)/.test(s)) return 'video';
        if (/\.(mp3|ogg|wav|m4a|opus)/.test(s)) return 'audio';
        if (/\.pdf/.test(s)) return 'pdf';
        if (s) return 'file';
        return '';
      };

      if (img && img.src) {
        media = { type: 'image', url: img.src, name: '图片' };
      } else if (video && video.src) {
        media = { type: 'video', url: video.src, name: '视频' };
      } else if (audio && audio.src) {
        media = { type: 'audio', url: audio.src, name: '语音' };
      } else if (card) {
        const nameEl = card.querySelector('.media-card-name');
        const name = nameEl ? nameEl.textContent.trim() : '';
        let url = '';
        // media-card 上有 title / 内部链接
        card.querySelectorAll('a[href]').forEach(a => { if (!url) url = a.href; });
        if (!url && link) url = link.href;
        media = { type: guessType(url) || 'file', url: url, name: name || '文件' };
      } else if (link && /\.(pdf|docx?|xlsx?|zip|rar|7z|csv|txt)/i.test(link.href)) {
        media = { type: guessType(link.href), url: link.href, name: '文件' };
      } else if (!(bubble.innerText || '').trim() && bar) {
        // 纯媒体气泡但没识别出来
        media = { type: 'file', url: (link && link.href) || '', name: '文件' };
      }

      // 引用正文优先用「原始消息文本」（渲染时写在 row.dataset.chatText 上），
      // 不要读 bubble.innerText —— 气泡里还有「译」按钮、翻译结果、引用条等 UI 文字，
      // 会把 "译" 之类的字样一起带进引用里。
      let text = '';
      if (!media) {
        const { body } = splitLeadingQuote(row.dataset.chatText || '');
        text = (body || '').trim();
        if (!text) {
          // 兜底：老渲染没有 dataset 时，克隆一份把 UI 元素剔掉再取文字
          const clone = bubble.cloneNode(true);
          clone.querySelectorAll('.chat-msg-translate-btn, .chat-translation, .chat-quote').forEach(el => el.remove());
          text = (clone.innerText || clone.textContent || '').trim();
        }
      }
      setChatQuote(msgId, text, who, media);
    });
    row.style.position = 'relative';
    row.appendChild(btn);
  });

  chat.addEventListener('mouseout', (e) => {
    const row = e.target.closest('.chat-bubble-row');
    if (!row) return;
    if (row.contains(e.relatedTarget)) return;
    const btn = row.querySelector('.chat-quote-btn');
    if (btn) btn.remove();
  });
});

// ==================== AI 话术框：编辑即保存 + 一键清空 ====================
// 之前只有「生成」时才会写缓存，手动删掉内容后 aiGeneratedText / IndexedDB 里还是旧的，
// 一刷新 renderDetailPanel() 又把它填回来 —— 看起来像"删不掉"。
(function initAiScriptPersistence() {
  if (!aiChatBox) return;

  let saveTimer = null;
  aiChatBox.addEventListener('input', () => {
    // 同步到全局变量（生成/反馈逻辑读的是它），再延迟写缓存
    aiGeneratedText = aiChatBox.innerText;
    clearTimeout(saveTimer);
    saveTimer = setTimeout(() => {
      try { saveCurrentScriptState(); } catch (_) {}
    }, 400);
  });

  const clearBtn = document.getElementById('btnClearAiScript');
  if (clearBtn) {
    clearBtn.addEventListener('click', () => {
      if (!selectedCustomer) { alert('请先选择客户'); return; }
      if (!aiChatBox.innerText.trim()) return;
      if (!confirm('清空当前客户的话术内容？清空后刷新也不会恢复。')) return;
      aiChatBox.innerHTML = '';
      aiGeneratedText = '';
      try { saveCurrentScriptState(); } catch (_) {}
      if (typeof updateFeedbackButtonState === 'function') updateFeedbackButtonState();
      aiChatBox.focus();
    });
  }
})();

// ==================== AI 话术框：放大悬浮编辑 ====================
// 点「⛶ 放大」弹一个可拖动、可拉伸的悬浮窗，内容和原来那个可编辑框双向同步：
//   · 悬浮窗里改字 → 实时写回 #aiChatBox（生成/反馈逻辑读的还是原来那个框）
//   · 外面被重新生成（点「生成AI话术」）→ 悬浮窗内容跟着刷新，不会被旧内容覆盖
(function initAiChatExpand() {
  const openBtn = document.getElementById('btnExpandAiChatBox');
  if (!openBtn || !aiChatBox) return;

  let panel = null;       // 悬浮窗
  let editor = null;      // 悬浮窗里的可编辑区
  let syncingFromPanel = false;

  /** 悬浮窗 → 原文本框 */
  function syncBack() {
    if (!editor) return;
    if (aiChatBox.innerHTML === editor.innerHTML) return;
    syncingFromPanel = true;
    aiChatBox.innerHTML = editor.innerHTML;
    syncingFromPanel = false;
    try { aiChatBox.dispatchEvent(new Event('input', { bubbles: true })); } catch (_) {}
  }

  /** 原文本框 → 悬浮窗（点生成、导入、切换客户时会触发） */
  const observer = new MutationObserver(() => {
    if (syncingFromPanel || !panel || !editor) return;
    if (aiChatBox.innerHTML !== editor.innerHTML) {
      const top = editor.scrollTop;
      editor.innerHTML = aiChatBox.innerHTML;
      editor.scrollTop = top;
    }
  });
  observer.observe(aiChatBox, { childList: true, subtree: true, characterData: true });

  let dragCleanups = [];

  function close(doSync) {
    if (!panel) return;
    if (doSync !== false) syncBack();
    panel.remove();
    panel = null;
    editor = null;
    document.removeEventListener('keydown', onKeyDown);
    // Phase 34.6：每次打开都会注册的 document 级拖拽监听必须在这里移除，
    // 否则反复打开/关闭会不断累积监听器并持有已销毁的面板。
    dragCleanups.forEach((fn) => { try { fn(); } catch (e) { /* ignore */ } });
    dragCleanups = [];
    openBtn.classList.remove('active');
  }

  function onKeyDown(e) { if (e.key === 'Escape') close(); }

  /** 按住标题栏拖动 */
  function enableDrag(el, handle) {
    let sx = 0, sy = 0, ox = 0, oy = 0, dragging = false;
    handle.addEventListener('mousedown', (e) => {
      if (e.target.closest('.ai-expand-close')) return;
      const rect = el.getBoundingClientRect();
      dragging = true;
      sx = e.clientX; sy = e.clientY; ox = rect.left; oy = rect.top;
      el.style.transform = 'none';
      el.style.left = rect.left + 'px';
      el.style.top = rect.top + 'px';
      e.preventDefault();
    });
    const onMove = (e) => {
      if (!dragging) return;
      const nx = Math.max(0, Math.min(window.innerWidth - 120, ox + e.clientX - sx));
      const ny = Math.max(0, Math.min(window.innerHeight - 60, oy + e.clientY - sy));
      el.style.left = nx + 'px';
      el.style.top = ny + 'px';
    };
    const onUp = () => { dragging = false; };
    document.addEventListener('mousemove', onMove);
    document.addEventListener('mouseup', onUp);
    dragCleanups.push(() => {
      document.removeEventListener('mousemove', onMove);
      document.removeEventListener('mouseup', onUp);
    });
  }

  function open() {
    if (panel) { close(); return; }
    panel = document.createElement('div');
    panel.className = 'ai-expand-panel';
    panel.innerHTML = `
      <div class="ai-expand-header">
        <span class="ai-expand-title">🤖 AI 生成话术（放大编辑）</span>
        <span class="ai-expand-tip">可拖动 / 右下角可拉伸 · Esc 关闭 · 自动写回</span>
        <button class="ai-expand-close" title="关闭">✕</button>
      </div>
      <div class="ai-expand-editor" contenteditable="true"></div>
    `;
    editor = panel.querySelector('.ai-expand-editor');
    editor.innerHTML = aiChatBox.innerHTML;
    editor.addEventListener('input', syncBack);

    document.body.appendChild(panel);
    document.addEventListener('keydown', onKeyDown);
    enableDrag(panel, panel.querySelector('.ai-expand-header'));
    panel.querySelector('.ai-expand-close').addEventListener('click', () => close());
    openBtn.classList.add('active');
    setTimeout(() => { if (editor) editor.focus(); }, 50);
  }

  openBtn.addEventListener('click', open);

  // 切换客户时直接关掉（不要把上一个客户的话术写进新客户）
  document.addEventListener('click', (e) => {
    if (!panel) return;
    const item = e.target.closest && e.target.closest('.customer-item');
    if (item) close(false);
  }, true);
})();

/**
 * 刷新聊天头部的负责业务员（只读）。
 * 归属来自 /follower/owner，不根据 AI 状态推测，也不硬编码姓名。
 */
async function refreshChatOwner(phone) {
  const el = document.getElementById('chatOwnerLabel');
  if (!el) return;
  if (!phone) { el.textContent = ''; return; }
  el.textContent = '· 查询中…';
  try {
    const r = await apiFetch(`${BASE_URL}/follower/owner?phone=${encodeURIComponent(phone)}`);
    const d = await r.json();
    if (!d || d.state !== 'success') { el.textContent = '· 负责：未知'; return; }
    if (Array.isArray(d.recipients) && d.recipients.length > 1) {
      el.textContent = '· 共享：' + d.recipients.join(' / ');
    } else if (d.recipient) {
      el.textContent = '· 负责：' + d.recipient;
    } else {
      el.textContent = '· 负责：未分配';
    }
    // 人工接管状态：否则业务员看到"AI 已接入"却不回复，无法判断原因
    const t = d.takeover || (d.takeovers && d.takeovers[RECIPIENT]);
    if (t) {
      el.textContent += ' · 人工接管中';
      el.title = '负责业务员：' + (t.by || '') +
        (t.at ? '｜接管时间：' + t.at : '') +
        (t.reason ? '｜原因：' + t.reason : '');
    }
  } catch (e) {
    el.textContent = '· 负责：未知';
  }
}
