// ===== 三栏可拖拽布局（VS Code 风格） =====

(function () {
  const STORAGE_KEY_LEFT = 'layout_left_panel_width';
  const STORAGE_KEY_RIGHT = 'layout_right_panel_width';

  const mainLayout = document.getElementById('mainLayout');
  const leftPanel = document.getElementById('customerListContainer');
  const rightPanel = document.getElementById('detailPanel');
  const handleLeft = document.getElementById('resizeHandleLeft');
  const handleRight = document.getElementById('resizeHandleRight');

  if (!mainLayout || !leftPanel || !rightPanel || !handleLeft || !handleRight) return;

  // 默认宽度
  let leftWidth = parseInt(localStorage.getItem(STORAGE_KEY_LEFT)) || 280;
  let rightWidth = parseInt(localStorage.getItem(STORAGE_KEY_RIGHT)) || 380;

  // 最小 / 最大宽度
  const LEFT_MIN = 200, LEFT_MAX = 500;
  const RIGHT_MIN = 300, RIGHT_MAX = 550;

  function clamp(val, min, max) {
    return Math.max(min, Math.min(max, val));
  }

  function applyWidths() {
    leftWidth = clamp(leftWidth, LEFT_MIN, LEFT_MAX);
    rightWidth = clamp(rightWidth, RIGHT_MIN, RIGHT_MAX);
    leftPanel.style.width = leftWidth + 'px';
    rightPanel.style.width = rightWidth + 'px';
    mainLayout.style.setProperty('--left-panel-width', leftWidth + 'px');
    mainLayout.style.setProperty('--right-panel-width', rightWidth + 'px');
  }

  function persist() {
    localStorage.setItem(STORAGE_KEY_LEFT, leftWidth);
    localStorage.setItem(STORAGE_KEY_RIGHT, rightWidth);
  }

  // 初始化宽度
  applyWidths();

  /**
   * 绑定拖拽行为
   * @param {HTMLElement} handle  分隔条元素
   * @param {'left'|'right'} side  左侧 or 右侧
   */
  function bindResize(handle, side) {
    let dragging = false;
    let startX = 0;
    let startWidth = 0;

    handle.addEventListener('mousedown', function (e) {
      if (e.button !== 0) return; // 只响应左键
      e.preventDefault();
      dragging = true;
      startX = e.clientX;
      startWidth = side === 'left' ? leftWidth : rightWidth;
      handle.classList.add('active');
      document.body.classList.add('resizing');
    });

    document.addEventListener('mousemove', function (e) {
      if (!dragging) return;

      const delta = e.clientX - startX;
      let newWidth;

      if (side === 'left') {
        // 向左拖 = 缩小左侧面板，向右拖 = 放大
        newWidth = clamp(startWidth + delta, LEFT_MIN, LEFT_MAX);
        leftWidth = newWidth;
      } else {
        // 向右拖 = 缩小右侧面板（因为向右移动鼠标会让 rightWidth 变小），向左拖 = 放大
        newWidth = clamp(startWidth - delta, RIGHT_MIN, RIGHT_MAX);
        rightWidth = newWidth;
      }

      applyWidths();
    });

    document.addEventListener('mouseup', function () {
      if (!dragging) return;
      dragging = false;
      handle.classList.remove('active');
      document.body.classList.remove('resizing');
      persist();
    });

    // 双击分隔条恢复默认宽度
    handle.addEventListener('dblclick', function () {
      if (side === 'left') {
        leftWidth = 280;
      } else {
        rightWidth = 380;
      }
      applyWidths();
      persist();
    });
  }

  bindResize(handleLeft, 'left');
  bindResize(handleRight, 'right');
})();
