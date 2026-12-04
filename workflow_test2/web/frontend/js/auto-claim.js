/* 自动捞起公海（Phase 36 v2：开关 + 每 24 小时定时）。
 *
 * 顶部按钮显示当前开关与下次执行时间；点击弹窗设置「开关 + 每次数量」。
 * 打开开关时服务端会立即先捞一次，之后由后台调度器每 24h 自动执行；
 * 关闭开关即停止。数量上限由服务端返回（当前 20）。
 */
(function () {
  'use strict';

  var BTN_ID = 'autoClaimBtn';
  var current = { enabled: false, count: 5, auto_activation: false,
                  max_count: 20, next_at: '', remaining_public: 0 };

  /** 校验数量输入：必须是 1..max 的整数。 */
  function parseCount(raw, max) {
    var text = String(raw === undefined || raw === null ? '' : raw).trim();
    if (!text) return { ok: false, error: '请输入数量' };
    if (!/^\d+$/.test(text)) return { ok: false, error: '数量必须是正整数' };
    var n = parseInt(text, 10);
    if (!(n >= 1)) return { ok: false, error: '数量至少 1 个' };
    if (max && n > max) return { ok: false, error: '最多 ' + max + ' 个' };
    return { ok: true, value: n };
  }

  /** "2026-12-01 16:25" → "12-01 16:25"（按钮上省掉年份）。 */
  function formatNext(nextAt) {
    var text = String(nextAt || '').trim();
    if (!text) return '';
    var m = text.match(/^\d{4}-(\d{2}-\d{2} \d{2}:\d{2})/);
    return m ? m[1] : text;
  }

  function buttonLabel(settings) {
    if (!settings || !settings.enabled) return '🎣 自动捞起：关';
    var next = formatNext(settings.next_at);
    return '⏳ 自动捞起：开' + (next ? '（下次 ' + next + '）' : '');
  }

  window.AutoClaimHelpers = { parseCount: parseCount, formatNext: formatNext, buttonLabel: buttonLabel };

  function el(id) { return document.getElementById(id); }

  function applySettings(settings) {
    if (!settings) return;
    current = settings;
    var btn = el(BTN_ID);
    if (!btn) return;
    // 服务端返回 allowed=false（例如 sam）：直接隐藏，不留可点入口。
    if (settings.allowed === false) {
      btn.style.display = 'none';
      return;
    }
    btn.style.display = '';
    btn.textContent = buttonLabel(settings);
    btn.title = settings.enabled
      ? '自动捞起已开启：每 24 小时自动执行' + (settings.next_at ? '，下次 ' + settings.next_at : '')
      : '自动捞起已关闭（点此设置）';
    btn.style.background = settings.enabled ? '#dcfce7' : '#f1f5f9';
    btn.style.color = settings.enabled ? '#166534' : '#334155';
  }

  async function fetchSettings() {
    var res = await apiFetch('/follower/public_sea/auto_claim/settings?recipient='
      + encodeURIComponent(RECIPIENT));
    if (!res.ok) throw new Error('HTTP ' + res.status);
    return await res.json();
  }

  async function refresh() {
    try {
      applySettings(await fetchSettings());
    } catch (e) {
      // 状态拿不到不阻塞工作台；受限账号（sam）保持隐藏，其它人显示按钮，
      // 真正保存时服务端仍会拒绝。
      var btn = el(BTN_ID);
      if (btn && String(RECIPIENT || '').toLowerCase() !== 'sam') {
        btn.style.display = '';
      }
      console.warn('自动捞起设置读取失败:', e && e.message ? e.message : e);
    }
  }

  function closeModal(overlay) {
    if (overlay && overlay.parentNode) overlay.parentNode.removeChild(overlay);
  }

  function openModal(settings) {
    var maxCount = settings.max_count || 20;
    var count = settings.count || 5;
    var autoActivation = !!settings.auto_activation;
    var overlay = document.createElement('div');
    overlay.className = 'date-modal-overlay';
    overlay.innerHTML =
      '<div class="date-modal ac-modal">' +
        '<h3>🎣 自动捞起公海</h3>' +
        '<div class="modal-label">开启后每 24 小时自动捞一次。距上次执行不足 24 小时时，关掉再打开不会重复捞取。</div>' +
        '<label class="ac-toggle' + (settings.enabled ? ' is-on' : '') + '" id="autoClaimToggle">' +
          '<span class="ac-toggle-text">' +
            '<span class="ac-toggle-title">开启自动捞起</span>' +
            '<span class="ac-toggle-desc">每 24 小时自动捞一次，关闭即停止</span>' +
          '</span>' +
          '<input type="checkbox" id="autoClaimEnabled" class="ac-toggle-input" ' +
            (settings.enabled ? 'checked' : '') + '>' +
          '<span class="ac-toggle-track" aria-hidden="true"><span class="ac-toggle-knob"></span></span>' +
        '</label>' +
        '<div class="modal-label">每次捞起数量（1–' + maxCount + '）</div>' +
        '<input class="modal-input" id="autoClaimCount" type="number" min="1" max="' + maxCount + '" ' +
          'step="1" inputmode="numeric" value="' + count + '">' +
        '<div id="autoClaimTip" style="font-size:12px;color:#64748b;line-height:1.7;margin:6px 0 10px;">' +
          '公海剩余：' + (settings.remaining_public || 0) + ' 个　|　' +
          (settings.enabled && settings.next_at ? '下次执行：' + settings.next_at : '按公海顺序取，最近退回的优先') +
        '</div>' +
        '<label class="ac-toggle' + (autoActivation ? ' is-on' : '') + '" id="autoActivationToggle">' +
          '<span class="ac-toggle-text">' +
            '<span class="ac-toggle-title">自动开启激活客户AI</span>' +
            '<span class="ac-toggle-desc">捞起后直接接入激活客户AI，发首条介绍并跟进</span>' +
          '</span>' +
          '<input type="checkbox" id="autoActivationEnabled" class="ac-toggle-input" ' +
            (autoActivation ? 'checked' : '') + '>' +
          '<span class="ac-toggle-track" aria-hidden="true"><span class="ac-toggle-knob"></span></span>' +
        '</label>' +
        '<div class="date-modal-actions">' +
          '<button class="btn-cancel" id="autoClaimCancel">取消</button>' +
          '<button class="btn-save" id="autoClaimSave">保存</button>' +
        '</div>' +
      '</div>';
    document.body.appendChild(overlay);

    var enabledBox = overlay.querySelector('#autoClaimEnabled');
    var toggleRow = overlay.querySelector('#autoClaimToggle');
    var activationBox = overlay.querySelector('#autoActivationEnabled');
    var activationRow = overlay.querySelector('#autoActivationToggle');
    var input = overlay.querySelector('#autoClaimCount');
    var tip = overlay.querySelector('#autoClaimTip');
    var saveBtn = overlay.querySelector('#autoClaimSave');

    if (enabledBox) {
      enabledBox.addEventListener('change', function () {
        if (toggleRow) toggleRow.classList.toggle('is-on', enabledBox.checked);
      });
    }
    if (activationBox) {
      activationBox.addEventListener('change', function () {
        if (activationRow) activationRow.classList.toggle('is-on', activationBox.checked);
      });
    }

    overlay.querySelector('#autoClaimCancel').addEventListener('click', function () {
      closeModal(overlay);
    });
    overlay.addEventListener('click', function (e) {
      if (e.target === overlay) closeModal(overlay);
    });

    function showTip(text, isError) {
      tip.textContent = text;
      tip.style.color = isError ? '#dc2626' : '#64748b';
    }

    async function save() {
      var parsed = parseCount(input.value, maxCount);
      if (!parsed.ok) {
        showTip(parsed.error, true);
        return;
      }
      saveBtn.disabled = true;
      saveBtn.textContent = '⏳ 保存中...';
      try {
        var res = await apiFetch('/follower/public_sea/auto_claim/settings', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            recipient: RECIPIENT,
            enabled: !!(enabledBox && enabledBox.checked),
            count: parsed.value,
            auto_activation: !!(activationBox && activationBox.checked)
          })
        });
        var result = await res.json();
        if (!res.ok || !result || result.state !== 'success') {
          showTip((result && result.response) || ('保存失败：HTTP ' + res.status), true);
          saveBtn.disabled = false;
          saveBtn.textContent = '保存';
          return;
        }
        closeModal(overlay);
        applySettings(result.settings);
        var claimed = (result.claimed || []).length;
        if (claimed) {
          try {
            if (typeof globalCustomersCache === 'object' && globalCustomersCache) {
              delete globalCustomersCache[1];
            }
          } catch (_) {}
          if (typeof switchTab === 'function') switchTab('activate');
        }
        if (typeof showAiSwitchToast === 'function') {
          showAiSwitchToast('✅ ' + (result.response || '已保存'));
        } else {
          alert(result.response || '已保存');
        }
        refresh();
      } catch (err) {
        showTip('请求失败：' + (err && err.message ? err.message : err), true);
        saveBtn.disabled = false;
        saveBtn.textContent = '保存';
      }
    }

    saveBtn.addEventListener('click', save);
    if (input) {
      input.addEventListener('keydown', function (e) {
        if (e.key === 'Enter') { e.preventDefault(); save(); }
      });
    }
  }

  async function onButtonClick() {
    try {
      openModal(await fetchSettings());
    } catch (e) {
      alert('读取自动捞起设置失败：' + (e && e.message ? e.message : e));
    }
  }

  function init() {
    var btn = el(BTN_ID);
    if (!btn) return;
    btn.addEventListener('click', onButtonClick);
    refresh();
  }

  window.AutoClaim = { refresh: refresh, applySettings: applySettings };

  if (typeof document !== 'undefined' && document.addEventListener) {
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', init);
    } else {
      init();
    }
  }
})();
