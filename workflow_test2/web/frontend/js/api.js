// ===== 所有后端API调用 =====

/**
 * 加载客户列表
 */
async function fetchCustomersFromServer(state) {
  try {
    const url = `${BASE_URL}/follower/customer?recipient=${encodeURIComponent(RECIPIENT)}&state=${state}`;
    const response = await apiFetch(url, {
      method: 'GET',
      headers: { 'accept': 'application/json' }
    });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    return Array.isArray(data) ? data : [];
  } catch (err) {
    console.error('加载客户失败:', err);
    throw err;
  }
}

/**
 * 更新客户状态
 * messages: 仅 state=4 时需要, 聊天记录数组 [{phone_number, chat_time, chat, role, recipient}, ...]
 */
async function updateCustomerState(phone, newState, recipient = null, messages = null) {
  try {
    const body = { phone, state: newState };
    if (recipient) body.recipient = recipient;
    if (messages) body.messages = messages;
    const response = await apiFetch(`${BASE_URL}/follower/customer`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    });
    const result = await response.json();

    // 状态变了（尤其转成交/转出成交）→ 刷新 AI 开关和 Agent 选择器，
    // 让「成交后只能选售后」这件事立刻反映到界面上
    try {
      if (typeof selectedCustomer !== 'undefined' && selectedCustomer
          && selectedCustomer.phone_number === phone) {
        if (typeof refreshAiSwitch === 'function') refreshAiSwitch(phone, true);
        if (typeof refreshFollowup === 'function') refreshFollowup(phone, true);
      }
      const cust = (typeof customers !== 'undefined' && Array.isArray(customers))
        ? customers.find(c => c.phone_number === phone) : null;
      if (cust) cust.state_follow = newState;
    } catch (e) { /* 忽略 */ }

    return result;
  } catch (err) {
    console.error('更新状态错误:', err);
    throw err;
  }
}

/**
 * 更新客户姓名 (pushname) — 持久化到数据库
 */
async function updatePushname(phone, pushname) {
  try {
    const url = `${BASE_URL}/follower/customer?phone=${encodeURIComponent(phone)}&pushname=${encodeURIComponent(pushname)}`;
    const response = await apiFetch(url, {
      method: 'PUT',
      headers: { 'accept': 'application/json' }
    });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return await response.json();
  } catch (err) {
    console.error('更新客户姓名失败:', err);
    throw err;
  }
}

/**
 * 创建新客户
 */
async function createCustomer(phone_number, pushname, recipient, state) {
  try {
    const url = `${BASE_URL}/follower/new_customer?phone_number=${encodeURIComponent(phone_number)}&pushname=${encodeURIComponent(pushname)}&recipient=${encodeURIComponent(recipient)}&state=${state}`;
    const response = await apiFetch(url, {
      method: 'POST',
      headers: { 'accept': 'application/json' }
    });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return await response.json();
  } catch (err) {
    console.error('创建客户失败:', err);
    throw err;
  }
}

/**
 * 更新客户星级/跟进状态/备注（一次可更新一个或多个字段）
 * @param {string} phone - 客户电话（含 @c.us 后缀）
 * @param {Object} data - { follow_lable?, star_rating?, remarks? }
 */
async function updateCustomerStars(phone, data = {}) {
  try {
    const body = { phone, recipient: RECIPIENT, ...data };
    const response = await apiFetch(`${BASE_URL}/follower/customer_stars`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    });
    const result = await response.json();
    if (result.state === 'success') {
      // 同步更新内存中的 customers 数组（用原始 phone 查找）
      const cust = customers.find(c => c.phone_number === phone);
      if (cust) {
        if ('follow_lable' in data) cust.follow_lable = data.follow_lable || null;
        if ('star_rating' in data) cust.star_rating = data.star_rating || null;
        if ('remarks' in data) cust.remarks = data.remarks || null;
      }
    }
    return result;
  } catch (err) {
    console.error('更新客户星级/状态/备注失败:', err);
    throw err;
  }
}

/**
 * 加载客户详细信息 (user_info / project_info / country)
 */
async function fetchClientInfo(phone) {
  try {
    const conversation_id = encodeURIComponent(phone + '+' + RECIPIENT);
    const url = `${CHAT_API_BASE}/client/basic_info?conversation_id=${conversation_id}`;
    const response = await apiFetch(url, {
      method: 'GET',
      headers: { 'accept': 'application/json' }
    });
    return await response.json();
  } catch (err) {
    console.error('加载客户信息失败:', err);
    throw err;
  }
}

/**
 * 保存客户信息 — 统一提交所有字段（均为选填）
 * @param {string} phone - 客户电话
 * @param {object} fields - { email, company, pushname, project_info, country }
 */
async function saveClientInfo(phone, fields) {
  try {
    const url = `${BASE_URL}/follower/client_info`;
    const body = { phone, ...fields };
    await apiFetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    });
  } catch (err) {
    console.error('保存客户信息失败:', err);
    throw err;
  }
}

/**
 * 生成AI话术
 */
async function generateAiScript(phone, state, chatContent, generatedText = null, advice = null, customerType = null, saleName = null) {
  // 使用 POST 请求，将聊天内容放到 body 中，避免 URL 过长导致 "Invalid HTTP request received"
  const body = {
    input: chatContent || phone,
    state: state,
    ChatID: phone,
    recipient: RECIPIENT
  };

  if (advice !== null && advice !== undefined) {
    body.advice = advice;
  }
  if (generatedText !== null && generatedText !== undefined) {
    body.generated_text = generatedText;
  }
  if (customerType !== null && customerType !== undefined) {
    body.customer_type = customerType;
  }
  if (saleName !== null && saleName !== undefined) {
    body.sale_name = saleName;
  }

  const response = await apiFetch(`${BASE_URL}/agents/Malice`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'accept': 'application/json'
    },
    body: JSON.stringify(body)
  });
  if (!response.ok) {
    let detail = '';
    try { detail = (await response.text()).slice(0, 300); } catch (e) { /* ignore */ }
    throw new Error(`HTTP ${response.status} ${response.statusText} ${detail}`);
  }
  return await response.json();
}

/**
 * 翻译（中译英）
 */
async function translateText(text, lang) {
  const url = `${BASE_URL}/agents/doubao?latest_msg=${encodeURIComponent(text)}`
            + `&translate=true&target_lang=${encodeURIComponent(lang || 'en')}`;
  const response = apiFetch(url, { method: 'POST', headers: { accept: 'application/json' } });
  return response.then(function (r) { return r.json(); });
}

/** 兼容旧调用 */
function translateToEnglish(text) { return translateText(text, 'en'); }


/**
 * 生成一次「用户明确发送动作」的稳定 ID。
 * 同一次动作的网络重试必须复用同一个 ID；用户再次点击发送则生成新的 ID。
 */
function newSendActionId(prefix) {
  var rnd = (typeof crypto !== 'undefined' && crypto.randomUUID)
    ? crypto.randomUUID()
    : (String(Date.now()) + Math.random().toString(16).slice(2));
  return prefix + ':' + rnd;
}

/**
 * 发送消息 (UltraMsg)
 */
async function sendMessage(toNumber, messageText, quotedMsgId) {
  // 走后端而不是浏览器直连 UltraMsg：后端才能登记来源、并在发送后立刻停 AI（人工接管）
  const params = new URLSearchParams();
  params.append('phone', toNumber);
  params.append('body', messageText);
  params.append('recipient', RECIPIENT);
  if (quotedMsgId) {
    params.append('quoted_msg_id', quotedMsgId);
  }
  const actionId = newSendActionId('manual');
  params.append('action_id', actionId);

  const doSend = () => apiFetch(`${BASE_URL}/follower/manual_send?${params.toString()}`, {
    method: 'POST',
    headers: { 'accept': 'application/json' }
  });
  let response;
  try {
    response = await doSend();
  } catch (e) {
    // 网络失败重试一次，复用同一个 action_id（后端据此识别同一次发送）
    response = await doSend();
  }
  return await response.json();
}

/**
 * 撤回消息 (UltraMsg)
 *
 * 后端统一信封：{ok, state, http_status, response}
 *   response 是 Provider 原始返回，例如 {"status":"pending","message":"ok"}
 *
 * 页面只关心「成不成 / 为什么失败」，所以在这里收敛成扁平结构。
 * （Phase 9 把直接透传改成信封后，页面还在读顶层 status，导致
 *   "撤回成功却弹失败" —— 归一化放在 API 层，调用点就不用再猜格式了。）
 */
async function deleteMessage(msg_id) {
  const params = new URLSearchParams();
  params.append('msg_id', msg_id);
  params.append('recipient', RECIPIENT);
  const response = await apiFetch(`${BASE_URL}/agents/delete_message?${params.toString()}`, {
    method: 'POST',
  });
  const raw = (await response.json()) || {};
  const inner = (raw.response && typeof raw.response === 'object') ? raw.response : {};
  const status = String(inner.status || raw.status || '');
  const explicitlyFailed = raw.ok === false;
  const ok = !explicitlyFailed &&
    (raw.ok === true || status === 'pending' || status === 'ok' || status === 'success');
  return {
    ok: ok,
    state: String(raw.state || ''),
    status: status,
    message: String(raw.message || inner.message || ''),
    http_status: Number(raw.http_status || 0),
  };
}




/**
 * 发送文件
 */
async function sendFile(toNumber, file) {
  const formData = new FormData();
  formData.append('to', toNumber);
  formData.append('file', file);
  formData.append('caption', '');
  formData.append('auto_detect_type', 'true');
  formData.append('file_type', '');
  formData.append('use_url_for_video', 'true');
  // 业务员身份由前端明确传给后端，避免后端从 token/instance 推断错人。
  formData.append('sender_recipient',
    (typeof RECIPIENT !== 'undefined' ? RECIPIENT : ''));
  formData.append('action_id', newSendActionId('media'));

  const doSend = () => apiFetch(`${BASE_URL}/follower/media-file`, {
    method: 'POST',
    headers: { 'accept': 'application/json' },
    body: formData
  });
  let response;
  try {
    response = await doSend();
  } catch (e) {
    response = await doSend();
  }
  return await response.json();
}

/**
 * AI文生图
 */
async function generateImage(prompt) {
  const url = `${BASE_URL}/follower/image?prompt=${encodeURIComponent(prompt)}`;
  const response = await apiFetch(url, {
    method: 'POST',
    headers: { 'accept': 'application/json' }
  });
  return await response.json();
}

/**
 * 发送生成的图片给客户
 */
async function sendImageToChat(chatId, imgLink) {
  const url = `${BASE_URL}/agents/send_image?chat_id=${encodeURIComponent(chatId)}&img_link=${encodeURIComponent(imgLink)}&instance_id=${encodeURIComponent(INSTANCE_ID)}`;
  const response = await apiFetch(url, {
    method: 'GET',
    headers: { 'accept': 'application/json' }
  });
  return await response.json();
}

/**
 * 拉取离线消息(按业务员一次查询全部)
 * 服务端只"领取"不删除；必须写 IndexedDB 成功后调用 ackOfflineMessages 确认。
 */
async function fetchOfflineMessages(recipient, consumer) {
  const cid = consumer || getOfflineConsumerId();
  const url = `${CHAT_API_BASE}/db/offline-messages?recipient=${encodeURIComponent(recipient)}&consumer=${encodeURIComponent(cid)}`;
  const response = await apiFetch(url, {
    method: 'GET',
    headers: { 'accept': 'application/json' }
  });
  return await response.json();
}

/**
 * 每个浏览器一个稳定 consumer id（多标签页/多设备各自独立游标）
 */
function getOfflineConsumerId() {
  try {
    let id = localStorage.getItem('offline_consumer_id');
    if (!id) {
      id = 'c_' + Date.now().toString(36) + '_' +
        Math.random().toString(36).slice(2, 10);
      localStorage.setItem('offline_consumer_id', id);
    }
    return id;
  } catch (e) {
    return 'c_anon';
  }
}

/**
 * 确认离线消息已持久化到本地；服务端收到 ACK 才删除队列记录。
 * 幂等：重复 ACK 不会报错。
 */
async function ackOfflineMessages(recipient, batchId, msgIds) {
  if (!batchId) return { status: 'skipped' };
  const response = await apiFetch(`${CHAT_API_BASE}/db/offline-messages/ack`, {
    method: 'POST',
    headers: { 'content-type': 'application/json', 'accept': 'application/json' },
    body: JSON.stringify({
      recipient: recipient,
      batch_id: batchId,
      msg_ids: msgIds || [],
      consumer: getOfflineConsumerId()
    })
  });
  return await response.json();
}

/**
 * 带超时的 fetch：服务端卡住时不要无限转圈
 * （连接池被占满时请求会一直挂着，页面就永远显示「加载中」）
 *
 * Phase 33：超时/取消统一由 apiFetch 负责，这里不再自建 AbortController，
 * 避免出现两套超时实现互不一致（之前外部 signal 会覆盖内部超时）。
 */
async function fetchWithTimeout(url, options, timeoutMs) {
  return await apiFetch(url, Object.assign({}, options || {}, {
    timeout: timeoutMs || 15000
  }));
}

/**
 * 获取完整聊天记忆（本地服务器）
 */
async function fetchAllChat(conversationId, options) {
  const url = `${CHAT_API_BASE}/db/all_chat?conversation_id=${encodeURIComponent(conversationId)}`;
  const response = await fetchWithTimeout(url, Object.assign({
    method: 'GET',
    headers: { 'accept': 'application/json' }
  }, options || {}), 20000);
  return await response.json();
}

/**
 * AI聊天记录查询 (通过 /db/chat_history 接口)
 * @param {string} phone - 纯数字电话号码，自动拼接 @c.us
 * @param {number} limit - 返回条数上限，默认80
 */
async function fetchAiChatHistory(phone, limit = 80) {
  const userID = encodeURIComponent(phone);
  const url = `${CHAT_API_BASE}/db/chat_history?userID=${userID}&table=conversations&list_data=true&limit=${limit}&time=true`;
  const response = await apiFetch(url, {
    method: 'GET',
    headers: { 'accept': 'application/json' }
  });
  return await response.json();
}
