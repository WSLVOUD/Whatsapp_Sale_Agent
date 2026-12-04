import { useState, useMemo } from 'react';
import {
  Modal, Spin, Empty, Typography, InputNumber, Button, Divider,
  Radio, Space, message, Tag, Descriptions,
} from 'antd';
import { ShoppingCartOutlined } from '@ant-design/icons';
import { useLPStore } from '../../stores/lpStore';
import { useCartStore } from '../../stores/cartStore';

const { Title, Text } = Typography;

const LPDetailModal: React.FC = () => {
  const { detailProduct, detailLoading, detailOpen, closeDetail } = useLPStore();
  const addLPItem = useCartStore((s) => s.addLPItem);

  const [selectedSpec, setSelectedSpec] = useState<string>('');
  const [qty, setQty] = useState(1);
  const [added, setAdded] = useState(false);

  const specKeys = useMemo(() => detailProduct ? Object.keys(detailProduct.Specs) : [], [detailProduct]);
  const currentSpec = detailProduct && selectedSpec ? detailProduct.Specs[selectedSpec] : null;

  if (!detailOpen) return null;

  const handleAddToCart = () => {
    if (!detailProduct || !currentSpec || qty <= 0) return;

    addLPItem({
      key: '',
      item: detailProduct.Item,
      productType: detailProduct.Type,
      specKey: selectedSpec,
      model: currentSpec.Model,
      unitPrice: currentSpec.Price_FOB,
      qty,
      description: currentSpec.Description,
    });
    setAdded(true);
    message.success('已加入购物车');
  };

  return (
    <Modal
      title={<span>LED 处理器详情<Text type="secondary" style={{ marginLeft: 12, fontSize: 14 }}>{detailProduct?.Item}</Text></span>}
      open={detailOpen}
      onCancel={() => { setAdded(false); setSelectedSpec(''); closeDetail(); }}
      footer={null} width={720} destroyOnClose
    >
      {detailLoading ? (
        <div style={{ textAlign: 'center', padding: '40px 0' }}><Spin /></div>
      ) : detailProduct ? (
        <div>
          <Title level={5}>选择规格</Title>
          <Radio.Group value={selectedSpec} onChange={(e) => { setSelectedSpec(e.target.value); setAdded(false); }}
            style={{ width: '100%', marginBottom: 12 }}>
            <Space direction="vertical" style={{ width: '100%' }}>
              {specKeys.map((key) => {
                const spec = detailProduct.Specs[key];
                return (
                  <Radio key={key} value={key} style={{
                    padding: '8px 12px', border: '1px solid #e2e8f0', borderRadius: 6,
                    width: '100%', background: selectedSpec === key ? '#f0f4ff' : '#fff',
                  }}>
                    <span style={{ fontWeight: 600 }}>{key}</span>
                    <span style={{ marginLeft: 12, color: '#64748b', fontSize: 12 }}>
                      Model: {spec.Model} | Max: {spec.Max_pixel}
                      <Text strong style={{ marginLeft: 8, color: '#f5222d' }}>${spec.Price_FOB.toLocaleString()}</Text>
                    </span>
                  </Radio>
                );
              })}
            </Space>
          </Radio.Group>

          {currentSpec && (
            <>
              <Divider style={{ margin: '12px 0' }} />
              <Descriptions bordered column={2} size="small" items={[
                { key: 'model', label: '型号', children: currentSpec.Model },
                { key: 'price', label: '单价 (FOB)', children: <Text strong style={{ color: '#f5222d' }}>${currentSpec.Price_FOB.toLocaleString()}</Text> },
                { key: 'pixel', label: '最大像素', children: currentSpec.Max_pixel },
              ]} style={{ marginBottom: 12 }} />

              {currentSpec.Description && (
                <>
                  <Title level={5}>描述</Title>
                  <div style={{
                    background: '#f8fafc', borderRadius: 6, padding: '12px 16px',
                    border: '1px solid #e2e8f0', maxHeight: 200, overflow: 'auto',
                    whiteSpace: 'pre-wrap', fontSize: 13, lineHeight: 1.8, color: '#334155',
                    marginBottom: 12,
                  }}>{currentSpec.Description}</div>
                </>
              )}

              <Divider style={{ margin: '12px 0' }} />
              <div style={{
                display: 'flex', alignItems: 'center', justifyContent: 'space-between',
                background: '#f6f8ff', borderRadius: 8, padding: '12px 20px',
                border: '1px solid #e8ecf8',
              }}>
                <Space size="middle">
                  <Tag color="blue">{selectedSpec}</Tag>
                  <Text type="secondary">数量：</Text>
                  <InputNumber min={1} max={9999} value={qty}
                    onChange={(v) => { setQty(v ?? 1); setAdded(false); }} style={{ width: 70 }} />
                  <Text type="secondary">小计：</Text>
                  <Text strong style={{ fontSize: 18, color: '#f5222d' }}>
                    ${(currentSpec.Price_FOB * qty).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                  </Text>
                </Space>
                <Button type="primary" size="large" icon={<ShoppingCartOutlined />}
                  onClick={handleAddToCart} disabled={added || !selectedSpec}>
                  {added ? '已加入购物车' : '加入购物车'}
                </Button>
              </div>
            </>
          )}
        </div>
      ) : (<Empty description="无法加载产品详情" />)}
    </Modal>
  );
};

export default LPDetailModal;
