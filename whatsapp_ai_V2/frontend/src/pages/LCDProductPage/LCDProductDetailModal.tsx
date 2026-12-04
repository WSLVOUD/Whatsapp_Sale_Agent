import { useState } from 'react';
import {
  Modal, Descriptions, Tag, Spin, Empty, Typography,
  InputNumber, Button, Divider, Radio, Space, message,
} from 'antd';
import { ShoppingCartOutlined } from '@ant-design/icons';
import type { DescriptionsProps } from 'antd';
import { useLCDStore } from '../../stores/lcdStore';
import { useCartStore, type CartLCDItem } from '../../stores/cartStore';
import AuthImage from '../../components/AuthImage';

const { Title, Text } = Typography;

/** category 中文映射 */
const CATEGORY_LABELS: Record<string, string> = {
  screen: '屏幕', bracket: '支架', others: '其他',
};

/** 需要在卡片预览中跳过的字段 */
const SKIP_FIELDS = new Set([
  'type', 'category', 'Model', 'Item', 'Picture',
  'FOB_Price', 'FOB_Price(IFP+Cam+Mic)', 'Description',
  'Size',
]);

/**
 * LCD 产品详情弹窗
 */
const LCDProductDetailModal: React.FC = () => {
  const { detailProduct, detailLoading, detailOpen, closeDetail } = useLCDStore();
  const addLCDItem = useCartStore((s) => s.addLCDItem);

  const [qty, setQty] = useState<number>(1);
  const [selectedPriceKey, setSelectedPriceKey] = useState<string>('FOB_Price');
  const [added, setAdded] = useState(false);

  if (!detailOpen) return null;

  const displayName = detailProduct?.Item || detailProduct?.Model || '';
  const hasUpgrade = detailProduct?.['FOB_Price(IFP+Cam+Mic)'] != null;
  const selectedPrice = selectedPriceKey === 'FOB_Price(IFP+Cam+Mic)'
    ? detailProduct?.['FOB_Price(IFP+Cam+Mic)'] ?? 0
    : detailProduct?.FOB_Price ?? 0;

  /** 构建 description 文本 */
  const buildDescription = (): string => {
    if (!detailProduct) return '';
    if (detailProduct.Description) return detailProduct.Description;
    // 没有 Description 字段时，把除了分类筛选之外的所有字段作为 Description
    const parts: string[] = [];
    for (const [key, value] of Object.entries(detailProduct)) {
      if (key === 'type' || key === 'category' || key === 'Model' || key === 'Item' ||
          key === 'Picture' || key === 'FOB_Price' || key === 'FOB_Price(IFP+Cam+Mic)' ||
          key === 'Description') continue;
      if (value != null && value !== '') {
        parts.push(`${key}: ${value}`);
      }
    }
    return parts.join('\n');
  };

  const handleAddToCart = () => {
    if (!detailProduct || qty <= 0) return;
    const desc = buildDescription();

    const item: CartLCDItem = {
      key: '',
      product: detailProduct,
      item: displayName,
      model: detailProduct.Model,
      fobPrice: selectedPrice,
      qty,
      description: desc,
    };

    addLCDItem(item);
    setAdded(true);
    message.success(`已将 ${displayName} 加入购物车`);
  };

  // 基本信息 items
  const baseItems: DescriptionsProps['items'] = [
    { key: 'item', label: '产品名称', children: displayName },
    { key: 'model', label: '产品型号', children: detailProduct?.Model },
    { key: 'category', label: '产品大类', children: <Tag color="blue">{CATEGORY_LABELS[detailProduct?.category ?? ''] ?? detailProduct?.category}</Tag> },
    { key: 'type', label: '产品小类', children: detailProduct?.type },
  ];
  if (detailProduct?.Size) {
    baseItems.push({ key: 'size', label: '尺寸', children: detailProduct.Size });
  }

  // 价格选择
  const priceItems: DescriptionsProps['items'] = [];
  if (hasUpgrade) {
    priceItems.push({
      key: 'price_select',
      label: '选择价格版本',
      children: (
        <Radio.Group
          value={selectedPriceKey}
          onChange={(e) => { setSelectedPriceKey(e.target.value); setAdded(false); }}
        >
          <Radio.Button value="FOB_Price" style={{ marginBottom: 4 }}>
            标准版 ${detailProduct?.FOB_Price.toLocaleString()}
          </Radio.Button>
          <Radio.Button value="FOB_Price(IFP+Cam+Mic)">
            升级版 ${detailProduct?.['FOB_Price(IFP+Cam+Mic)']?.toLocaleString()}
          </Radio.Button>
        </Radio.Group>
      ),
    });
  } else {
    priceItems.push({
      key: 'price',
      label: '价格 (FOB)',
      children: (
        <Text strong style={{ color: '#f5222d', fontSize: 16 }}>
          ${detailProduct?.FOB_Price.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
        </Text>
      ),
    });
  }

  // 其他参数字段（排除已知字段 + 分类筛选字段）
  const otherItems: DescriptionsProps['items'] = detailProduct
    ? Object.entries(detailProduct)
        .filter(([k]) => !SKIP_FIELDS.has(k) && k !== 'Description' && k !== 'Size')
        .map(([key, value]) => ({
          key,
          label: key,
          children: value != null ? String(value) : '-',
        }))
    : [];

  return (
    <Modal
      title={
        <span>
          LCD 产品详情
          <Text type="secondary" style={{ marginLeft: 12, fontSize: 14 }}>
            {displayName}
          </Text>
        </span>
      }
      open={detailOpen}
      onCancel={() => { setAdded(false); setQty(1); closeDetail(); }}
      footer={null}
      width={720}
      destroyOnClose
    >
      {detailLoading ? (
        <div style={{ textAlign: 'center', padding: '40px 0' }}>
          <Spin tip="加载中…" />
        </div>
      ) : detailProduct ? (
        <div>
          {/* 产品图片 */}
          {detailProduct.Picture && (
            <div style={{ textAlign: 'center', marginBottom: 16, minHeight: 120 }}>
              <AuthImage
                picturePath={detailProduct.Picture}
                alt={displayName}
                style={{ maxHeight: 280 }}
              />
            </div>
          )}

          <Title level={5} style={{ marginTop: 0 }}>基本信息</Title>
          <Descriptions bordered column={2} size="small" items={baseItems} style={{ marginBottom: 12 }} />

          <Descriptions bordered column={2} size="small" items={priceItems} style={{ marginBottom: 12 }} />

          {otherItems.length > 0 && (
            <>
              <Title level={5}>其他参数</Title>
              <Descriptions bordered column={2} size="small" items={otherItems} style={{ marginBottom: 12 }} />
            </>
          )}

          {/* Description */}
          {detailProduct.Description && (
            <>
              <Title level={5}>产品描述</Title>
              <div style={{
                background: '#f8fafc', borderRadius: 6, padding: '12px 16px',
                border: '1px solid #e2e8f0', maxHeight: 260, overflow: 'auto',
                whiteSpace: 'pre-wrap', fontSize: 13, lineHeight: 1.8, color: '#334155',
              }}>
                {detailProduct.Description}
              </div>
            </>
          )}

          {/* 数量 + 加入购物车 */}
          <Divider style={{ margin: '16px 0' }} />
          <div style={{
            display: 'flex', alignItems: 'center', justifyContent: 'space-between',
            background: '#f6f8ff', borderRadius: 8, padding: '12px 20px',
            border: '1px solid #e8ecf8',
          }}>
            <Space>
              <Text type="secondary">数量：</Text>
              <InputNumber
                min={1}
                max={9999}
                value={qty}
                onChange={(v) => { setQty(v ?? 1); setAdded(false); }}
                style={{ width: 80 }}
              />
              <Text type="secondary" style={{ marginLeft: 16 }}>
                小计：
              </Text>
              <Text strong style={{ fontSize: 18, color: '#f5222d' }}>
                ${(selectedPrice * qty).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
              </Text>
            </Space>
            <Button
              type="primary"
              size="large"
              icon={<ShoppingCartOutlined />}
              onClick={handleAddToCart}
              disabled={added}
            >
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

export default LCDProductDetailModal;
