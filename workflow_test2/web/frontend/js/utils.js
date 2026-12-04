// ===== 纯工具函数 =====

/**
 * 格式化电话号码，去掉 WhatsApp 的地址后缀（仅用于显示）。
 */
function formatPhoneForDisplay(phone) {
  if (!phone) return '';
  return String(phone).replace(/@[a-z.]+$/i, '');
}

/**
 * 客户端聊天身份（chat_id）规范化。
 *
 * `formatPhoneForDisplay()` 只用于显示；发消息/写缓存/拼 conversation_id
 * 必须用 chat_id，否则 @lid/@g.us 会被剥成裸数字，裸号客户又会和
 * 服务端的 @c.us 会话对不上（查不到消息）。
 */
function chatIdOf(phone) {
  const raw = String(phone == null ? '' : phone).trim();
  if (!raw) return '';
  const m = /^(.*?)(@[a-zA-Z.]+)$/.exec(raw);
  if (m) {
    const local = m[1].trim();
    const suffix = m[2].toLowerCase();
    if (suffix === '@c.us') {
      const digits = local.replace(/\D/g, '');
      return digits ? digits + '@c.us' : '';
    }
    if (suffix === '@lid' || suffix === '@g.us' || suffix === '@newsletter') {
      return local ? local + suffix : '';
    }
    return raw;   // 未知后缀原样保留，交给后端 fail closed
  }
  const digits = raw.replace(/\D/g, '');
  return digits.length >= 6 ? digits + '@c.us' : raw;
}

function isGroupChat(phone) {
  return /@g\.us$/i.test(String(phone || ''));
}


/**
 * 判断URL是否为媒体文件（识别 ultramsgmedia / 云存储域名，无扩展名的文件URL也能识别）
 * 注意：必须以 http(s):// 开头才算媒体。
 *      数据库里有些 PDF 消息只存了文件名（如 "swift.pdf"），没有真实网址，
 *      这种不能当媒体渲染，否则点击会变成相对路径打到 6003 被 IP 白名单拒绝。
 */
function isMediaUrl(str) {
  if (!str) return false;
  const s = String(str).trim();
  if (!/^https?:\/\//i.test(s)) return false;
  // 云存储媒体（文件名可能没有扩展名）直接认
  if (/ultramsgmedia|ultramsg\.com|amazonaws\.com|s3\./i.test(s)) return true;
  // 其它按扩展名认（去掉 query 再判断）
  const path = s.split('?')[0].split('#')[0];
  // 图片：名片图、案例图这些是我们自己 nginx 上的图，
  // 不走 ultramsgmedia/s3 域名，只能靠扩展名认出来（以前漏了，名片会显示成裸链接）
  if (/\.(jpg|jpeg|png|gif|webp|bmp|heic|avif|svg)$/i.test(path)) return true;
  return /\.(pdf|xlsx?|docx?|pptx?|zip|rar|7z|txt|csv|mp4|mov|avi|mkv|webm|m4v|3gp|ogg|opus|mp3|m4a|wav|aac|amr|dwg|dxf|step|stp|igs|iges|skp)$/i.test(path);
}

/**
 * 判断一条消息的媒体类型（image / video / audio / pdf / file / unknown）。
 *
 * 媒体去重不能只看「同侧 + 时间相近」：名片是图片、案例视频是视频，
 * 它们可能在同一分钟内发出。必须同时比较类型，否则会把名片当视频回显删掉。
 * 优先信 URL（S3 链接通常没有扩展名），再看数据库里的真实文件名。
 */
function mediaKindOf(chat, filename) {
  const text = String(chat || '').split('\n')[0].trim();
  const urlType = (typeof getMediaType === 'function')
    ? getMediaType(text) : 'unknown';
  if (urlType !== 'unknown') return urlType;
  const nameType = (typeof getMediaTypeFromName === 'function')
    ? getMediaTypeFromName(filename || '') : '';
  return nameType || 'unknown';
}

/** UltraMsg 把我们发出去的媒体二次转存成的、无扩展名的 S3 回显链接。 */
function isUltraMsgEchoUrl(chat) {
  const text = String(chat || '').split('\n')[0].trim();
  if (!/^https:\/\/s3\.eu-central-1\.amazonaws\.com\/ultramsgmedia\//i.test(text)) {
    return false;
  }
  return !/\.[a-z0-9]{1,5}(?:\?|$)/i.test(text);
}

/**
 * 找一条「回显」应该归属的原始媒体：同侧、带 filename、在回显之前 60 秒内、
 * 且取时间最近的一条。返回 null 表示没有可信归属，回显必须保留。
 *
 * 关键点：不能拿「任意一条原始媒体」做时间窗口匹配。名片图片（10:26:56）
 * 和案例视频（10:27:24）可能只差半分钟；旧实现用 ±15 分钟、任意 URL，
 * 结果名片被当成视频的 S3 回显删掉。
 *
 * @param {{time:number,role:string,filename?:string,kind?:string}} echo
 * @param {Array<{time:number,role:string,filename:string,kind?:string}>} originals
 * @param {number} windowMs
 */
function nearestPrecedingMediaOriginal(echo, originals, windowMs) {
  if (!echo || !echo.time) return null;
  if ((echo.filename || '').trim()) return null;
  if (echo.kind && echo.kind !== 'unknown') return null;
  const win = Number(windowMs) || 60000;
  let best = null;
  (originals || []).forEach(function (o) {
    if (!o || !o.time || !o.filename) return;
    if (String(o.role || '') !== String(echo.role || '')) return;
    if (o.time > echo.time || echo.time - o.time > win) return;
    if (!best || o.time >= best.time) best = o;
  });
  return best;
}

/**
 * 把 UltraMsg 二次转存的媒体链接换回我们自己的地址。
 *
 * 背景：名片图我们是从自己服务器（nginx 8080）发给 UltraMsg 的，
 * 但 UltraMsg 会先下载再存到它自己的 S3，回调里带回来的是 S3 链接 —— 
 * 那个域名在国内连不上，CRM 里就显示成空白/转圈。
 *
 * 映射表在 config.js 的 CARD_LOCAL_MAP 里维护：
 *   { "<ultramsgmedia 里的哈希>": "/images/xxx.jpg" }
 */
function resolveMediaUrl(url) {
  if (!url) return url;
  const s = String(url).trim();
  const m = s.match(/ultramsgmedia\/[^/]+\/[^/]+\/([0-9a-f]{8,})/i);
  if (m) {
    const map = (typeof CARD_LOCAL_MAP !== 'undefined' && CARD_LOCAL_MAP) ? CARD_LOCAL_MAP : {};
    const local = map[m[1].toLowerCase()];
    if (local) return local;
  }
  // S3 / UltraMsg 媒体在部分网络不可直连，且 S3 会阻止 iframe 预览。
  // 统一走 6003 同源代理；代理只允许白名单域名。
  try {
    const u = new URL(s);
    if (/^(.*\.)?amazonaws\.com$/i.test(u.hostname)
        || /^(.*\.)?ultramsg\.com$/i.test(u.hostname)) {
      return `${BASE_URL}/media/proxy?url=${encodeURIComponent(s)}`;
    }
  } catch (e) { /* 相对地址保持原样 */ }
  return s;
}

/**
 * 拆「媒体地址 + 说明文字」。
 *
 * 图片/文件消息的说明文字（caption）入库时拼在地址的下一行：
 *     https://s3.../f001e527...
 *     这是一句说明文字
 * 所有把 msg.chat 当 URL 用的地方都必须先经过这里，否则会把
 * 「地址 + 换行 + 文字」整串当 URL，图片就渲染成文件卡片。
 *
 * 返回 { url: '地址', caption: '说明文字（可能为空）' }
 */
function splitMediaChat(chat) {
  const raw = String(chat == null ? '' : chat);
  const nl = raw.indexOf('\n');
  if (nl <= 0) return { url: raw.trim(), caption: '' };
  const first = raw.slice(0, nl).trim();
  if (!isMediaUrl(first)) return { url: raw.trim(), caption: '' };
  return { url: first, caption: raw.slice(nl + 1).trim() };
}

// 文件名判断用的扩展名（文档 / 图片 / 视频 / 语音，与 media-viewer 的类型表保持一致）
const MEDIA_NAME_EXT = /\.(pdf|xlsx?|docx?|pptx?|zip|rar|7z|txt|csv|json|dwg|dxf|step|stp|igs|iges|skp|jpg|jpeg|png|gif|webp|bmp|heic|mp4|mov|avi|mkv|webm|m4v|3gp|ogg|opus|oga|mp3|m4a|wav|aac|amr)$/i;
// n8n 会给文档类补一个 "[document] " 前缀，它是类型标记，不是文件名的一部分
const MEDIA_NAME_PREFIX = /^\s*\[(document|file|image|video|audio|voice|ptt|sticker|文档|文件|图片|视频|语音)\]\s*/i;

/** 这段话看起来是不是一个文件名？（不是句子、不是 URL） */
function looksLikeFileName(text) {
  const raw = String(text == null ? '' : text).replace(MEDIA_NAME_PREFIX, '').trim();
  if (!raw || raw.length > 120) return false;
  if (/[\r\n]/.test(raw)) return false;
  if (/^https?:\/\//i.test(raw)) return false;
  return MEDIA_NAME_EXT.test(raw);
}

/**
 * 媒体消息的显示文件名。
 *
 * 背景：`chat_history_archive.filename` 只有少数记录有值（UltraMsg 回调大多不带
 * 文件名）；但文件名其实常常就写在消息正文的第二行 —— 我们发文件时把文件名当
 * 说明文字带过去，客户发文件时 n8n 也把 filename 拼在地址后面。
 * 所以「库里没名字」时退一步用说明文字，前提是它长得像个文件名。
 *
 * @param {string} filename 数据库里的 filename 字段（可能为空）
 * @param {string} caption  消息正文第二行（说明文字）
 * @returns {string} 显示用文件名；都没有则返回空串
 */
function mediaDisplayName(filename, caption) {
  const f = String(filename == null ? '' : filename).trim();
  if (f) return f;
  const c = String(caption == null ? '' : caption).replace(MEDIA_NAME_PREFIX, '').trim();
  return looksLikeFileName(c) ? c : '';
}

/**
 * 说明文字是不是就是最终显示的文件名？
 * 是的话，气泡里就不要再把同一段文字当说明重复显示一遍（卡片标题已经是它）。
 *
 * 注意：不能只看「filename 是否为空」——回填历史数据之后 filename 有值了，
 * 但说明文字还是同一串文件名，仍然不能显示两遍。所以这里比较「归一化后的文字」。
 */
function mediaCaptionIsName(filename, caption) {
  const name = mediaDisplayName(filename, caption);
  if (!name) return false;
  const normalized = String(caption == null ? '' : caption)
    .replace(MEDIA_NAME_PREFIX, '').trim();
  return normalized === name;
}

/**
 * 拆出消息里带的引用，两种来源都认：
 *   ① 我方发出的 WhatsApp 原生文本引用（开头连续的 "> " 行）：
 *        > *Customer*: I want LED screen quotation
 *        >
 *        The price is xxx USD
 *   ② 客户在 WhatsApp 里引用后回复，n8n 在正文尾部拼的 " [replying to: 原话]"
 * 返回 { quote: 'Customer: I want LED screen quotation', body: 'The price is xxx USD' }
 * 没有引用时返回 { quote: '', body: 原文 }
 */
function splitLeadingQuote(text) {
  let raw = String(text || '');
  // 库里有些记录存成 "ai: > *Customer*: ..."，前缀会让引用块识别不到。
  // 只在「前缀后面紧跟 > 」时去掉它，其它消息的显示保持原样。
  const prefix = raw.match(/^\s*(?:user|ai|assistant)\s*:\s*(?=>)/i);
  if (prefix) raw = raw.slice(prefix[0].length);

  const lines = raw.split('\n');
  const quoteLines = [];
  let i = 0;
  while (i < lines.length && lines[i].trim().startsWith('>')) {
    quoteLines.push(lines[i].replace(/^\s*>\s?/, ''));
    i++;
  }

  if (!quoteLines.length) {
    // ② 尾巴上的 "[replying to: ...]"
    const tail = raw.match(/\[replying to:\s*([\s\S]*?)\]\s*$/i);
    if (tail) {
      const inner = tail[1].trim();
      const body = raw.slice(0, tail.index).trimEnd();
      // n8n 偶尔拼出 "undefined"，这种引用没意义，直接丢掉
      if (!inner || inner.toLowerCase() === 'undefined') return { quote: '', body };
      return { quote: inner, body };
    }
    return { quote: '', body: raw };
  }

  while (i < lines.length && !lines[i].trim()) i++;
  const quote = quoteLines.join('\n').trim()
    // WhatsApp 的 *加粗* 在网页里按纯文本显示，去掉星号更干净
    .replace(/\*([^*\n]+)\*/g, '$1');
  return { quote, body: lines.slice(i).join('\n') };
}

// ===== 客户星级/跟进状态/备注 读写（基于服务端数据 + 内存缓存） =====

/**
 * 从 customers 数组中查找客户对象
 */
function _findCustomer(phone) {
  return customers.find(c => c.phone_number === phone);
}

/**
 * 获取客户跟进状态（以服务端 customers 数据为准）
 *
 * 以前服务端返回空值时回退 localStorage 备份；那条路会让「已经清掉的标签」
 * 在本浏览器里复活（另一个页面/另一台设备清空后，这里还显示旧值）。
 * 只有连客户对象都找不到时（列表没加载出来）才用本地备份。
 */
function getFollowStatus(phone) {
  const cust = _findCustomer(phone);
  if (cust) return cust.follow_lable || '';
  // 兜底：客户对象缺失时才用本地备份
  try {
    return localStorage.getItem(`star_data_${phone}`) ? (JSON.parse(localStorage.getItem(`star_data_${phone}`)).follow_lable || '') : '';
  } catch (e) { return ''; }
}

/**
 * 保存客户跟进状态 → 调用后端接口持久化到 MySQL
 *
 * 清除时必须发空字符串而不是 null：写库链路（6001 customer_stars_batch2）
 * 把 null 解释成「这个字段没传，别动它」，发 null 等于什么都没清。
 */
async function setFollowStatus(phone, status) {
  const cleanStatus = status || '';
  // 先更新内存缓存，保证界面即时响应
  const cust = _findCustomer(phone);
  if (cust) cust.follow_lable = cleanStatus || null;
  // 写本地备份（后端偶发返回 NULL 时前端仍能显示）
  try {
    const backup = JSON.parse(localStorage.getItem(`star_data_${phone}`) || '{}');
    backup.follow_lable = cleanStatus;
    localStorage.setItem(`star_data_${phone}`, JSON.stringify(backup));
  } catch (e) {}
  // 异步持久化到服务端
  await updateCustomerStars(phone, { follow_lable: cleanStatus });
}

/**
 * 获取客户星级（以服务端 customers 数据为准，客户对象缺失才回退本地备份）
 */
function getStarRating(phone) {
  const cust = _findCustomer(phone);
  if (cust) return cust.star_rating || '';
  // 兜底：客户对象缺失时才用本地备份
  try {
    return localStorage.getItem(`star_data_${phone}`) ? (JSON.parse(localStorage.getItem(`star_data_${phone}`)).star_rating || '') : '';
  } catch (e) { return ''; }
}

/**
 * 保存客户星级 → 调用后端接口持久化到 MySQL
 */
async function setStarRating(phone, rating) {
  const cleanRating = rating || '';
  // 先更新内存缓存，保证界面即时响应
  const cust = _findCustomer(phone);
  if (cust) cust.star_rating = cleanRating || null;
  // 写本地备份
  try {
    const backup = JSON.parse(localStorage.getItem(`star_data_${phone}`) || '{}');
    backup.star_rating = cleanRating;
    localStorage.setItem(`star_data_${phone}`, JSON.stringify(backup));
  } catch (e) {}
  // 异步持久化到服务端（清除时必须是空字符串，null 会被当成“不修改”）
  await updateCustomerStars(phone, { star_rating: cleanRating });
}

/**
 * 获取客户备注（以服务端 customers 数据为准，客户对象缺失才回退本地备份）
 */
function getCustomerRemarks(phone) {
  const cust = _findCustomer(phone);
  if (cust) return cust.remarks || '';
  // 兜底：客户对象缺失时才用本地备份
  try {
    return localStorage.getItem(`star_data_${phone}`) ? (JSON.parse(localStorage.getItem(`star_data_${phone}`)).remarks || '') : '';
  } catch (e) { return ''; }
}

/**
 * 保存客户备注 → 调用后端接口持久化到 MySQL
 */
async function setCustomerRemarks(phone, remarks) {
  const cleanRemarks = remarks || '';
  // 先更新内存缓存，保证界面即时响应
  const cust = _findCustomer(phone);
  if (cust) cust.remarks = cleanRemarks || null;
  // 写本地备份
  try {
    const backup = JSON.parse(localStorage.getItem(`star_data_${phone}`) || '{}');
    backup.remarks = cleanRemarks;
    localStorage.setItem(`star_data_${phone}`, JSON.stringify(backup));
  } catch (e) {}
  // 异步持久化到服务端（清除时必须是空字符串，null 会被当成“不修改”）
  await updateCustomerStars(phone, { remarks: cleanRemarks });
}

/**
 * 判断是否置顶（重点客户）
 *
 * 以前存在 localStorage，导致"每个浏览器一套置顶"——业务那边置顶了，
 * 我这边完全看不到。现在以数据库为准（new_client.is_pinned），
 * localStorage 只留作老数据的兜底。
 */
function isImportantCustomer(phone) {
  const cust = (typeof customers !== 'undefined' && customers)
    ? customers.find(c => c.phone_number === phone)
    : null;
  if (cust && cust.is_pinned !== undefined && cust.is_pinned !== null) {
    return Number(cust.is_pinned) === 1;
  }
  // 兜底：老浏览器里的本地置顶（迁移期用，接口返回后就不再走这里）
  return localStorage.getItem(`important_${phone}`) === '1';
}

/**
 * 切换置顶 —— 写数据库，所有人、所有设备看到同一份状态
 * @returns {Promise<boolean>} 切换后的状态
 */
/**
 * 一次性迁移：把老版本存在 localStorage 里的置顶，写进当前业务员的数据库记录。
 *
 * 背景：以前置顶存在 localStorage（每个浏览器一套），后来改成数据库全局字段
 * （又变成所有业务员共用），现在改成「每个业务员各自一套」。
 * 为了不让老的置顶凭空消失，这里把本地标记补写进数据库，成功后删掉本地 key。
 */
async function migrateLocalPinsToDb() {
  if (window.__pinMigrated) return;
  window.__pinMigrated = true;

  try {
    const keys = [];
    for (let i = 0; i < localStorage.length; i++) {
      const k = localStorage.key(i);
      if (k && k.indexOf('important_') === 0 && localStorage.getItem(k) === '1') {
        keys.push(k);
      }
    }
    if (!keys.length) return;

    const base = (typeof BASE_URL !== 'undefined' && BASE_URL) ? BASE_URL : window.location.origin;
    const rec = (typeof RECIPIENT !== 'undefined' && RECIPIENT) ? RECIPIENT : '';

    for (const k of keys) {
      const phone = k.slice('important_'.length);
      const cust = (typeof customers !== 'undefined' && customers)
        ? customers.find(c => c.phone_number === phone) : null;
      // 数据库里已经是置顶了 → 只清本地标记
      if (cust && Number(cust.is_pinned) === 1) {
        localStorage.removeItem(k);
        continue;
      }
      try {
        await apiFetch(`${base}/follower/pin?phone=${encodeURIComponent(phone)}`
          + `&pinned=1&recipient=${encodeURIComponent(rec)}`, { method: 'POST' });
        if (cust) cust.is_pinned = 1;
        localStorage.removeItem(k);
      } catch (e) {
        console.warn('[置顶迁移] 失败，保留本地标记:', phone, e);
      }
    }
    if (typeof renderCustomerList === 'function') renderCustomerList();
  } catch (e) {
    console.warn('[置顶迁移] 跳过:', e);
  }
}


async function toggleImportantCustomer(phone) {
  const next = !isImportantCustomer(phone);

  // 先改内存，界面立刻响应
  const cust = (typeof customers !== 'undefined' && customers)
    ? customers.find(c => c.phone_number === phone)
    : null;
  if (cust) cust.is_pinned = next ? 1 : 0;
  // 顺手清掉旧的本地标记，避免它盖住数据库的值
  localStorage.removeItem(`important_${phone}`);

  try {
    const base = (typeof BASE_URL !== 'undefined' && BASE_URL) ? BASE_URL : window.location.origin;
    const _rec = (typeof RECIPIENT !== 'undefined' && RECIPIENT) ? RECIPIENT : '';
    await apiFetch(`${base}/follower/pin?phone=${encodeURIComponent(phone)}`
      + `&pinned=${next ? 1 : 0}&recipient=${encodeURIComponent(_rec)}`, {
      method: 'POST',
    });
  } catch (e) {
    console.error('[置顶] 写数据库失败:', e);
  }
  return next;
}

/**
 * 获取客户别名
 */
function getCustomerAlias(phone) {
  return localStorage.getItem(`alias_${phone}`) || '';
}

/**
 * 设置客户别名
 */
function setCustomerAlias(phone, alias) {
  if (alias.trim()) {
    localStorage.setItem(`alias_${phone}`, alias.trim());
  } else {
    localStorage.removeItem(`alias_${phone}`);
  }
}

/**
 * 获取客户显示名称（别名优先 → pushname → 格式化后的电话）
 */
function getCustomerDisplayName(phone) {
  const alias = getCustomerAlias(phone);
  if (alias) return alias;
  // 从服务器返回的客户数据中查找 pushname
  const list = (typeof customers !== 'undefined' && Array.isArray(customers)) ? customers : [];
  const customer = list.find(c => c.phone_number === phone);
  if (customer && customer.pushname) return customer.pushname;
  return formatPhoneForDisplay(phone);
}

/**
 * 聊天气泡左侧头像显示什么。
 *
 * 规则（2026-11-27 明确）：
 *  - 群聊里有发送者名字 → 用**发送者 WhatsApp 名字**（去掉尾部的号码）；
 *  - 否则（单聊、或在没有发送者名字的频道）→ 用客户显示名：
 *    别名 → pushname → 手机号；
 *  - 都没有才用「?」。
 * 也就是说：每个客户都会有一个标记，没名字的客户就标手机号。
 */
function getAvatarLabel(phone, senderName) {
  const sender = String(senderName || '')
    .replace(/\s*\(\d{6,}\)\s*$/, '')   // "Mary Jane (8613...)" → "Mary Jane"
    .trim();
  if (sender) return sender;
  return String(getCustomerDisplayName(phone) || '').trim();
}

/** 头像上显示的首字符（支持中文与 emoji，不会截断代理对）。 */
function getAvatarChar(phone, senderName) {
  const label = getAvatarLabel(phone, senderName);
  const chars = Array.from(label);
  return (chars[0] || '?').toUpperCase();
}

/**
 * 引用条里显示的「客户称呼」：别名 / pushname 优先，没有名字就用手机号。
 * 手机号太长时省略中间：8619926823167 -> 861992…3167
 */
function getQuoteCustomerLabel(phone) {
  const p = String(phone || '').trim();
  const alias = getCustomerAlias(p);
  const customer = customers.find(c => c.phone_number === p);
  let name = String(alias || (customer && customer.pushname) || '').trim();
  if (name) {
    // WhatsApp 的 * _ ~ ` 是格式符号，名字里带这些会把引用条弄乱
    name = name.replace(/[*_~`]/g, '').replace(/\s+/g, ' ').trim();
    if (name.length > 24) name = name.slice(0, 23) + '…';
    return name;
  }
  const digits = formatPhoneForDisplay(p).replace(/[^\d+]/g, '');
  if (!digits) return 'Customer';
  if (digits.length > 14) return digits.slice(0, 6) + '…' + digits.slice(-4);
  return digits;
}

/**
 * 引用条开头的称呼本地化：老数据发出去时写死了 "Customer:" / "Me:"，
 * 展示时换成客户真实名字（没有名字就用手机号）。
 */
function localizeQuoteLabel(quote, phone) {
  const q = String(quote || '');
  const m = q.match(/^(Customer|客户|Me|我)\s*:\s*/);
  if (!m) return q;
  const isCustomer = (m[1] === 'Customer' || m[1] === '客户');
  const label = isCustomer ? getQuoteCustomerLabel(phone) : 'Me';
  return label + ': ' + q.slice(m[0].length);
}

/**
 * 引用条开头的「谁说的」→ 应该跳到哪一侧的消息。
 *
 * 返回 'ai'（我方）/ 'user'（客户侧）/ ''（没有前缀）。
 *
 * 背景：引用条会写成 "Me: ..." 或 "客户名: ..."。以前点引用一律假设
 * 「引的是对方的消息」，所以引用**自己发出的**消息永远找不到、只弹提示。
 */
function quotePrefixSide(quoteText) {
  const m = String(quoteText || '').match(/^\s*(?:>\s*)?\*?([^*:\n]{1,40})\*?\s*:/);
  if (!m) return '';
  const prefix = m[1].trim();
  if (!prefix) return '';
  return /^(me|我|本人|自己)$/i.test(prefix) ? 'ai' : 'user';
}

// ===== 提醒日期相关工具 =====

/**
 * 获取提醒日期（YYYY-MM-DD）
 */
function getReminderDate(phone) {
  const raw = localStorage.getItem(`reminder_${phone}`);
  if (!raw) return '';
  try { return JSON.parse(raw).date || raw; } catch (e) { return raw; }
}

/**
 * 获取提醒时间（HH:mm），老数据没有这一项就返回空串
 */
function getReminderTime(phone) {
  const raw = localStorage.getItem(`reminder_${phone}`);
  if (!raw) return '';
  try { return JSON.parse(raw).time || ''; } catch (e) { return ''; }
}

/**
 * 获取提醒消息
 */
function getReminderMessage(phone) {
  const raw = localStorage.getItem(`reminder_${phone}`);
  if (!raw) return '';
  try { return JSON.parse(raw).message || ''; } catch (e) { return ''; }
}

/** 把「日期 + 时间」拼成一句话，给界面显示用 */
function formatReminderAt(date, time) {
  if (!date) return '';
  return time ? `${date} ${time}` : date;
}

/**
 * 提醒对应的具体时刻。
 * 老数据没有时间 → 按当天 00:00 算（保持原来的"当天就提醒"行为）。
 */
function reminderDateTime(r) {
  if (!r || !r.date) return null;
  const t = (r.time || '00:00');
  const d = new Date(`${r.date}T${t}:00`);
  return isNaN(d.getTime()) ? null : d;
}

/**
 * 清掉这个客户所有「已查看」标记（新设/修改提醒后要重新亮铃铛）
 */
function clearReminderSeen(phone) {
  const prefix = `reminder_seen_${phone}`;
  const doomed = [];
  for (let i = 0; i < localStorage.length; i++) {
    const k = localStorage.key(i);
    if (k && k.startsWith(prefix)) doomed.push(k);
  }
  doomed.forEach(k => localStorage.removeItem(k));
}

/**
 * 设置提醒
 * @param {string} phone
 * @param {string} date  YYYY-MM-DD
 * @param {string} message
 * @param {string} time  HH:mm（可选，不传就不限具体时刻）
 */
function setReminder(phone, date, message, time) {
  const payload = { date, message: (message || '').trim() };
  if (time) payload.time = time;
  localStorage.setItem(`reminder_${phone}`, JSON.stringify(payload));
  clearReminderSeen(phone);
}

/**
 * 清除提醒
 */
function clearReminderDate(phone) {
  localStorage.removeItem(`reminder_${phone}`);
  clearReminderSeen(phone);
}

/**
 * 获取所有提醒
 */
function getAllReminders() {
  const reminders = [];
  for (let i = 0; i < localStorage.length; i++) {
    const key = localStorage.key(i);
    if (key && key.startsWith('reminder_') && !key.startsWith('reminder_seen_')) {
      const phone = key.replace('reminder_', '');
      reminders.push({
        phone,
        date: getReminderDate(phone),
        time: getReminderTime(phone),
        message: getReminderMessage(phone)
      });
    }
  }
  // 按时间从早到晚排，通知列表看着顺
  reminders.sort((a, b) => {
    const ta = reminderDateTime(a), tb = reminderDateTime(b);
    return (ta ? ta.getTime() : 0) - (tb ? tb.getTime() : 0);
  });
  return reminders;
}

/**
 * 获取已到期的提醒（精确到分钟）
 */
function getDueReminders() {
  const now = new Date();
  const allReminders = getAllReminders();
  return allReminders.filter(r => {
    const at = reminderDateTime(r);
    return at ? at <= now : false;
  });
}

/**
 * 「这条提醒」的唯一键：手机号 + 日期 + 时间。
 * 以前只用手机号，导致点过一次铃铛后，这个客户以后所有提醒都被当成"已看过"，
 * 再也不会亮铃铛（哪怕新设的提醒还没到时间）。
 */
function reminderSeenKey(r) {
  if (!r) return '';
  const phone = typeof r === 'string' ? r : r.phone;
  const date = typeof r === 'string' ? '' : (r.date || '');
  const time = typeof r === 'string' ? '' : (r.time || '');
  return `reminder_seen_${phone}_${date}_${time}`;
}

/**
 * 判断这条提醒是否已查看过（只影响 NEW 标记，不影响铃铛是否亮）
 * 传对象 {phone,date,time} 或直接传 phone 都可以
 */
function isReminderSeen(r) {
  const key = reminderSeenKey(r);
  return key ? localStorage.getItem(key) === '1' : false;
}

/**
 * 标记这条提醒为已查看
 */
function markReminderSeen(r) {
  const key = reminderSeenKey(r);
  if (key) localStorage.setItem(key, '1');
}

/**
 * 获取未查看的到期提醒
 */
function getUnseenDueReminders() {
  return getDueReminders().filter(r => !isReminderSeen(r));
}

/**
 * 将所有到期提醒标记为已查看（只是去掉 NEW 标记，不会让铃铛熄灭）
 */
function markAllDueAsSeen() {
  getDueReminders().forEach(r => markReminderSeen(r));
}

/**
 * 转义 HTML 特殊字符（Phase 33）
 *
 * 旧实现只转义 < 和 >，只能用于文本节点；一旦放进属性（value="…"、src="…"、
 * title="…"、data-*），一个双引号就能逃逸出属性并注入事件处理器。
 * 现在统一转义 & < > " '，并容忍 null/undefined/数字。
 * 需要 URL 语义校验时用 DomSafe.safeUrl / isHttpUrl，不要只靠转义。
 */
function escapeHtml(str) {
  if (window.DomSafe && typeof DomSafe.escapeHtml === 'function') {
    return DomSafe.escapeHtml(str);
  }
  if (str === null || str === undefined) return '';
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}