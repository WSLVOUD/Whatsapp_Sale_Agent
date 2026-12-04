// ===== IndexedDB 聊天缓存模块 =====
// 缓存4个月内的聊天消息，支持按会话ID和分页查询

const ChatDB = (() => {
  const DB_NAME = 'WhatsAppChatCache';
  const DB_VERSION = 3;
  const STORE_NAME = 'messages';
  const SCRIPT_STORE = 'script_cache';
  const MAX_AGE_MS = 4 * 30 * 24 * 60 * 60 * 1000; // 4个月

  let db = null;
  let dbPromise = null;     // Phase 33：并发 open() 共用同一个连接
  let blocked = false;      // Phase 33：被其它标签页的旧版本连接阻塞时置位

  /**
   * 打开数据库连接
   */
  async function open() {
    if (db) return db;
    if (dbPromise) return dbPromise;   // 并发调用不再各开一条连接
    dbPromise = new Promise((resolve, reject) => {
      const request = indexedDB.open(DB_NAME, DB_VERSION);
      request.onupgradeneeded = (e) => {
        const database = e.target.result;
        if (!database.objectStoreNames.contains(STORE_NAME)) {
          const store = database.createObjectStore(STORE_NAME, { keyPath: 'id' });
          store.createIndex('conversation_id', 'conversation_id', { unique: false });
          store.createIndex('timestamp', 'timestamp', { unique: false });
          store.createIndex('conv_time', ['conversation_id', 'timestamp'], { unique: false });
        }
        if (!database.objectStoreNames.contains(SCRIPT_STORE)) {
          database.createObjectStore(SCRIPT_STORE, { keyPath: 'phone' });
        }
        if (e.oldVersion < 3) {
          // v3 adds recipient/quoted_msgid. Old entries have neither; clear once
          // so stale cross-recipient rows cannot leak into the wrong chat.
          try {
            if (database.objectStoreNames.contains(STORE_NAME)) {
              e.target.transaction.objectStore(STORE_NAME).clear();
            }
          } catch (_) { /* ignore */ }
        }
      };
      request.onblocked = () => {
        // 另一个标签页还持有旧版本的连接；不抛错，等它关闭后浏览器会继续。
        blocked = true;
      };
      request.onsuccess = (e) => {
        db = e.target.result;
        blocked = false;
        dbPromise = null;
        // 版本变更（另一个标签页升级）时必须让路，否则会永久阻塞对方。
        db.onversionchange = () => {
          try { db.close(); } catch (_) { /* ignore */ }
          db = null;
          dbPromise = null;
        };
        db.onclose = () => { db = null; dbPromise = null; };
        resolve(db);
      };
      request.onerror = (e) => {
        dbPromise = null;
        reject(e.target.error || new Error('IndexedDB open failed'));
      };
    });
    return dbPromise;
  }

  /** 关闭连接（登出/切号/页面卸载时调用，避免阻塞其它标签页升级）。 */
  async function close() {
    if (db) {
      try { db.close(); } catch (_) { /* ignore */ }
    }
    db = null;
    dbPromise = null;
  }

  // ===== Phase 34.1：账号命名空间与归属校验 =====
  // 规则：
  //  - conversation_id 的最后一段就是业务员账号（phone + '+' + recipient）；
  //  - 读写都必须能确定归属，且归属必须等于当前登录账号；
  //  - 无法确定归属的历史缓存不自动恢复（可显式隔离，不删除）。
  const diagnostics = {
    rejectedWrites: 0,
    rejectedReads: 0,
    unownedQuarantined: 0,
    lastReject: null
  };

  function currentRecipient() {
    try {
      return (typeof RECIPIENT !== 'undefined' && RECIPIENT) ? String(RECIPIENT) : '';
    } catch (e) {
      return '';
    }
  }

  function ownerOfConversation(conversationId) {
    const s = String(conversationId || '');
    const i = s.lastIndexOf('+');
    return i >= 0 ? s.slice(i + 1) : '';
  }

  function ownerOfMessage(msg) {
    if (msg && msg.recipient) return String(msg.recipient);
    return ownerOfConversation(msg && msg.conversation_id);
  }

  function isOwnedByCurrentAccount(owner) {
    const me = currentRecipient();
    return !!me && !!owner && String(owner) === me;
  }

  function reject(reason, extra) {
    diagnostics.lastReject = Object.assign({ reason: reason, at: Date.now() }, extra || {});
    return null;
  }

  /** 把任意来源的消息规范成持久化记录；归属不明/跨账号返回 null。 */
  function normalizeMessage(msg) {
    if (!msg || !msg.id) return reject('missing_id', { id: msg && msg.id });
    const owner = ownerOfMessage(msg);
    if (!isOwnedByCurrentAccount(owner)) {
      diagnostics.rejectedWrites++;
      return reject('ownership', { id: msg.id, owner: owner, conversation_id: msg.conversation_id });
    }
    const conversationId = msg.conversation_id
      || (msg.phone_number ? (String(msg.phone_number) + '+' + owner) : '');
    if (!conversationId) {
      diagnostics.rejectedWrites++;
      return reject('missing_conversation', { id: msg.id });
    }
    return {
      id: msg.id,
      conversation_id: conversationId,
      phone_number: msg.phone_number,
      chat: msg.chat,
      role: msg.role,
      time: msg.time,
      timestamp: msg.timestamp || new Date(msg.time).getTime(),
      msg_id: msg.msg_id || '',
      // 发送方稳定身份：推送 / 回显 / cursor / 全量拉取靠它精确合并。
      // 必须持久化，否则「从缓存整页重绘」后这一身份丢失，同一条消息会被
      // 画成多条（文件重复 3 条的根因之一）。
      client_id: msg.client_id || '',
      local: msg.local === true,
      local_action_id: msg.local_action_id || '',
      filename: msg.filename || '',
      sender_name: msg.sender_name || '',
      quoted_sender: msg.quoted_sender || '',
      quoted_text: msg.quoted_text || '',
      quoted_msgid: msg.quoted_msgid || '',
      reaction: msg.reaction || '',
      recipient: owner,
      revoked: msg.revoked || false
    };
  }

  function canAccessConversation(conversationId) {
    if (isOwnedByCurrentAccount(ownerOfConversation(conversationId))) return true;
    diagnostics.rejectedReads++;
    reject('read_ownership', { conversation_id: conversationId });
    return false;
  }

  function diagnosticsSnapshot() {
    return Object.assign({ recipient: currentRecipient() }, diagnostics);
  }

  /**
   * 保存单条消息（Phase 34.1：必须先确定归属，跨账号/无归属拒绝写入）
   */
  async function saveMessage(msg) {
    const record = normalizeMessage(msg);
    if (!record) return;
    const database = await open();
    return new Promise((resolve, rejectPut) => {
      const tx = database.transaction(STORE_NAME, 'readwrite');
      const store = tx.objectStore(STORE_NAME);
      const req = store.put(record);
      req.onsuccess = () => resolve();
      req.onerror = () => rejectPut(req.error);
    });
  }

  /**
   * 批量保存消息（保留已有的 revoked 标记，防止刷新后被覆盖）
   */
  async function saveMessages(msgs) {
    if (!msgs || msgs.length === 0) return;
    // Phase 34.1：先规范化并剔除跨账号/无归属记录，再进入事务。
    const normalized = [];
    for (const m of msgs) {
      const rec = normalizeMessage(m);
      if (rec) normalized.push(rec);
    }
    if (!normalized.length) return;
    const database = await open();

    // 先读取所有已有记录的 revoked 标记（跳过无 id 的消息，避免死锁）
    const revokedIds = new Set();
    try {
      await new Promise((resolveRO) => {
        const readTx = database.transaction(STORE_NAME, 'readonly');
        const readStore = readTx.objectStore(STORE_NAME);
        let pending = 0;
        normalized.forEach(msg => {
          pending++;
          const getReq = readStore.get(msg.id);
          getReq.onsuccess = () => {
            if (getReq.result && getReq.result.revoked) {
              revokedIds.add(msg.id);
            }
            if (--pending === 0) resolveRO();
          };
          getReq.onerror = () => {
            if (--pending === 0) resolveRO();
          };
        });
        if (pending === 0) resolveRO();
      });
    } catch (_) { /* 读取失败不影响写入 */ }

    // 写入时保留已有的 revoked 标记
    return new Promise((resolve, rejectPut) => {
      const tx = database.transaction(STORE_NAME, 'readwrite');
      const store = tx.objectStore(STORE_NAME);
      normalized.forEach(msg => {
        store.put(Object.assign({}, msg, {
          revoked: revokedIds.has(msg.id) ? true : (msg.revoked || false)
        }));
      });
      tx.oncomplete = () => resolve();
      tx.onerror = () => rejectPut(tx.error);
    });
  }

  /**
   * 根据会话ID和分页参数获取消息
   * @param {string} conversationId - 会话ID (phone+recipient)
   * @param {number} limit - 每页数量
   * @param {number} beforeTimestamp - 获取此时间戳之前的消息
   */
  async function getMessages(conversationId, limit, beforeTimestamp) {
    if (!canAccessConversation(conversationId)) return [];
    const database = await open();
    const expiryTime = Date.now() - MAX_AGE_MS;
    return new Promise((resolve, reject) => {
      const tx = database.transaction(STORE_NAME, 'readonly');
      const store = tx.objectStore(STORE_NAME);
      const index = store.index('conv_time');
      // Phase 34.1：无 beforeTimestamp 时不要用 Date.now() 作为开区间上界，
      // 否则与查询同一毫秒写入的消息会被漏掉（真实 IndexedDB 同样如此）。
      const upper = beforeTimestamp ? (beforeTimestamp - 1) : Number.MAX_SAFE_INTEGER;
      const range = IDBKeyRange.bound(
        [conversationId, 0],
        [conversationId, upper],
        false, true
      );
      const results = [];
      const request = index.openCursor(range, 'prev');
      request.onsuccess = (e) => {
        const cursor = e.target.result;
        if (cursor && results.length < limit) {
          if (cursor.value.timestamp > expiryTime) {
            results.push(cursor.value);
          }
          cursor.continue();
        } else {
          resolve(results.reverse());
        }
      };
      request.onerror = () => reject(request.error);
    });
  }

  /**
   * 删除指定会话的所有消息
   */
  async function deleteByConversation(conversationId) {
    if (!canAccessConversation(conversationId)) return;
    const database = await open();
    return new Promise((resolve, reject) => {
      const tx = database.transaction(STORE_NAME, 'readwrite');
      const store = tx.objectStore(STORE_NAME);
      const index = store.index('conversation_id');
      const request = index.openCursor(IDBKeyRange.only(conversationId));
      request.onsuccess = (e) => {
        const cursor = e.target.result;
        if (cursor) {
          cursor.delete();
          cursor.continue();
        } else {
          resolve();
        }
      };
      request.onerror = () => reject(request.error);
    });
  }

  /**
   * 获取指定会话的全部消息(不过滤过期, 不限制条数)
   * @param {string} conversationId - 会话ID (phone+recipient)
   */
  async function getAllMessages(conversationId) {
    if (!canAccessConversation(conversationId)) return [];
    const database = await open();
    return new Promise((resolve, reject) => {
      const tx = database.transaction(STORE_NAME, 'readonly');
      const store = tx.objectStore(STORE_NAME);
      const index = store.index('conversation_id');
      const results = [];
      const request = index.openCursor(IDBKeyRange.only(conversationId));
      request.onsuccess = (e) => {
        const cursor = e.target.result;
        if (cursor) {
          results.push(cursor.value);
          cursor.continue();
        } else {
          resolve(results);
        }
      };
      request.onerror = () => reject(request.error);
    });
  }

  /**
   * 遍历全部消息, 返回每个 phone_number 的最新 timestamp
   * @returns {Object} {phone_number: latest_timestamp_ms, ...}
   */
  async function getLatestTimestampsByPhone(recipient) {
    const database = await open();
    const scope = recipient || _scriptScope();
    return new Promise((resolve, reject) => {
      const tx = database.transaction(STORE_NAME, 'readonly');
      const store = tx.objectStore(STORE_NAME);
      const request = store.openCursor();
      const phoneTimestamps = {};
      request.onsuccess = (e) => {
        const cursor = e.target.result;
        if (cursor) {
          const msg = cursor.value;
          // Phase 34.1：按「recipient 或 conversation_id 后缀」判定归属；
          // 无法判定归属的旧记录不计入当前账号的未读。
          const owner = ownerOfMessage(msg);
          if (!owner || (scope && String(owner) !== String(scope))) {
            cursor.continue();
            return;
          }
          const phone = msg.phone_number;
          if (phone) {
            const ts = msg.timestamp || 0;
            if (!phoneTimestamps[phone] || ts > phoneTimestamps[phone]) {
              phoneTimestamps[phone] = ts;
            }
          }
          cursor.continue();
        } else {
          resolve(phoneTimestamps);
        }
      };
      request.onerror = () => reject(request.error);
    });
  }

  /**
   * 清理过期消息
   */
  async function cleanExpired() {
    const database = await open();
    const expiryTime = Date.now() - MAX_AGE_MS;
    return new Promise((resolve, reject) => {
      const tx = database.transaction(STORE_NAME, 'readwrite');
      const store = tx.objectStore(STORE_NAME);
      const index = store.index('timestamp');
      const range = IDBKeyRange.upperBound(expiryTime);
      const request = index.openCursor(range);
      let count = 0;
      request.onsuccess = (e) => {
        const cursor = e.target.result;
        if (cursor) {
          cursor.delete();
          count++;
          cursor.continue();
        } else {
          resolve(count);
        }
      };
      request.onerror = () => reject(request.error);
    });
  }

  /**
   * 标记消息为已撤回
   * @param {string} id - 消息的 IndexedDB 主键 (id)
   */
  async function markMessageRevoked(id) {
    const database = await open();
    return new Promise((resolve, reject) => {
      const tx = database.transaction(STORE_NAME, 'readwrite');
      const store = tx.objectStore(STORE_NAME);
      const getReq = store.get(id);
      getReq.onsuccess = () => {
        const record = getReq.result;
        // Phase 34.1：撤回也只允许作用于当前账号的会话。
        if (record && !isOwnedByCurrentAccount(ownerOfMessage(record))) {
          diagnostics.rejectedWrites++;
          return;   // 静默拒绝跨账号撤回
        }
        if (record) {
          record.revoked = true;
          store.put(record);
        }
      };
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
    });
  }

  /**
   * Phase 33：话术缓存按「当前账号 + 客户」隔离。
   * 以前只用 phone 做主键，同一浏览器切换业务员时会读到上一个人的话术。
   */
  function _scriptScope() {
    try {
      return (typeof RECIPIENT !== 'undefined' && RECIPIENT) ? String(RECIPIENT) : '';
    } catch (e) { return ''; }
  }

  function _scriptKey(phone) {
    const scope = _scriptScope();
    return scope ? (scope + '|' + phone) : String(phone);
  }

  function _getScriptRaw(key) {
    return open().then(database => new Promise((resolve, reject) => {
      const tx = database.transaction(SCRIPT_STORE, 'readonly');
      const req = tx.objectStore(SCRIPT_STORE).get(key);
      req.onsuccess = () => resolve(req.result || null);
      req.onerror = () => reject(req.error);
    }));
  }

  /**
   * 保存客户的 AI 话术状态（按 账号+phone 覆盖存储）
   * @param {string} phone - 客户电话
   * @param {object} state - { aiText, imageUrl, customerType, dealThanksTag, manualChat }
   */
  async function saveScriptState(phone, state) {
    // Phase 34.1：没有登录账号时不允许写入（否则会产生新的无主缓存）
    if (!currentRecipient()) {
      diagnostics.rejectedWrites++;
      return;
    }
    const database = await open();
    return new Promise((resolve, reject) => {
      const tx = database.transaction(SCRIPT_STORE, 'readwrite');
      const store = tx.objectStore(SCRIPT_STORE);
      store.put({
        phone: _scriptKey(phone),
        owner: _scriptScope(),
        phone_number: String(phone),
        ...state
      });
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
    });
  }

  /**
   * 获取客户的 AI 话术状态（Phase 34.1）
   * - 只读当前账号命名空间；
   * - 不再回退到无 owner 的历史记录（无法证明归属的数据不能自动恢复）。
   *   历史记录如需保留，使用 quarantineLegacyScriptStates() 显式隔离。
   */
  async function getScriptState(phone) {
    if (!currentRecipient()) return null;
    return await _getScriptRaw(_scriptKey(phone));
  }

  /**
   * 一次性隔离历史无 owner 话术记录：写入 owner='__unowned__' + legacy=true。
   * 不删除、不改 keyPath；执行后这些记录不会再被任何账号读取。
   * @returns {Promise<number>} 被标记的记录数
   */
  async function quarantineLegacyScriptStates() {
    const database = await open();
    return new Promise((resolve, reject) => {
      const tx = database.transaction(SCRIPT_STORE, 'readwrite');
      const store = tx.objectStore(SCRIPT_STORE);
      const request = store.openCursor();
      let count = 0;
      request.onsuccess = (e) => {
        const cursor = e.target.result;
        if (!cursor) return;
        const rec = cursor.value || {};
        if (!rec.owner) {
          cursor.update(Object.assign({}, rec, { owner: '__unowned__', legacy: true }));
          count++;
        }
        cursor.continue();
      };
      tx.oncomplete = () => {
        diagnostics.unownedQuarantined += count;
        resolve(count);
      };
      tx.onerror = () => reject(tx.error);
    });
  }

  // 定期清理过期消息（每小时）
  // Phase 33：登记到 AppTasks（本地维护任务，不需要网络；页面隐藏时也允许执行）。
  if (window.AppTasks) {
    AppTasks.register('chat-cache-clean', {
      intervalMs: 3600000,
      pauseWhenHidden: false,
      catchUpOnVisible: false,
      run: () => cleanExpired().catch(() => {})
    });
  } else {
    setInterval(() => { cleanExpired().catch(() => {}); }, 3600000);
  }

  // 启动5秒后首次清理
  setTimeout(() => { cleanExpired().catch(() => {}); }, 5000);

  return {
    saveMessage, saveMessages, getMessages, getAllMessages,
    getLatestTimestampsByPhone, cleanExpired, deleteByConversation,
    markMessageRevoked, saveScriptState, getScriptState,
    quarantineLegacyScriptStates,
    close,
    isBlocked: () => blocked,
    diagnostics: diagnosticsSnapshot,
    ownerOfConversation,
    dbName: DB_NAME,
    dbVersion: DB_VERSION
  };
})();