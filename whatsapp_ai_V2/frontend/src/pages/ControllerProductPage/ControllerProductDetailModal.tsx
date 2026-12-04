import { useState } from 'react';
import {
  Modal, Descriptions, Tag, Spin, Empty, Typography,
  InputNumber, Button, Divider, Space, message,
} from 'antd';
import { ShoppingCartOutlined } from '@ant-design/icons';
import type { DescriptionsProps } from 'antd';
import { useControllerStore } from '../../stores/controllerStore';
import { useCartStore, type CartCtrlItem } from '../../stores/cartStore';

const { Title, Text } = Typography;

const ControllerProductDetailModal: React.FC = () => {
  const { detailProduct, detailLoading, detailOpen, closeDetail } = useControllerStore();
  const addCtrlItem = useCartStore((s) => s.addCtrlItem);
  const [qty, setQty] = useState<number>(1);
  const [added, setAdded] = useState(false);

  if (!detailOpen) return null;

  const handleAddToCart = () => {
    if (!detailProduct || qty <= 0) return;

    const item: CartCtrlItem = {
      key: '',
      product: detailProduct,
      item: detailProduct.Item,
      model: detailProduct.Model,
      fobPrice: detailProduct.FOB_Price,
      qty,
      description: detailProduct.Description,
      ctrlType: detailProduct.type,
    };
    addCtrlItem(item);
    setAdded(true);
    message.success(`已将 ${detailProduct.Item} 加入购物车`);
  };

  const baseItems: DescriptionsProps['items'] = [
    { key: 'item', label: '产品名称', children: detailProduct?.Item },
    { key: 'model', label: '产品型号', children: detailProduct?.Model },
    { key: 'type', label: '产品类型', children: <Tag color="purple">{detailProduct?.type}</Tag> },
    {
      key: 'price', label: '单价 (FOB)',
      children: <Text strong style={{ color: '#f5222d', fontSize: 16 }}>
        ${detailProduct?.FOB_Price.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
      </Text>,
    },
  ];

  return (
    <Modal
      title={<span>控制器产品详情<Text type="secondary" style={{ marginLeft: 12, fontSize: 14 }}>{detailProduct?.Item}</Text></span>}
      open={detailOpen}
      onCancel={() => { setAdded(false); setQty(1); closeDetail(); }}
      footer={null}
      width={720}
      destroyOnClose
    >
      {detailLoading ? (
        <div style={{ textAlign: 'center', padding: '40px 0' }}><Spin tip="加载中…" /></div>
      ) : detailProduct ? (
        <div>
          <Title level={5} style={{ marginTop: 0 }}>基本信息</Title>
          <Descriptions bordered column={2} size="small" items={baseItems} style={{ marginBottom: 12 }} />

          <Title level={5}>产品描述</Title>
          <div style={{
            background: '#f8fafc', borderRadius: 6, padding: '12px 16px',
            border: '1px solid #e2e8f0', maxHeight: 300, overflow: 'auto',
            whiteSpace: 'pre-wrap', fontSize: 13, lineHeight: 1.8, color: '#334155',
            marginBottom: 12,
          }}>
            {detailProduct.Description}
          </div>

          <Divider style={{ margin: '16px 0' }} />
          <div style={{
            display: 'flex', alignItems: 'center', justifyContent: 'space-between',
            background: '#f6f8ff', borderRadius: 8, padding: '12px 20px',
            border: '1px solid #e8ecf8',
          }}>
            <Space>
              <Text type="secondary">数量：</Text>
              <InputNumber min={1} max={9999} value={qty} onChange={(v) => { setQty(v ?? 1); setAdded(false); }} style={{ width: 80 }} />
              <Text type="secondary" style={{ marginLeft: 16 }}>小计：</Text>
              <Text strong style={{ fontSize: 18, color: '#f5222d' }}>
                ${((detailProduct?.FOB_Price ?? 0) * qty).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
              </Text>
            </Space>
            <Button type="primary" size="large" icon={<ShoppingCartOutlined />} onClick={handleAddToCart} disabled={added}>
              {added ? '已加入购物车' : '加入购物车'}
            </Button>
          </div>
        </div>
      ) : (
        <Empty description="无法加载产品详情" />
      )}
    </Modal>
  );
};

export default ControllerProductDetailModal;
