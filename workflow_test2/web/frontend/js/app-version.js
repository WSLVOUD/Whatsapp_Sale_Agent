/* AppVersion（Phase 35）：已经打开的页面自动跟上新部署的前端，不需要人工刷新。
 *
 * 问题：静态资源用 <script src="...?v=日期"> 做 cache busting，但那只在
 * 「重新加载 HTML」时生效。部署后，还开着的页面继续跑旧 JS，必须人工按 F5
 * 才会更新；业务员正在跟客户聊天，不可能为了更新去刷新。
 *
 * 做法：页面加载后记下 index.html 的 ETag（由 StaticFiles 按文件内容/时间生成），
 * 之后每 20 分钟用带 cache-buster 的 HEAD 请求比对一次。变了 → 说明部署了新前端
 * → 直接 reload，新 HTML 会带上新的 ?v= 资源。
 *
 * 间隔按业务要求定成 20 分钟（原来是 30 秒）：业务员整天开着页面，
 * 太频繁的检查+自动刷新会打断正在做的事。页面从后台切回前台时会立刻补查一次，
 * 所以实际「部署后多久能看到新版」≈ 下次切回标签页的那一刻，最长 20 分钟。
 *
 * 约束（宁可晚一点，也不打断正在进行的操作）：
 *  - 用户正在输入（input / textarea / 可编辑区域获得焦点）时不刷新，
 *    记成 pending，等失焦、切后台或下次检查时再刷；
 *  - 标签页在后台时直接刷新（后台没有输入，也不会丢失注意力）；
 *  - 请求失败 / 拿不到 ETag 时什么都不做——不能凭猜测刷新页面；
 *  - 只比对 index.html：它是唯一决定加载哪些 JS 的入口，JS 本身的版本由它的 ?v= 带出来。
 */
(function () {
  'use strict';

  var ENDPOINT = '/index.html';
  var POLL_MS = 20 * 60 * 1000;   // 20 分钟（业务要求，原为 30 秒）

  var baseline = null;     // 已加载版本（ETag）；null = 还没有可信基线
  var started = false;
  var checking = false;
  var pendingReload = false;

  /** 用户是否正在某个输入框里（此时刷新会丢失正在写的内容）。 */
  function isUserTyping() {
    var el = (typeof document !== 'undefined') ? document.activeElement : null;
    if (!el || el === document.body) return false;
    if (el.isContentEditable) return true;
    var tag = String(el.tagName || '').toLowerCase();
    return tag === 'input' || tag === 'textarea' || tag === 'select';
  }

  // 业务员可能已经打好一段回复、但还没点发送就切走了焦点；
  // 这时候刷新同样会丢内容。只认这两个「消息草稿」输入框，
  // 不把搜索框算进来（否则搜索词永远不为空时页面就永远不更新）。
  var DRAFT_INPUT_IDS = ['chatMessageInput', 'manualChatContent'];

  function hasUnsavedDraft() {
    if (typeof document === 'undefined' || typeof document.getElementById !== 'function') {
      return false;
    }
    for (var i = 0; i < DRAFT_INPUT_IDS.length; i++) {
      var el = document.getElementById(DRAFT_INPUT_IDS[i]);
      if (el && typeof el.value === 'string' && el.value.trim() !== '') return true;
    }
    return false;
  }

  function isBusy() {
    return isUserTyping() || hasUnsavedDraft();
  }

  function reloadNow() {
    pendingReload = false;
    try {
      window.location.reload();
    } catch (e) {
      // 刷新失败（极少数受限环境）→ 下次检查再试，不抛错打断页面
      pendingReload = true;
    }
  }

  /** 有新版本时决定「现在刷」还是「等安全时机」。 */
  function applyPending() {
    if (!pendingReload) return;
    if (isBusy() && !document.hidden) return;
    reloadNow();
  }

  function readVersion() {
    var url = ENDPOINT + '?_v=' + Date.now();
    return fetch(url, { method: 'HEAD', cache: 'no-store' })
      .then(function (resp) {
        if (!resp || !resp.ok) return null;
        var etag = resp.headers.get('etag');
        if (etag) return etag;
        var lastModified = resp.headers.get('last-modified');
        return lastModified || null;
      })
      .catch(function () { return null; });
  }

  /** 查一次；返回是否检测到新版本（供测试与手动调用）。 */
  function check() {
    if (checking) return Promise.resolve(false);
    checking = true;
    return readVersion().then(function (version) {
      checking = false;
      if (!version) return false;
      if (baseline === null) {
        baseline = version;      // 首次：只建基线，不刷新
        return false;
      }
      if (version === baseline) {
        applyPending();          // 已经是最新，之前挂起的刷新可以执行了
        return false;
      }
      // 版本变了：先更新基线，避免重复触发；再决定刷新时机
      baseline = version;
      pendingReload = true;
      applyPending();
      return true;
    }).catch(function () {
      checking = false;
      return false;
    });
  }

  function start() {
    if (started) return;
    started = true;

    check();  // 建立基线

    if (window.AppTasks && typeof window.AppTasks.register === 'function') {
      // 与其它后台任务一致：页面隐藏时暂停，回到前台立刻补查一次
      window.AppTasks.register('asset-version', {
        intervalMs: POLL_MS,
        pauseWhenHidden: true,
        catchUpOnVisible: true,
        run: check
      });
    } else {
      setInterval(check, POLL_MS);
    }

    // 挂起的刷新在这些时机重新判断：输入失焦、窗口失焦、切到后台
    if (typeof document !== 'undefined' && document.addEventListener) {
      document.addEventListener('focusout', applyPending);
      document.addEventListener('visibilitychange', applyPending);
    }
    if (typeof window !== 'undefined' && window.addEventListener) {
      window.addEventListener('blur', applyPending);
    }
  }

  window.AppVersion = {
    start: start,
    check: check,
    isUserTyping: isUserTyping,
    hasUnsavedDraft: hasUnsavedDraft,
    isBusy: isBusy,
    /** 测试/排障用：当前基线、是否有待执行的刷新 */
    get baseline() { return baseline; },
    get pendingReload() { return pendingReload; }
  };

  start();
})();
