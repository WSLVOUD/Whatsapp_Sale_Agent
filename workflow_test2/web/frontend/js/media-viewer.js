// ===== 聊天媒体展示（图片 / 视频 / 语音 / PDF / 其他文件） =====
// 设计要点：
//   · 图片   → 缩略图，点击弹窗放大（不跳转新标签）
//   · 视频   → 240px 小框内嵌播放（不自动播放），右上角 🔍 放大
//   · 语音   → 紧凑播放器（靠 videoWidth===0 自动识别，避免出现黑框）
//   · PDF    → 文件卡片，点击弹窗内嵌预览（带兜底）
//   · 其他   → 文件卡片 + 下载
//   · 无扩展名的媒体 URL（UltraMsg / 云存储）→ 先试图片，失败再试视频，最后退成文件卡片
// 注意：不显示文件大小（数据库里没有）

const MEDIA_VIDEO_EXT = /\.(mp4|mov|avi|mkv|webm|m4v|3gp)$/i;
const MEDIA_IMAGE_EXT = /\.(jpg|jpeg|png|gif|webp|bmp|heic)$/i;
const MEDIA_PDF_EXT = /\.pdf$/i;
const MEDIA_AUDIO_EXT = /\.(ogg|opus|oga|mp3|m4a|wav|aac|amr)$/i;
const MEDIA_FILE_EXT = /\.(xlsx?|docx?|pptx?|zip|rar|7z|txt|csv|json|dwg|dxf|step|stp|igs|iges|skp)$/i;

/** 代理地址还原成原始媒体地址（类型/文件名判断用） */
function _effectiveMediaUrl(url) {
  const s = String(url || '');
  const marker = '/media/proxy?url=';
  const i = s.indexOf(marker);
  if (i < 0) return s;
  try {
    const raw = s.slice(i + marker.length).split('&')[0];
    return decodeURIComponent(raw);
  } catch (e) {
    return s;
  }
}

/** 去掉 url 的 query / hash */
function _mediaStripQuery(url) {
  return _effectiveMediaUrl(url).split('?')[0].split('#')[0];
}

/** 判断媒体类型：image / video / audio / pdf / file / unknown */
function getMediaType(url) {
  const u = _mediaStripQuery(url);
  if (MEDIA_PDF_EXT.test(u)) return 'pdf';
  if (MEDIA_VIDEO_EXT.test(u)) return 'video';
  if (MEDIA_AUDIO_EXT.test(u)) return 'audio';
  if (MEDIA_IMAGE_EXT.test(u)) return 'image';
  if (MEDIA_FILE_EXT.test(u)) return 'file';
  return 'unknown';
}

/** 从 URL 取文件名 */
function _isHashLikeName(name) {
  // UltraMsg / WhatsApp 存储的文件名常常是一长串十六进制哈希，没有可读意义
  const base = String(name || '').replace(/\.[a-z0-9]{1,5}$/i, '');
  if (base.length < 16) return false;
  // 纯十六进制 / 数字字母混杂且没有空格、下划线、中文
  return /^[0-9a-f]{16,}$/i.test(base) || /^[0-9a-z]{16,}$/i.test(base) && !/[\s_-]/.test(base);
}

function _readableFileLabel(url) {
  const u = String(url || '').toLowerCase();
  const ext = (u.match(/\.([a-z0-9]{1,5})(?:[?#]|$)/) || [])[1] || '';
  if (ext === 'pdf') return 'PDF 文档';
  if (['png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp'].includes(ext)) return '图片';
  if (['mp4', 'mov', 'avi', 'mkv', 'webm'].includes(ext)) return '视频';
  if (['mp3', 'ogg', 'wav', 'm4a', 'opus'].includes(ext)) return '语音';
  if (['xls', 'xlsx', 'csv'].includes(ext)) return 'Excel 表格';
  if (['doc', 'docx'].includes(ext)) return 'Word 文档';
  if (['zip', 'rar', '7z'].includes(ext)) return '压缩包';
  if (ext) return '文件 .' + ext;
  // 没有扩展名：按 URL 特征猜
  if (u.includes('document') || u.includes('.pdf')) return 'PDF 文档';
  if (u.includes('image')) return '图片';
  if (u.includes('video')) return '视频';
  if (u.includes('audio') || u.includes('ptt')) return '语音';
  return '文件';
}

function getFileNameFromUrl(url) {
  try {
    const u = _mediaStripQuery(url);
    const last = decodeURIComponent(u.substring(u.lastIndexOf('/') + 1));
    if (!last) return _readableFileLabel(url);
    // ① uuid/md5 前缀 + 下划线 + 原始名 → 只留原始名
    const stripped = last.replace(/^[0-9a-f]{16,}[_-]/i, '');
    if (stripped && stripped !== last && !_isHashLikeName(stripped)) {
      return stripped.length > 60 ? stripped.slice(0, 57) + '...' : stripped;
    }
    // ② 纯哈希名 → 换成「类型 + 扩展名」的可读标签
    if (_isHashLikeName(last)) {
      const ext = (last.match(/\.([a-z0-9]{1,5})$/i) || [])[1] || '';
      const label = _readableFileLabel(url);
      return ext && !label.includes('.') ? `${label}.${ext}` : label;
    }
    return last.length > 60 ? last.slice(0, 57) + '...' : last;
  } catch (e) {
    return _readableFileLabel(url);
  }
}


/**
 * 下载时要用哪个文件名。
 *
 * 只有「带扩展名」的名字才交给 download 属性；否则留空，让服务端按
 * Content-Type 补扩展名（媒体代理会返回 `xxx.jpg / xxx.pdf`）。
 * 因为没有扩展名的文件存下来，系统不知道用什么程序打开，双击就是乱码。
 */
function _downloadName(name) {
  const n = String(name || '').trim();
  return /\.[A-Za-z0-9]{1,5}$/.test(n) ? n : '';
}

/** 小按钮 */
function _mediaBtn(text, className, onClick) {
  const b = document.createElement('button');
  b.type = 'button';
  b.className = className;
  b.textContent = text;
  b.addEventListener('click', (e) => {
    e.preventDefault();
    e.stopPropagation();
    onClick(e);
  });
  return b;
}

/** 语音/音频紧凑播放器 + 转文字 / 翻译 */
function _buildAudioBox(url, name) {
  const wrap = document.createElement('div');
  wrap.className = 'media-audio-wrap';
  wrap.title = name || '语音消息';

  const row = document.createElement('div');
  row.className = 'media-audio-row';

  const icon = document.createElement('span');
  icon.className = 'media-audio-icon';
  icon.textContent = '🎤';

  const a = document.createElement('audio');
  a.src = url;
  a.controls = true;
  a.preload = 'metadata';
  a.className = 'media-audio';

  row.appendChild(icon);
  row.appendChild(a);
  wrap.appendChild(row);

  // 语音下方的文字区（转写 + 译文）
  const textBox = document.createElement('div');
  textBox.className = 'media-audio-text';
  textBox.style.display = 'none';
  wrap.appendChild(textBox);

  const actions = document.createElement('div');
  actions.className = 'media-audio-actions';
  // 用和消息气泡上「译」完全一样的样式，视觉统一
  const transBtn = _mediaBtn('转文字', 'chat-msg-translate-btn', () => runTranscribe());
  actions.appendChild(transBtn);
  wrap.appendChild(actions);

  let transcript = '';
  let translated = false;

  function show(text, isTranslation) {
    textBox.style.display = 'block';
    const cls = isTranslation ? 'media-audio-translation' : 'media-audio-original';
    // 同一种内容只留一条：重复点「转文字」时不要把提示叠起来
    Array.prototype.forEach.call(textBox.querySelectorAll('.' + cls), function (el) {
      el.remove();
    });
    const el = document.createElement('div');
    el.className = cls;
    el.textContent = text;
    textBox.appendChild(el);
  }

  async function runTranscribe() {
    transBtn.disabled = true;
    transBtn.textContent = '识别中…';
    textBox.innerHTML = '';
    try {
      // 音频由后端自己去下载，所以要给它**上游地址**（S3 / UltraMsg 原始链接）。
      // 不能把 /media/proxy?url=... 这种本站代理地址发过去：
      // 后端会把它当成普通 URL 再按 "?" 截断，代理少参数 → 422（生产就是这个报错）。
      const sourceUrl = (typeof _effectiveMediaUrl === 'function') ? _effectiveMediaUrl(url) : url;
      const r = await apiFetch(`${BASE_URL}/follower/voice_text?url=${encodeURIComponent(sourceUrl)}`);
      const d = await r.json();
      if (d && (d.state === 'success') && (d.text || '').trim()) {
        transcript = d.text.trim();
        show(transcript, false);
        transBtn.style.display = 'none';
        const trBtn = _mediaBtn('译', 'chat-msg-translate-btn', async () => {
          trBtn.disabled = true;
          trBtn.textContent = '翻译中…';
          try {
            const t = await apiFetch(
              `${BASE_URL}/agents/translate?text=${encodeURIComponent(transcript)}&to=zh`,
              { method: 'POST' });
            const td = await t.json();
            if (td && td.translation) {
              show(td.translation, true);
              trBtn.style.display = 'none';
              translated = true;
            } else {
              trBtn.textContent = '译';
              trBtn.disabled = false;
            }
          } catch (e) {
            trBtn.textContent = '译';
            trBtn.disabled = false;
          }
        });
        actions.appendChild(trBtn);
      } else {
        const msg = (d && (d.message || d.error)) || '识别失败';
        transBtn.textContent = '转文字';
        transBtn.disabled = false;
        textBox.style.display = 'block';
        show('（' + msg + '）', false);
      }
    } catch (e) {
      transBtn.textContent = '转文字';
      transBtn.disabled = false;
    }
  }

  return wrap;
}

/** 视频小框（240px）+ 放大按钮 */
function _buildVideoBox(url, name) {
  const wrap = document.createElement('div');
  wrap.className = 'media-video-wrap';

  const v = document.createElement('video');
  v.src = url;
  v.controls = true;
  v.preload = 'metadata';
  v.playsInline = true;
  v.className = 'media-video';

  // 关键：读到元数据后如果没有任何视频轨（videoWidth === 0），说明是语音，
  // 直接换成紧凑的音频播放器，避免显示成一个空的黑色视频框
  v.addEventListener('loadedmetadata', () => {
    if (!v.videoWidth && !v.videoHeight) {
      const audioBox = _buildAudioBox(url, name);
      if (wrap.parentNode) wrap.parentNode.replaceChild(audioBox, wrap);
    }
  }, { once: true });

  wrap.appendChild(v);

  wrap.appendChild(_mediaBtn('🔍', 'media-zoom-btn', () => {
    openMediaViewer({ type: 'video', url: url, title: name });
  }));
  return wrap;
}

/** 文件/PDF 卡片 */
function _buildFileCard(url, icon, name, previewable) {
  const card = document.createElement('div');
  card.className = 'media-card';
  card.title = name;
  card.dataset.name = name;      // 名字后面可能被服务器补全，点击预览时以它为准
  card.dataset.url = url;        // 服务器推送文件名时靠它定位到这张卡片

  const iconEl = document.createElement('div');
  iconEl.className = 'media-card-icon';
  iconEl.textContent = icon;

  const info = document.createElement('div');
  info.className = 'media-card-info';
  const nameEl = document.createElement('div');
  nameEl.className = 'media-card-name';
  nameEl.textContent = name;
  info.appendChild(nameEl);
  const hint = document.createElement('div');
  hint.className = 'media-card-hint';
  hint.textContent = previewable ? '点击预览' : '点击查看';
  info.appendChild(hint);

  card.appendChild(iconEl);
  card.appendChild(info);

  card.addEventListener('click', () => {
    // 只有 PDF 用 iframe 预览；DWG/DXF/STEP 等一律走下载，不能塞进 PDF 阅读器。
    const isPdf = /\.pdf$/i.test(String(card.dataset.name || name || ''));
    openMediaViewer({
      type: (previewable && isPdf) ? 'pdf' : 'file',
      url: url,
      title: card.dataset.name || name
    });
  });
  return card;
}

/**
 * 从「数据库里的真实文件名」推断媒体类型。
 * UltraMsg 存的媒体 URL 常常没有扩展名（.../ultramsgmedia/2026/10/165793/d4aed65f...），
 * 只按 URL 判断会退化成「文件」卡片；如果库里有原始文件名，按它判断最准。
 */
function getMediaTypeFromName(name) {
  const n = String(name || '').toLowerCase();
  if (/\.pdf$/.test(n)) return 'pdf';
  if (/\.(xlsx?|docx?|pptx?|zip|rar|7z|txt|csv|json|dwg|dxf|step|stp|igs|iges|skp)$/.test(n)) return 'file';
  if (/\.(jpg|jpeg|png|gif|webp|bmp|heic)$/.test(n)) return 'image';
  if (/\.(mp4|mov|avi|mkv|webm|m4v|3gp)$/.test(n)) return 'video';
  if (/\.(ogg|opus|oga|mp3|m4a|wav|aac|amr)$/.test(n)) return 'audio';
  return '';
}

/**
 * 无扩展名媒体的真实类型：向 6003 媒体代理发一次 HEAD，读 X-Media-Type。
 *
 * 为什么需要：S3 对象名是哈希，前端只看 URL 判断不出类型；以前靠
 * 「6 秒内能不能拿到视频元数据」猜，慢速大文件永远猜不出来 → 渲染成「文件」。
 * 结果按 URL 缓存，一条消息只问一次。
 */
const MEDIA_META_CACHE = {};
const MEDIA_META_PENDING = {};

function probeMediaMeta(url) {
  if (!url) return Promise.resolve(null);
  if (MEDIA_META_CACHE[url]) return Promise.resolve(MEDIA_META_CACHE[url]);
  if (MEDIA_META_PENDING[url]) return MEDIA_META_PENDING[url];

  const req = fetch(url, { method: 'HEAD', cache: 'no-store' })
    .then(function (resp) {
      if (!resp || !resp.ok) return null;
      const type = String(resp.headers.get('x-media-type') || '').toLowerCase();
      if (!type) return null;
      let name = String(resp.headers.get('x-media-name') || '');
      try { name = decodeURIComponent(name); } catch (e) { /* 保持原样 */ }
      const meta = { type: type, name: name };
      MEDIA_META_CACHE[url] = meta;
      return meta;
    })
    .catch(function () { return null; })
    .then(function (meta) {
      delete MEDIA_META_PENDING[url];
      return meta;
    });

  MEDIA_META_PENDING[url] = req;
  return req;
}

/**
 * 生成聊天气泡里的媒体内容（返回 DOM 元素，避免 URL 拼进 HTML）
 */
function buildMediaBubble(url, realName, opts) {
  // URL 能判断出类型时以 URL 为准：数据库里的 filename 可能是上一条消息的，
  // 出现「文件名是 PDF、链接其实是视频」这种错配时，先信真实链接。
  const urlType = getMediaType(url);
  const nameType = getMediaTypeFromName(realName);
  // 无扩展名的 S3 / UltraMsg 链接，不能仅凭数据库里的文件名判断类型：
  // 同一个 S3 链接可能被错误挂上另一个 PDF 的文件名，结果把视频渲染成文件卡片。
  // 这类链接一律走 unknown 探测（图片 → 视频 → 文件），让真实内容决定类型。
  let type = urlType !== 'unknown' ? urlType : 'unknown';
  // 例外：名字来自「这条消息自己的说明文字」（opts.trustName）。它和链接是同一条
  // 消息一起入库的，不存在串号问题，可以直接采信。否则 PDF 会先当图片、再当视频
  // 各试 6 秒，最后才落到文件卡片——用户看到的就只有「文件」两个字。
  if (type === 'unknown' && opts && opts.trustName && nameType) {
    type = nameType;
  }

  // UltraMsg 会把图片/视频/文档都转存成「没有扩展名」的 S3 链接。
  // 不要因为认不出类型就直接当文件卡片 —— 下面的 unknown 分支会先试图片、
  // 失败再试视频，最后才退成可点击的文件卡片；6 秒超时也有兜底，不会留空气泡。
  // （之前这里直接 type='file'，导致本来能预览的图片/视频全变成了「文件」）

  // 文件名和链接类型冲突 → 说明 filename 存错了，不要拿它当标题
  let name = (realName && String(realName).trim()) || '';
  if (name && nameType && urlType !== 'unknown' && nameType !== urlType) {
    console.warn('[媒体] 文件名与链接类型不一致，忽略文件名:', realName, url);
    name = '';
  }
  if (!name) name = getFileNameFromUrl(url);
  const box = document.createElement('div');
  box.className = 'media-bubble media-type-' + type;

  if (type === 'video') {
    box.appendChild(_buildVideoBox(url, name));
    return box;
  }
  if (type === 'audio') {
    box.appendChild(_buildAudioBox(url, name));
    return box;
  }
  if (type === 'pdf') {
    box.appendChild(_buildFileCard(url, '📄', name, true));
    return box;
  }
  if (type === 'file') {
    box.appendChild(_buildFileCard(url, '📎', name, false));
    return box;
  }

  // image 或 unknown：先按图片渲染
  const img = document.createElement('img');
  img.className = 'media-image';
  img.alt = '图片';
  img.loading = 'lazy';
  img.src = url;
  img.addEventListener('click', () => {
    openMediaViewer({ type: 'image', url: url, title: name });
  });

  let _settled = false;
  let _metaApplied = false;
  const _fallbackTimer = setTimeout(() => {
    if (_settled || _metaApplied) return;
    if (img.naturalWidth > 0) { _settled = true; return; }
    box.innerHTML = '';
    box.appendChild(_buildFileCard(url, '🖼', name, true));
  }, 6000);
  img.addEventListener('load', () => { _settled = true; clearTimeout(_fallbackTimer); }, { once: true });
  img.addEventListener('error', () => { _settled = true; clearTimeout(_fallbackTimer); }, { once: true });

  if (type === 'unknown') {
    // 无扩展名（S3 哈希）：别再靠「6 秒内能不能拿到元数据」猜类型 ——
    // 5MB 的 mp4 在慢速链路上永远猜不出来，就会退化成「文件」卡片。
    // 直接问代理要真实类型（HEAD，一次并缓存），按服务端 Content-Type 渲染。
    probeMediaMeta(url).then(function (meta) {
      if (_metaApplied || !meta || !meta.type) return;
      if (meta.type === 'image') {
        // 服务端已经明确告诉我们是图片：停掉「6 秒加载不出来就降级成文件卡片」的兜底。
        // 大图第一次要现拉（S3 → 代理 → 浏览器），经常超过 6 秒，
        // 旧代码这时会把图片替换成「文件」卡片，之后再也回不来，
        // 用户只能刷新才看到图（刷新时代理已经缓存，秒开）。
        _metaApplied = true;
        clearTimeout(_fallbackTimer);
        return;
      }
      _metaApplied = true;
      clearTimeout(_fallbackTimer);
      // 我们自己算出来的名字没有扩展名（哈希/「文件」）时，用服务端给的带扩展名名字
      const label = (name && /\.[A-Za-z0-9]{1,5}$/.test(name)) ? name : (meta.name || name);
      box.innerHTML = '';
      box.className = 'media-bubble media-type-' + meta.type;
      if (meta.type === 'video') box.appendChild(_buildVideoBox(url, label));
      else if (meta.type === 'audio') box.appendChild(_buildAudioBox(url, label));
      else if (meta.type === 'pdf') box.appendChild(_buildFileCard(url, '📄', label, true));
      else box.appendChild(_buildFileCard(url, '📎', label, false));
    }).catch(function () { /* 探测失败就走下面的超时兜底 */ });

    // 探测失败时的兜底：图片失败 → 试视频 → 再失败退成文件卡片
    img.addEventListener('error', () => {
      if (_metaApplied) return;
      box.innerHTML = '';
      const videoBox = _buildVideoBox(url, name);
      const videoEl = videoBox.querySelector('video');
      if (videoEl) {
        // 视频也只有 6 秒机会：S3 连不上时 video 会一直转圈（既不 error 也不 loaded），
        // 超时就换成可点击的卡片，避免永远卡在加载中
        let _vDone = false;
        const _vTimer = setTimeout(() => {
          if (_vDone || _metaApplied) return;
          if (videoEl.readyState >= 1) { _vDone = true; return; }
          box.innerHTML = '';
          box.appendChild(_buildFileCard(url, '📎', name, true));
        }, 6000);
        videoEl.addEventListener('loadedmetadata', () => { _vDone = true; clearTimeout(_vTimer); }, { once: true });
        videoEl.addEventListener('error', () => {
          _vDone = true;
          clearTimeout(_vTimer);
          if (_metaApplied) return;
          box.innerHTML = '';
          // 无扩展名时无法提前知道类型，最终仍给出"可预览"的卡片：
          // 是 PDF 就能在弹窗里看，不是就显示兜底链接 + 下载
          box.appendChild(_buildFileCard(url, '📎', name, true));
        }, { once: true });
      }
      box.appendChild(videoBox);
    }, { once: true });
  }

  box.appendChild(img);
  return box;
}

/** 图片加载失败时在弹窗里自动降级为视频/文件 */
function _fallbackInViewer(body, url, name) {
  body.innerHTML = '';
  const videoEl = document.createElement('video');
  videoEl.src = url;
  videoEl.controls = true;
  videoEl.autoplay = true;
  videoEl.playsInline = true;
  videoEl.className = 'media-viewer-video';
  videoEl.addEventListener('error', () => {
    body.innerHTML = '';
    const tip = document.createElement('div');
    tip.className = 'media-viewer-fallback';
    tip.textContent = '该文件无法在页面内预览，请用下方按钮打开或下载';
    body.appendChild(tip);
  }, { once: true });
  body.appendChild(videoEl);
}

/**
 * 通用媒体弹窗
 * @param {{type:string, url:string, title:string}} opts
 */
function openMediaViewer(opts) {
  opts = opts || {};
  const url = opts.url;
  const name = opts.title || getFileNameFromUrl(url);
  const type = opts.type || getMediaType(url);

  document.querySelectorAll('.media-viewer-overlay').forEach(el => el.remove());

  const overlay = document.createElement('div');
  overlay.className = 'media-viewer-overlay';

  const shell = document.createElement('div');
  shell.className = 'media-viewer-box';

  // 头部
  const header = document.createElement('div');
  header.className = 'media-viewer-header';
  const titleEl = document.createElement('span');
  titleEl.className = 'media-viewer-title';
  titleEl.textContent = name;
  const closeBtn = _mediaBtn('✕', 'media-viewer-close', () => overlay.remove());
  header.appendChild(titleEl);
  header.appendChild(closeBtn);

  // 内容
  const body = document.createElement('div');
  body.className = 'media-viewer-body';

  if (type === 'pdf') {
    // PDF：用 iframe 内嵌预览（浏览器原生阅读器）
    const frame = document.createElement('iframe');
    frame.className = 'media-viewer-frame';
    frame.src = url + (url.indexOf('#') >= 0 ? '' : '#toolbar=1&view=FitH');
    body.appendChild(frame);
    const tip = document.createElement('div');
    tip.className = 'media-viewer-fallback';
    tip.appendChild(document.createTextNode('如果上方显示空白，说明该文件不允许内嵌预览，可'));
    const a = document.createElement('a');
    a.href = url;
    a.target = '_blank';
    a.rel = 'noopener';
    a.textContent = '在新标签页打开';
    tip.appendChild(a);
    body.appendChild(tip);
  } else if (type === 'file') {
    // 其它文件（xlsx/docx/zip 等）：不内嵌，直接给一个大下载按钮
    const wrap = document.createElement('div');
    wrap.className = 'media-viewer-download';

    const icon = document.createElement('div');
    icon.className = 'media-viewer-download-icon';
    icon.textContent = '📎';

    const nameEl = document.createElement('div');
    nameEl.className = 'media-viewer-download-name';
    nameEl.textContent = name;

    const btn = document.createElement('a');
    btn.href = url;
    // 下载时用真实文件名（否则浏览器会拿代理地址里的 S3 哈希当文件名）
    btn.download = _downloadName(name);
    btn.className = 'media-viewer-download-btn';
    btn.textContent = '⬇ 下载文件';

    wrap.appendChild(icon);
    wrap.appendChild(nameEl);
    wrap.appendChild(btn);
    body.appendChild(wrap);
  } else if (type === 'video') {
    const v = document.createElement('video');
    v.src = url;
    v.controls = true;
    v.autoplay = true;
    v.playsInline = true;
    v.className = 'media-viewer-video';
    // 没有视频轨（语音）→ 换成音频播放器，不要显示大黑框
    v.addEventListener('loadedmetadata', () => {
      if (!v.videoWidth && !v.videoHeight) {
        const audioBox = document.createElement('div');
        audioBox.className = 'media-viewer-audio';
        audioBox.appendChild(_buildAudioBox(url, name));
        body.replaceChild(audioBox, v);
      }
    }, { once: true });
    body.appendChild(v);
  } else if (type === 'audio') {
    const audioBox = document.createElement('div');
    audioBox.className = 'media-viewer-audio';
    audioBox.appendChild(_buildAudioBox(url, name));
    body.appendChild(audioBox);
  } else {
    const img = document.createElement('img');
    img.className = 'media-viewer-image';
    img.src = url;
    img.alt = name;
    img.addEventListener('error', () => _fallbackInViewer(body, url, name), { once: true });
    body.appendChild(img);
  }

  // 底部操作
  const footer = document.createElement('div');
  footer.className = 'media-viewer-footer';
  const dl = document.createElement('a');
  dl.href = url;
  dl.download = _downloadName(name);
  dl.className = 'media-viewer-link';
  dl.textContent = '⬇ 下载';
  const openA = document.createElement('a');
  openA.href = url;
  openA.target = '_blank';
  openA.rel = 'noopener';
  openA.className = 'media-viewer-link';
  openA.textContent = '↗ 新标签打开';
  footer.appendChild(dl);
  footer.appendChild(openA);

  shell.appendChild(header);
  shell.appendChild(body);
  shell.appendChild(footer);
  overlay.appendChild(shell);
  document.body.appendChild(overlay);

  // 关闭：点遮罩 / ESC
  overlay.addEventListener('click', (e) => {
    if (e.target === overlay) overlay.remove();
  });
  const onKey = (e) => {
    if (e.key === 'Escape') {
      overlay.remove();
      document.removeEventListener('keydown', onKey);
    }
  };
  document.addEventListener('keydown', onKey);

  // 弹窗被移除时清理键盘监听
  const observer = new MutationObserver(() => {
    if (!document.body.contains(overlay)) {
      document.removeEventListener('keydown', onKey);
      observer.disconnect();
    }
  });
  observer.observe(document.body, { childList: true });
}

/**
 * 把已渲染好的气泡（.chat-bubble）替换成媒体内容
 * 用法：先 innerHTML 生成气泡结构，再调用本函数填充
 */
function fillMediaBubble(bubbleEl, url, realName, opts) {
  if (!bubbleEl || !url) return;
  bubbleEl.innerHTML = '';
  bubbleEl.classList.add('chat-bubble-media');
  bubbleEl.appendChild(buildMediaBubble(url, realName, opts));
}

// ===== 文件名补全：缓存里没名字，就从数据库实时查回来 =====
// 为什么需要：UltraMsg 把文件转存成没有扩展名的 S3 链接、回调不带文件名，
//   前端通过 WebSocket 收到的消息往往先于「补文件名」写库，于是缓存里存成了空名字，
//   气泡就显示成「文件」。这里按 URL 向服务器要一次真实文件名并写回缓存。
const MEDIA_NAME_CACHE = {};    // url -> 文件名（只缓存查到的，空结果不缓存，方便稍后重试）
const MEDIA_NAME_PENDING = {};  // url -> Promise
const MEDIA_NAME_RETRY = {};    // url -> 已重试次数

/** 把查到的文件名写到已经渲染好的文件卡片上（必要时把「文件」重画回图片/视频） */
function _applyResolvedName(bubbleEl, name, url) {
  const t = getMediaTypeFromName(name);
  // 名字说明它是图片/视频/语音，而链接本身没有扩展名（S3 哈希链接）：
  // 说明之前的「图片 → 视频 → 文件卡片」试错已经退化成了一张文件卡片。
  // 这里要按真实文件名把气泡重画回媒体，否则会一直卡在「文件」，
  // 只有用户刷新页面（刷新走历史记录、直接按 filename 渲染）才恢复。
  if (url && (t === 'image' || t === 'video' || t === 'audio') && getMediaType(url) === 'unknown') {
    bubbleEl.innerHTML = '';
    bubbleEl.classList.add('chat-bubble-media');
    bubbleEl.appendChild(buildMediaBubble(url, name, { trustName: true }));
    return;
  }
  const card = bubbleEl.querySelector('.media-card');
  if (!card) return;
  card.dataset.name = name;
  card.title = name;
  const nameEl = card.querySelector('.media-card-name');
  if (nameEl) nameEl.textContent = name;
  // 顺带把图标换对（文件卡片默认是 📎）
  const iconEl = card.querySelector('.media-card-icon');
  if (iconEl) {
    const t = getMediaTypeFromName(name);
    if (t === 'pdf') iconEl.textContent = '📄';
    else if (t === 'file') iconEl.textContent = '📎';
  }
}

/**
 * 已知真实文件名时，直接把气泡重画成正确的卡片。
 *
 * 关键：无扩展名的链接会先当图片渲染、失败再当视频、再失败才退成文件卡片，
 * 这个过程是异步的，很可能比"查到名字"慢 —— 如果只等卡片出现再改文字，
 * 名字就会落空。所以文档类（pdf/office）直接重建卡片，不依赖那个试错过程。
 */
function _renderResolvedCard(bubbleEl, url, name) {
  const t = getMediaTypeFromName(name);
  // 链接本身没有扩展名时，文件名可能是从另一条消息错误串过来的；
  // 不要因为名字是 .pdf 就把视频强制画成文件卡片，让 unknown 探测决定。
  if (getMediaType(url) === 'unknown') return false;
  if (t !== 'pdf' && t !== 'file') return false;   // 图片/视频/语音交给原渲染
  bubbleEl.innerHTML = '';
  bubbleEl.classList.add('chat-bubble-media');
  bubbleEl.appendChild(_buildFileCard(url, t === 'pdf' ? '📄' : '📎', name, true));
  return true;
}

/**
 * 媒体气泡没有文件名时，按 URL 向服务器查一次并更新界面 + IndexedDB 缓存。
 * 发送后后端要等 UltraMsg 回调才补得上文件名，所以查不到会隔几秒重试几次。
 * @param {HTMLElement} row  - .chat-bubble-row
 * @param {Object} msg       - 消息对象（需要 chat / filename / id）
 */
function resolveMissingFilename(row, msg) {
  // chat 可能是「地址 + 换行 + 说明文字」，这里只取地址部分
  const url = msg ? splitMediaChat(msg.chat).url : '';
  if (!url || !isMediaUrl(url)) return;
  if ((msg.filename || '').trim()) return;
  const bubble = row.querySelector('.chat-bubble');
  if (!bubble) return;

  const apply = (name, tries) => {
    if (!name) return;
    // 文档类（pdf/office）直接重画成正确卡片：不等「图片→视频」试错过程，
    // 避免名字比卡片先到、结果什么都没改
    if (!_renderResolvedCard(bubble, url, name)) {
      // 图片/视频/语音：卡片可能还没生成，等一会儿再写名字
      if (!bubble.querySelector('.media-card')) {
        if ((tries || 0) < 10) {
          setTimeout(() => apply(name, (tries || 0) + 1), 200);
        }
        return;
      }
      _applyResolvedName(bubble, name, url);
    }
    // 写回 IndexedDB，下次打开这条就不再是「文件」
    try {
      if (typeof ChatDB !== 'undefined' && msg.id) {
        ChatDB.saveMessage(Object.assign({}, msg, { filename: name })).catch(() => {});
      }
    } catch (_) { /* 缓存写不进去不影响显示 */ }
  };

  if (MEDIA_NAME_CACHE[url]) {
    apply(MEDIA_NAME_CACHE[url]);
    return;
  }

  let pending = MEDIA_NAME_PENDING[url];
  if (!pending) {
    pending = apiFetch(`${BASE_URL}/follower/file_name?url=${encodeURIComponent(url)}`)
      .then(r => r.json())
      .then(d => ((d && d.filename) || '').trim())
      .catch(() => '')
      .then(name => {
        if (name) MEDIA_NAME_CACHE[url] = name;
        delete MEDIA_NAME_PENDING[url];
        return name;
      })
      .then(name => {
        if (name) return name;
        // 库里还没补上（发送后几秒才写），最多重试 3 次
        const tries = (MEDIA_NAME_RETRY[url] || 0) + 1;
        MEDIA_NAME_RETRY[url] = tries;
        if (tries <= 3 && document.body.contains(row)) {
          setTimeout(() => resolveMissingFilename(row, msg), 4000 * tries);
        }
        return '';
      });
    MEDIA_NAME_PENDING[url] = pending;
  }
  pending.then(apply);
}

/**
 * 长文本消息折叠：超过一定长度默认折叠，显示"展开全文 / 收起"
 * 只对纯文本气泡生效（媒体气泡不处理）
 */
function applyLongMessageCollapse(bubbleEl, maxChars) {
  if (!bubbleEl) return;
  if (bubbleEl.classList.contains('chat-bubble-media')) return;

  const limit = maxChars || 400;
  const text = bubbleEl.textContent || '';
  if (text.length <= limit) return;

  const wrapper = bubbleEl.parentElement;
  if (!wrapper) return;

  bubbleEl.classList.add('chat-bubble-collapsed');

  const btn = document.createElement('button');
  btn.type = 'button';
  btn.className = 'chat-expand-btn';
  btn.textContent = '展开全文';
  btn.addEventListener('click', () => {
    const collapsed = bubbleEl.classList.toggle('chat-bubble-collapsed');
    btn.textContent = collapsed ? '展开全文' : '收起';
  });

  // 按钮放在气泡后面（不要放里面，否则会被折叠区域盖住）
  wrapper.insertBefore(btn, bubbleEl.nextSibling);
}
