import { useEffect, useRef } from 'react';

/**
 * 让 antd Table 支持「拖拽调整列宽」+「拖拽调整表格高度」
 *
 * 用法：
 *   const resizer = useResizableTable('customer-table');
 *   <div ref={resizer.ref}>
 *     <Table ... />
 *   </div>
 *
 * 宽度/高度存在 localStorage，刷新后保持。
 * 不依赖 react-resizable，直接操作 DOM（antd 内部结构稳定）。
 */

const MIN_COL_WIDTH = 56;   // 列最小宽度
const MIN_HEIGHT = 200;     // 表格最小高度

export interface ResizableTable {
  ref: React.RefObject<HTMLDivElement>;
}

export function useResizableTable(storageKey: string): ResizableTable {
  const ref = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const root = ref.current;
    if (!root) return;

    let widths: Record<number, number> = {};
    let savedHeight = 0;
    try {
      const saved = JSON.parse(localStorage.getItem(storageKey) || '{}');
      widths = saved.widths || {};
      savedHeight = Number(saved.height) || 0;
    } catch {
      /* ignore */
    }

    const save = () => {
      try {
        localStorage.setItem(storageKey, JSON.stringify({ widths, height: savedHeight }));
      } catch {
        /* ignore */
      }
    };

    /** 给每个表头加拖拽手柄 + 应用已保存的宽度 */
    const applyWidths = () => {
      const table = root.querySelector('.ant-table table') as HTMLTableElement | null;
      if (!table) return;

      // 固定布局，列宽才会严格按我们设的值
      if (table.style.tableLayout !== 'fixed') {
        table.style.tableLayout = 'fixed';
      }

      const ths = Array.from(table.querySelectorAll('.ant-table-thead > tr > th')) as HTMLElement[];
      if (!ths.length) return;

      ths.forEach((th, i) => {
        // 表头可能被重建（翻页/换数据），每次补一次手柄
        if (!th.querySelector(':scope > .col-resizer')) {
          th.style.position = th.style.position || 'relative';
          const handle = document.createElement('div');
          handle.className = 'col-resizer';
          handle.title = '拖动调整列宽（双击恢复）';

          handle.addEventListener('mousedown', (e) => {
            e.preventDefault();
            e.stopPropagation();
            const startX = e.clientX;
            const startW = th.offsetWidth;

            const onMove = (ev: MouseEvent) => {
              const w = Math.max(MIN_COL_WIDTH, Math.round(startW + (ev.clientX - startX)));
              widths[i] = w;
              th.style.width = `${w}px`;
              th.style.minWidth = `${w}px`;
              th.style.maxWidth = `${w}px`;
            };
            const onUp = () => {
              document.removeEventListener('mousemove', onMove);
              document.removeEventListener('mouseup', onUp);
              document.body.style.cursor = '';
              save();
            };
            document.body.style.cursor = 'col-resize';
            document.addEventListener('mousemove', onMove);
            document.addEventListener('mouseup', onUp);
          });

          // 双击该列手柄 → 恢复这一列的默认宽度
          handle.addEventListener('dblclick', (e) => {
            e.preventDefault();
            e.stopPropagation();
            delete widths[i];
            th.style.width = '';
            th.style.minWidth = '';
            th.style.maxWidth = '';
            save();
          });

          th.appendChild(handle);
        }

        // 应用保存的宽度
        const w = widths[i];
        if (w) {
          th.style.width = `${w}px`;
          th.style.minWidth = `${w}px`;
          th.style.maxWidth = `${w}px`;
        }
      });
    };

    /** 底部拖拽条 → 调整表格可视高度 */
    const applyHeight = () => {
      const body = root.querySelector('.ant-table-body') as HTMLElement | null
        || root.querySelector('.ant-table-content') as HTMLElement | null;
      if (!body) return;

      if (savedHeight) {
        body.style.maxHeight = `${savedHeight}px`;
        body.style.overflowY = 'auto';
      }

      if (!root.querySelector(':scope > .table-v-resizer')) {
        const bar = document.createElement('div');
        bar.className = 'table-v-resizer';
        bar.title = '拖动调整表格高度（双击恢复）';

        bar.addEventListener('mousedown', (e) => {
          e.preventDefault();
          const startY = e.clientY;
          const startH = body.getBoundingClientRect().height;

          const onMove = (ev: MouseEvent) => {
            const h = Math.max(MIN_HEIGHT, Math.round(startH + (ev.clientY - startY)));
            savedHeight = h;
            body.style.maxHeight = `${h}px`;
            body.style.overflowY = 'auto';
          };
          const onUp = () => {
            document.removeEventListener('mousemove', onMove);
            document.removeEventListener('mouseup', onUp);
            document.body.style.cursor = '';
            save();
          };
          document.body.style.cursor = 'row-resize';
          document.addEventListener('mousemove', onMove);
          document.addEventListener('mouseup', onUp);
        });

        bar.addEventListener('dblclick', () => {
          savedHeight = 0;
          body.style.maxHeight = '';
          body.style.overflowY = '';
          save();
        });

        root.appendChild(bar);
      }
    };

    const applyAll = () => {
      applyWidths();
      applyHeight();
    };

    applyAll();

    // 表格会因翻页/筛选重绘，监听一下重新补手柄
    const observer = new MutationObserver(() => applyAll());
    observer.observe(root, { childList: true, subtree: true });

    return () => observer.disconnect();
  }, [storageKey]);

  return { ref: ref as React.RefObject<HTMLDivElement> };
}

export default useResizableTable;
