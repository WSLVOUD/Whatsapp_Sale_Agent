import { useState, useMemo } from 'react';
import {
  Modal, Spin, Empty, Typography, InputNumber, Button, Divider,
  Radio, Space, message, Tag,
} from 'antd';
import { ShoppingCartOutlined } from '@ant-design/icons';
import { useDSStore } from '../../stores/dsStore';
import { useCartStore } from '../../stores/cartStore';
import AuthImage from '../../components/AuthImage';

const { Title, Text } = Typography;

/** 价格选项定义 */
const PRICE_OPTIONS = [
  { key: 'Unit_Price', label: '标准版' },
  { key: 'Unit_Price+Infrared__Touch', label: '红外触摸' },
  { key: 'Unit_Price+Capacitive__Touch', label: '电容触摸' },
] as const;

const DSDetailModal: React.FC = () => {
  const { detailProduct, detailLoading, detailOpen, closeDetail } = useDSStore();
  const addDSItem = useCartStore((s) => s.addDSItem);

  const [selectedSpec, setSelectedSpec] = useState<string>('');
  const [selectedPriceKey, setSelectedPriceKey] = useState<string>('Unit_Price');
  const [qty, setQty] = useState(1);
  const [added, setAdded] = useState(false);

  // 规格选项列表
  const specKeys = useMemo(() => detailProduct ? Object.keys(detailProduct.Specs) : [], [detailProduct]);

  // 当前选中规格的数据
  const currentSpec = detailProduct && selectedSpec ? detailProduct.Specs[selectedSpec] : null;

  // 获取价格
  const getPrice = (): number => {
    if (!currentSpec) return 0;
    const val = currentSpec[selectedPriceKey as keyof typeof currentSpec];
    return typeof val === 'number' ? val : 0;
  };

  // 价格选项是否可用
  const isPriceAvailable = (key: string): boolean => {
    if (!currentSpec) return false;
    const val = currentSpec[key as keyof typeof currentSpec];
    return typeof val === 'number' && val > 0;
  };

  if (!detailOpen) return null;

  const unitPrice = getPrice();

  const handleAddToCart = () => {
    if (!detailProduct || !currentSpec || qty <= 0) return;

    addDSItem({
      key: '',
      productType: detailProduct.Type,
      specKey: selectedSpec,
      model: currentSpec.Model,
      selectedPriceKey,
      unitPrice,
      qty,
      remark: currentSpec.Remark,
      priceLabel: PRICE_OPTIONS.find((p) => p.key === selectedPriceKey)?.label || selectedPriceKey,
    });
    setAdded(true);
    message.success('已加入购物车');
  };

  // 规格切换时重置
  const handleSpecChange = (key: string) => {
    setSelectedSpec(key);
    setSelectedPriceKey('Unit_Price');
    setAdded(false);
  };

  return (
    <Modal
      title={<span>数字标牌详情<Text type="secondary" style={{ marginLeft: 12, fontSize: 14 }}>{detailProduct?.Type}</Text></span>}
      open={detailOpen}
      onCancel={() => { setAdded(false); setSelectedSpec(''); closeDetail(); }}
      footer={null}
      width={720}
      destroyOnClose
    >
      {detailLoading ? (
        <div style={{ textAlign: 'center', padding: '40px 0' }}><Spin tip="加载中…" /></div>
      ) : detailProduct ? (
        <div>
          {/* 图片 */}
          {detailProduct.Picture && (
            <div style={{ textAlign: 'center', marginBottom: 16, minHeight: 120 }}>
              <AuthImage picturePath={detailProduct.Picture} alt={detailProduct.Type} style={{ maxHeight: 240 }} />
            </div>
          )}

          <Title level={5}>选择规格</Title>
          <Radio.Group
            value={selectedSpec}
            onChange={(e) => handleSpecChange(e.target.value)}
            style={{ width: '100%', marginBottom: 12 }}
          >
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
                      Model: {spec.Model}{spec.Remark ? ` | ${spec.Remark}` : ''}
                    </span>
                  </Radio>
                );
              })}
            </Space>
          </Radio.Group>

          {currentSpec && (
            <>
              <Divider style={{ margin: '12px 0' }} />
              <Title level={5}>选择价格版本</Title>
              <Radio.Group
                value={selectedPriceKey}
                onChange={(e) => { setSelectedPriceKey(e.target.value); setAdded(false); }}
                style={{ width: '100%', marginBottom: 12 }}
              >
                <Space direction="vertical" style={{ width: '100%' }}>
                  {PRICE_OPTIONS.map((opt) => {
                    const available = isPriceAvailable(opt.key);
                    const val = currentSpec[opt.key as keyof typeof currentSpec];
                    return (
                      <Radio key={opt.key} value={opt.key} disabled={!available}
                        style={{
                          padding: '6px 12px', border: '1px solid #e2e8f0', borderRadius: 6,
                          width: '100%', opacity: available ? 1 : 0.4,
                          background: selectedPriceKey === opt.key ? '#f0f4ff' : '#fff',
                        }}
                      >
                        <span>{opt.label}</span>
                        <Text strong style={{ marginLeft: 12, color: available ? '#f5222d' : '#94a3b8' }}>
                          {available ? `$${val.toLocaleString()}` : 'N/A'}
                        </Text>
                      </Radio>
                    );
                  })}
                </Space>
              </Radio.Group>

              {/* 数量 + 加入购物车 */}
              <Divider style={{ margin: '12px 0' }} />
              <div style={{
                display: 'flex', alignItems: 'center', justifyContent: 'space-between',
                background: '#f6f8ff', borderRadius: 8, padding: '12px 20px',
                border: '1px solid #e8ecf8',
              }}>
                <Space size="middle">
                  <span>
                    <Text type="secondary" style={{ fontSize: 12, display: 'block' }}>规格</Text>
                    <Tag color="blue">{selectedSpec}</Tag>
                  </span>
                  <span>
                    <Text type="secondary" style={{ fontSize: 12, display: 'block' }}>型号</Text>
                    <Text strong>{currentSpec.Model}</Text>
                  </span>
                  <span>
                    <Text type="secondary">数量：</Text>
                    <InputNumber min={1} max={9999} value={qty} onChange={(v) => { setQty(v ?? 1); setAdded(false); }} style={{ width: 70 }} />
                  </span>
                </Space>
                <Space direction="vertical" align="end" size={4}>
                  <Text type="secondary" style={{ fontSize: 12 }}>小计：</Text>
                  <Text strong style={{ fontSize: 20, color: '#f5222d' }}>
                    ${(unitPrice * qty).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                  </Text>
                  <Button type="primary" size="middle" icon={<ShoppingCartOutlined />}
                    onClick={handleAddToCart} disabled={added || !selectedSpec}>
                    {added ? '已加入购物车' : '加入购物车'}
                  </Button>
                </Space>
              </div>
            </>
          )}
        </div>
      ) : (
        <Empty description="无法加载产品详情" />
      )}
    </Modal>
  );
};

export default DSDetailModal;
