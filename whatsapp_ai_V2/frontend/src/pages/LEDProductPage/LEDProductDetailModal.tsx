import { useState } from 'react';
import {
  Modal, Descriptions, Tag, Spin, Empty, Typography,
  InputNumber, Button, Divider, message, Space,
} from 'antd';
import {
  CalculatorOutlined,
  ShoppingCartOutlined,
} from '@ant-design/icons';
import type { DescriptionsProps } from 'antd';
import { useProductStore } from '../../stores/productStore';
import { useCartStore, type CartLEDItem } from '../../stores/cartStore';
import { calculateLED } from '../../api';

const { Title, Text } = Typography;

/** 室内/外 + 类型 中文映射 */
const IN_OUT_MAP: Record<string, string> = { indoor: '室内', outdoor: '户外' };
const TYPE_MAP: Record<string, string> = { fixed: '固定安装', rental: '租赁' };

/**
 * LED 产品详情弹窗
 * 包含产品信息展示 + LED 尺寸计算器 + 加入购物车
 */
const LEDProductDetailModal: React.FC = () => {
  const { detailProduct, detailLoading, detailOpen, closeDetail } = useProductStore();
  const addLEDItem = useCartStore((s) => s.addLEDItem);

  // ---- 计算器状态 ----
  const [calcLength, setCalcLength] = useState<number | null>(3);
  const [calcHeight, setCalcHeight] = useState<number | null>(2);
  const [calcLoading, setCalcLoading] = useState(false);
  const [calcResult, setCalcResult] = useState<{
    cbLength: number;
    cbHeight: number;
    cbLengthCount: number;
    cbHeightCount: number;
    cbCounts: number;
    realLength: number;
    realHeight: number;
    realArea: number;
    totalPrice: number;
  } | null>(null);
  const [added, setAdded] = useState(false);

  if (!detailOpen) return null;

  const handleCalculate = async () => {
    if (!detailProduct) return;
    if (calcLength == null || calcHeight == null || calcLength <= 0 || calcHeight <= 0) {
      message.warning('请输入有效的长度和高度');
      return;
    }

    setCalcLoading(true);
    setCalcResult(null);
    try {
      const res = await calculateLED({
        model: detailProduct.model,
        length: calcLength,
        height: calcHeight,
      });
      if (res.code === 200 && res.data) {
        // 后端 LEDOutput 返回 qty/subtotal，但我们也需要更详细的尺寸信息
        // 所以这里调用后端后直接解析 args 或用本地计算备用
        setCalcResult({
          cbLength: 0,   // 从后端返回的 args 中暂无法取到，在加入购物车时再查
          cbHeight: 0,
          cbLengthCount: 0,
          cbHeightCount: 0,
          cbCounts: res.data.qty,
          realLength: 0,
          realHeight: 0,
          realArea: 0,
          totalPrice: res.data.subtotal,
        });
        setAdded(false);
        message.success('计算完成！');
      }
    } catch {
      // 错误已在拦截器中处理
    } finally {
      setCalcLoading(false);
    }
  };

  const handleAddToCart = () => {
    if (!detailProduct || !calcResult || calcLength == null || calcHeight == null) return;

    // 本地计算细节（箱体数量分解等）
    const sizeMatch = detailProduct.cabinets_size.match(/(\d+(?:\.\d+)?)/g);
    const cbLen = sizeMatch && sizeMatch.length >= 2 ? parseFloat(sizeMatch[0]) / 1000 : 0;
    const cbHgt = sizeMatch && sizeMatch.length >= 2 ? parseFloat(sizeMatch[1]) / 1000 : 0;
    const lenCount = cbLen > 0 ? Math.max(1, Math.floor(calcLength / cbLen)) : 0;
    const hgtCount = cbHgt > 0 ? Math.max(1, Math.floor(calcHeight / cbHgt)) : 0;
    const area = lenCount * cbLen * hgtCount * cbHgt;

    const item: CartLEDItem = {
      key: '',
      product: detailProduct,
      length: calcLength,
      height: calcHeight,
      cbLength: cbLen,
      cbHeight: cbHgt,
      cbLengthCount: lenCount,
      cbHeightCount: hgtCount,
      cabinetCount: lenCount * hgtCount,
      realLength: Math.round(lenCount * cbLen * 10000) / 10000,
      realHeight: Math.round(hgtCount * cbHgt * 10000) / 10000,
      realArea: Math.round(area * 10000) / 10000,
      totalPrice: calcResult.totalPrice,
    };

    addLEDItem(item);
    setAdded(true);
    message.success(`已将 ${detailProduct.model} 加入购物车`);
  };

  /** 基础信息 Descriptions */
  const baseItems: DescriptionsProps['items'] = detailProduct
    ? [
        { key: 'model', label: '产品型号', children: detailProduct.model },
        { key: 'performance', label: '性能选择', children: <Tag color="blue">{detailProduct.performance}</Tag> },
        { key: 'pixel_pitch', label: '点间距', children: detailProduct.pixel_pitch },
        {
          key: 'in_out',
          label: '室内/外',
          children: <Tag color={detailProduct.in_out === 'indoor' ? 'green' : 'orange'}>{IN_OUT_MAP[detailProduct.in_out] ?? detailProduct.in_out}</Tag>,
        },
        { key: 'type', label: '类型', children: TYPE_MAP[detailProduct.type] ?? detailProduct.type },
        { key: 'cabinets_size', label: '箱体尺寸', children: detailProduct.cabinets_size },
        {
          key: 'price',
          label: '参考价格 (USD/sqm)',
          children: (
            <Text strong style={{ color: '#f5222d', fontSize: 16 }}>
              ${detailProduct.usd_sqm_ex.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
            </Text>
          ),
        },
      ]
    : [];

  /** args 参数字段 */
  const argsItems: DescriptionsProps['items'] =
    detailProduct && detailProduct.args
      ? Object.entries(detailProduct.args).map(([key, value]) => ({
          key,
          label: key,
          children: value != null ? String(value) : '-',
        }))
      : [];

  return (
    <Modal
      title={
        <span>
          LED 产品详情
          {detailProduct && (
            <Text type="secondary" style={{ marginLeft: 12, fontSize: 14 }}>
              {detailProduct.model}
            </Text>
          )}
        </span>
      }
      open={detailOpen}
      onCancel={() => {
        setCalcResult(null);
        setAdded(false);
        closeDetail();
      }}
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
          {/* ===== 基本信息 ===== */}
          <Title level={5} style={{ marginTop: 0 }}>基本信息</Title>
          <Descriptions bordered column={2} size="small" items={baseItems} style={{ marginBottom: 0 }} />

          <Divider style={{ margin: '16px 0' }} />

          {/* ===== LED 尺寸计算器 ===== */}
          <Title level={5} style={{ marginTop: 0 }}>
            <CalculatorOutlined style={{ marginRight: 6 }} />
            LED 尺寸计算
          </Title>

          <div
            style={{
              background: '#f6f8ff',
              borderRadius: 8,
              padding: '16px 20px',
              border: '1px solid #e8ecf8',
            }}
          >
            <Space size="middle" wrap>
              <div>
                <Text type="secondary" style={{ fontSize: 12, display: 'block', marginBottom: 4 }}>
                  客户需求长度 (米)
                </Text>
                <InputNumber
                  min={0.1}
                  step={0.1}
                  value={calcLength}
                  onChange={(v) => { setCalcLength(v); setCalcResult(null); setAdded(false); }}
                  style={{ width: 130 }}
                  placeholder="如 3"
                  addonAfter="m"
                />
              </div>
              <div>
                <Text type="secondary" style={{ fontSize: 12, display: 'block', marginBottom: 4 }}>
                  客户需求高度 (米)
                </Text>
                <InputNumber
                  min={0.1}
                  step={0.1}
                  value={calcHeight}
                  onChange={(v) => { setCalcHeight(v); setCalcResult(null); setAdded(false); }}
                  style={{ width: 130 }}
                  placeholder="如 2"
                  addonAfter="m"
                />
              </div>
              <Button
                type="primary"
                icon={<CalculatorOutlined />}
                loading={calcLoading}
                onClick={handleCalculate}
                style={{ alignSelf: 'flex-end' }}
              >
                计算
              </Button>
            </Space>

            {/* 计算结果 */}
            {calcResult && (
              <div
                style={{
                  marginTop: 14,
                  padding: '12px 16px',
                  background: '#fff',
                  borderRadius: 6,
                  border: '1px solid #e2e8f0',
                }}
              >
                {/* 本地计算的详细信息 */}
                {detailProduct.cabinets_size && calcLength != null && calcHeight != null && (() => {
                  const sizeMatch = detailProduct.cabinets_size.match(/(\d+(?:\.\d+)?)/g);
                  const cbLen = sizeMatch && sizeMatch.length >= 2 ? parseFloat(sizeMatch[0]) / 1000 : 0;
                  const cbHgt = sizeMatch && sizeMatch.length >= 2 ? parseFloat(sizeMatch[1]) / 1000 : 0;
                  const lenCount = cbLen > 0 ? Math.max(1, Math.floor(calcLength / cbLen)) : 0;
                  const hgtCount = cbHgt > 0 ? Math.max(1, Math.floor(calcHeight / cbHgt)) : 0;
                  const area = lenCount * cbLen * hgtCount * cbHgt;

                  return (
                    <Descriptions bordered column={3} size="small" style={{ marginBottom: 8 }}>
                      <Descriptions.Item label="单个箱体尺寸">{detailProduct.cabinets_size}</Descriptions.Item>
                      <Descriptions.Item label="长度方向箱体数">{lenCount} 个</Descriptions.Item>
                      <Descriptions.Item label="高度方向箱体数">{hgtCount} 个</Descriptions.Item>
                      <Descriptions.Item label="实际尺寸">{`${(lenCount * cbLen).toFixed(3)}m × ${(hgtCount * cbHgt).toFixed(3)}m`}</Descriptions.Item>
                      <Descriptions.Item label="实际面积">{`${(Math.round(area * 10000) / 10000).toFixed(4)} m²`}</Descriptions.Item>
                      <Descriptions.Item label="箱体总数">
                        <Text strong style={{ fontSize: 16, color: '#4f6ef7' }}>{lenCount * hgtCount} 个</Text>
                      </Descriptions.Item>
                    </Descriptions>
                  );
                })()}

                {/* 总价 */}
                <div style={{ textAlign: 'right' }}>
                  <Text type="secondary" style={{ fontSize: 12 }}>预估总价：</Text>
                  <Text strong style={{ fontSize: 22, color: '#f5222d', marginLeft: 8 }}>
                    ${calcResult.totalPrice.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                  </Text>
                </div>

                {/* 加入购物车 */}
                <div style={{ textAlign: 'right', marginTop: 10 }}>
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
            )}
          </div>

          <Divider style={{ margin: '16px 0' }} />

          {/* ===== 其他参数 ===== */}
          {argsItems.length > 0 && (
            <>
              <Title level={5}>其他参数</Title>
              <Descriptions bordered column={2} size="small" items={argsItems} />
            </>
          )}
        </div>
      ) : (
        <Empty description="无法加载产品详情" />
      )}
    </Modal>
  );
};

export default LEDProductDetailModal;
