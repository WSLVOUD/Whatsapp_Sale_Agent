import { useState } from 'react';
import { Input, Button, Space } from 'antd';
import { SearchOutlined, ReloadOutlined } from '@ant-design/icons';
import styles from './styles.module.css';

interface FilterBarProps {
  value: string;
  onQuery: (owner: string) => void;
  onReset: () => void;
}

/**
 * 负责人筛选栏
 * 支持输入姓名 → 查询 / 重置，回车触发查询
 */
const FilterBar: React.FC<FilterBarProps> = ({ value, onQuery, onReset }) => {
  const [input, setInput] = useState(value);

  const handleQuery = () => {
    onQuery(input.trim());
  };

  const handleReset = () => {
    setInput('');
    onReset();
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter') handleQuery();
  };

  return (
    <Space className={styles.filterBar}>
      <label className={styles.label}>负责人筛选：</label>
      <Input
        value={input}
        onChange={(e) => setInput(e.target.value)}
        onKeyDown={handleKeyDown}
        placeholder="输入负责人姓名"
        className={styles.input}
        allowClear
      />
      <Button type="default" size="small" icon={<SearchOutlined />} onClick={handleQuery}>
        查询
      </Button>
      <Button size="small" icon={<ReloadOutlined />} onClick={handleReset}>
        重置
      </Button>
    </Space>
  );
};

export default FilterBar;
