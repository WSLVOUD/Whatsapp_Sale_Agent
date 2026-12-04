/* DomSafe：统一的 HTML 转义与 URL 安全策略（Phase 33 · Phase 7）。
 *
 * 为什么需要：
 *  - 原 utils.escapeHtml 只转义 < >，在属性上下文会被双引号逃逸；
 *  - 客户昵称、文件名、AI 生成内容、搜索 URL 都可能被拼进 innerHTML；
 *  - 只转义不校验 URL 协议，仍可能得到 javascript: 链接。
 *
 * 约定：拼 HTML 时对"所有"插值使用 escapeHtml/escapeAttr；
 *      把 URL 放进 src/href 前必须先过 safeUrl/isHttpUrl。
 */
(function () {
  function escapeHtml(value) {
    if (value === null || value === undefined) return '';
    return String(value)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  // 属性上下文与文本上下文使用同一套字符集（引号必须转义）。
  function escapeAttr(value) {
    return escapeHtml(value);
  }

  /**
   * 允许的 URL：
   *  - http(s):// 绝对地址
   *  - 协议相对 //host
   *  - 站内相对路径 /x、./x、../x
   *  - mailto: / tel:
   * 其它（javascript:、data:、vbscript:、file: 等）一律返回 ''。
   */
  function safeUrl(value) {
    var s = String(value === null || value === undefined ? '' : value).trim();
    if (!s) return '';
    if (/^https?:\/\//i.test(s)) return s;
    if (/^\/\//.test(s)) return s;
    if (/^(\/|\.\/|\.\.\/)/.test(s)) return s;
    if (/^(mailto|tel):/i.test(s)) return s;
    return '';
  }

  function isHttpUrl(value) {
    return /^https?:\/\//i.test(String(value === null || value === undefined ? '' : value).trim());
  }

  /** 安全写文本（优先 textContent，永不解析 HTML）。 */
  function text(el, value) {
    if (!el) return el;
    el.textContent = value === null || value === undefined ? '' : String(value);
    return el;
  }

  window.DomSafe = {
    escapeHtml: escapeHtml,
    escapeAttr: escapeAttr,
    safeUrl: safeUrl,
    isHttpUrl: isHttpUrl,
    text: text
  };
})();
