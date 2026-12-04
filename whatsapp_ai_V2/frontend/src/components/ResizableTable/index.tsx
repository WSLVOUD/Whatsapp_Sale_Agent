import type { ReactNode } from 'react';
import { useResizableTable } from './useResizableTable';

/**
 * 通用可拖拽表格容器
 *
 *   <ResizableTable storageKey="customer-table">
 *     <Table ... />
 *   </ResizableTable>
 *
 * · 拖动表头接缝 → 改列宽（双击恢复该列默认宽度）
 * · 拖动底部横条 → 改表格高度（双击恢复）
 * · 每个 storageKey 各自记一套尺寸，存在 localStorage
 */
export interface ResizableTableProps {
  /** localStorage 里的键名，每个页面用不同值，互不影响 */
  storageKey: string;
  children: ReactNode;
  className?: string;
  style?: React.CSSProperties;
}

const ResizableTable: React.FC<ResizableTableProps> = ({
  storageKey,
  children,
  className,
  style,
}) => {
  const { ref } = useResizableTable(storageKey);
  return (
    <div ref={ref} className={className} style={style}>
      {children}
    </div>
  );
};

export default ResizableTable;
