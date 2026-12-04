// ===== 全局悬浮提示（鼠标停在按钮上显示功能说明）=====
// 原理：接管所有带 title 的元素，用统一风格的浮层显示；同时抑制浏览器自带的慢速原生提示
(function () {
  if (window.__dshTooltipReady) return;
  window.__dshTooltipReady = true;

  var tip = null, showTimer = null, curEl = null;

  function ensureTip() {
    if (tip) return tip;
    tip = document.createElement('div');
    tip.className = 'dsh-tooltip';
    document.body.appendChild(tip);
    return tip;
  }

  function show(el, text) {
    var t = ensureTip();
    t.textContent = text;
    t.style.opacity = '0';
    t.style.left = '-9999px';
    t.style.top = '-9999px';
    // 先渲染再定位，才能拿到宽度
    requestAnimationFrame(function () {
      var rect = el.getBoundingClientRect();
      var tw = t.offsetWidth, th = t.offsetHeight;
      var left = rect.left + rect.width / 2 - tw / 2;
      var top = rect.bottom + 8;
      if (left < 8) left = 8;
      if (left + tw > window.innerWidth - 8) left = window.innerWidth - tw - 8;
      if (top + th > window.innerHeight - 8) top = rect.top - th - 8;   // 下方放不下就放上方
      if (top < 8) top = 8;
      t.style.left = left + 'px';
      t.style.top = top + 'px';
      t.style.opacity = '1';
    });
  }

  function hide() {
    if (showTimer) { clearTimeout(showTimer); showTimer = null; }
    if (curEl && curEl.__dshTip) {
      curEl.setAttribute('title', curEl.__dshTip);   // 还原 title
      curEl.__dshTip = '';
    }
    curEl = null;
    if (tip) tip.style.opacity = '0';
  }

  document.addEventListener('mouseover', function (e) {
    var el = e.target && e.target.closest ? e.target.closest('[title], [data-tip]') : null;
    if (!el || el === curEl) return;
    var text = el.getAttribute('data-tip') || el.getAttribute('title') || '';
    if (!text.trim()) return;

    if (el.hasAttribute('title')) {
      el.__dshTip = text;
      el.removeAttribute('title');                   // 交给自定义浮层
    }
    if (curEl) hide();
    curEl = el;
    if (showTimer) clearTimeout(showTimer);
    showTimer = setTimeout(function () { show(el, text); }, 120);
  }, true);

  document.addEventListener('mouseout', function (e) {
    if (!curEl) return;
    if (e.target === curEl || (curEl.contains && curEl.contains(e.target))) hide();
  }, true);

  document.addEventListener('mousedown', hide, true);
  window.addEventListener('scroll', hide, true);
  window.addEventListener('blur', hide);
})();
