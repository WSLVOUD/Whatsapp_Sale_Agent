import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Button, Table, Tag, Typography, Empty, Popconfirm, Modal,
  Form, Input, message, Space, Result,
} from 'antd';
import {
  DeleteOutlined, ShoppingOutlined, FileTextOutlined,
  ArrowLeftOutlined, ClearOutlined, DownloadOutlined,
  SearchOutlined,
} from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import { useCartStore, type CartLEDItem, type CartLCDItem, type CartCtrlItem, type CartDSItem, type CartLPItem } from '../../stores/cartStore';
import { useAuthStore } from '../../stores';
import { createQuotation, downloadQuotationExcel } from '../../api';
import CustomerPickerModal, { type CustomerPickResult } from '../../components/CustomerPickerModal';
import type { QuotationCustomerInfo, QuotationSalesInfo } from '../../types';
import styles from './styles.module.css';

const { Text } = Typography;

const CartPage: React.FC = () => {
  const navigate = useNavigate();
  const {
    ledItems, lcdItems, ctrlItems, dsItems, lpItems,
    removeLEDItem, removeLCDItem, removeCtrlItem, removeDSItem, removeLPItem,
    clearAllCarts,
    totalLEDAmount, totalLCDAmount, totalCtrlAmount, totalDSAmount, totalLPAmount, grandTotal,
    totalItemCount,
  } = useCartStore();
  const user = useAuthStore((s) => s.user);

  // ---- 报价弹窗 ----
  const [quoteModalOpen, setQuoteModalOpen] = useState(false);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [quoteResult, setQuoteResult] = useState<{
    excel_filename: string;
    total_amount: number;
  } | null>(null);

  const [customerName, setCustomerName] = useState('');
  const [customerPhone, setCustomerPhone] = useState('');
  const [customerEmail, setCustomerEmail] = useState('');
  const [customerCompany, setCustomerCompany] = useState('');
  const [salesPhone, setSalesPhone] = useState(user?.whatsapp || '');

  const handleSelectCustomer = (result: CustomerPickResult) => {
    setCustomerName(result.pushname);
    setCustomerCompany(result.company || '');
    setCustomerPhone(result.phone_number || '');
    setCustomerEmail(result.email || '');
  };

  const handleCreateQuotation = async () => {
    if (!customerName.trim()) {
      message.warning('请选择客户');
      return;
    }

    const customerInfo: QuotationCustomerInfo = {
      name: customerName.trim(),
      phone: customerPhone.trim() || '-',
      email: customerEmail.trim() || '-',
      company: customerCompany.trim() || undefined,
    };
    const salesInfo: QuotationSalesInfo = {
      name: user?.name || user?.username || '',
      phone: salesPhone.trim() || '-',
      email: user?.email || user?.username || '',
    };

    // LED items
    const leds = ledItems.map((item) => ({
      model: item.product.model,
      qty: item.cabinetCount,
      square_price: item.product.usd_sqm_ex,
      subtotal: item.totalPrice,
      args: {
        pixel_pitch: item.product.pixel_pitch,
        cabinets_size: item.product.cabinets_size,
        led_size: `${item.length}m×${item.height}m`,
        real_size: `${item.realLength}m×${item.realHeight}m`,
        real_area: `${item.realArea}m²`,
        cb_count: `${item.cbLengthCount}×${item.cbHeightCount}`,
      },
    }));

    // LCD items
    const lcds = lcdItems.map((item) => ({
      model: item.model,
      qty: item.qty,
      unit_price: item.fobPrice,
      subtotal: item.fobPrice * item.qty,
      spec: item.description,
      lcd_type: item.product.type,
    }));

    // Controller items
    const controllers = ctrlItems.map((item) => ({
      model: item.model,
      qty: item.qty,
      unit_price: item.fobPrice,
      subtotal: item.fobPrice * item.qty,
      spec: item.description,
      ctrl_type: item.ctrlType,
    }));

    // Digital Signage items
    const dsProducts = dsItems.map((item) => ({
      model: item.model,
      qty: item.qty,
      unit_price: item.unitPrice,
      subtotal: item.unitPrice * item.qty,
      spec: `Type: ${item.productType} | Spec: ${item.specKey} | ${item.priceLabel}${item.remark ? ' | ' + item.remark : ''}`,
      ctrl_type: item.productType,
    }));

    // LED Processor items
    const lpProducts = lpItems.map((item) => ({
      model: item.model,
      qty: item.qty,
      unit_price: item.unitPrice,
      subtotal: item.unitPrice * item.qty,
      spec: item.description,
      ctrl_type: item.item,
    }));

    setSubmitting(true);
    try {
      const res = await createQuotation({
        customer_info: customerInfo,
        sales_info: salesInfo,
        leds,
        lcds,
        controllers: [...controllers, ...dsProducts, ...lpProducts],
      });
      if (res.code === 200) {
        setQuoteResult({ ...res.data, total_amount: grandTotal() });
        clearAllCarts();
        message.success('报价单生成成功！');
      }
    } catch { /* handled in interceptor */ }
    finally { setSubmitting(false); }
  };

  // ---- LED 表格列 ----
  const ledColumns: ColumnsType<CartLEDItem> = [
    { key: 'idx', title: '#', width: 40, render: (_, __, i) => i + 1 },
    {
      key: 'model', title: '产品型号', dataIndex: ['product', 'model'],
      render: (v: string, r) => (
        <div>
          <div style={{ fontWeight: 600 }}>{v}</div>
          <Space size={4} style={{ marginTop: 2 }}>
            <Tag color="blue">{r.product.performance}</Tag>
            <Tag>{r.product.pixel_pitch}</Tag>
          </Space>
        </div>
      ),
    },
    {
      key: 'size', title: '需求尺寸', width: 110,
      render: (_, r) => `${r.length}m × ${r.height}m`,
    },
    {
      key: 'cabinets', title: '箱体计算', width: 160,
      render: (_, r) => (
        <div>
          <div>{r.cbLengthCount}×{r.cbHeightCount} = {r.cabinetCount} 个</div>
          <div style={{ color: '#94a3b8', fontSize: 11 }}>
            实际: {r.realLength}m × {r.realHeight}m
          </div>
        </div>
      ),
    },
    {
      key: 'price', title: '价格', width: 120, align: 'right',
      render: (_, r) => (
        <Text strong style={{ color: '#f5222d', fontSize: 15 }}>
          ${r.totalPrice.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
        </Text>
      ),
    },
    {
      key: 'act', title: '', width: 50,
      render: (_, r) => (
        <Button type="text" danger size="small" icon={<DeleteOutlined />} onClick={() => removeLEDItem(r.key)} />
      ),
    },
  ];

  // ---- LCD 表格列 ----
  const lcdColumns: ColumnsType<CartLCDItem> = [
    { key: 'idx', title: '#', width: 40, render: (_, __, i) => i + 1 },
    {
      key: 'item', title: '产品信息',
      render: (_, r) => (
        <div>
          <div style={{ fontWeight: 600 }}>{r.item}</div>
          <div style={{ fontSize: 12, color: '#94a3b8' }}>{r.model}</div>
        </div>
      ),
    },
    {
      key: 'qty', title: '数量', width: 80, align: 'center',
      dataIndex: 'qty',
    },
    {
      key: 'unitPrice', title: '单价', width: 110, align: 'right',
      render: (_, r) => `$${r.fobPrice.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`,
    },
    {
      key: 'subtotal', title: '小计', width: 120, align: 'right',
      render: (_, r) => (
        <Text strong style={{ color: '#f5222d', fontSize: 15 }}>
          ${(r.fobPrice * r.qty).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
        </Text>
      ),
    },
    {
      key: 'act', title: '', width: 50,
      render: (_, r) => (
        <Button type="text" danger size="small" icon={<DeleteOutlined />} onClick={() => removeLCDItem(r.key)} />
      ),
    },
  ];

  // ---- 报价已生成 ----
  if (quoteResult) {
    return (
      <div className={styles.page}>
        <div className={styles.topBar}>
          <span className={styles.title}>购物车</span>
        </div>
        <div className={styles.content}>
          <Result
            status="success"
            title="报价单已生成！"
            subTitle={
              <div>
                <div>
                  总金额：<Text strong style={{ color: '#f5222d', fontSize: 18 }}>
                    ${quoteResult.total_amount.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                  </Text>
                </div>
              </div>
            }
            extra={[
              <Button key="dl" type="primary" icon={<DownloadOutlined />} onClick={() => downloadQuotationExcel(quoteResult.excel_filename)}>
                下载报价 Excel
              </Button>,
              <Button key="back" onClick={() => navigate('/products')}>继续挑选产品</Button>,
            ]}
          />
        </div>
      </div>
    );
  }

  const hasItems = totalItemCount() > 0;

  return (
    <div className={styles.page}>
      <div className={styles.topBar}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          <span className={styles.title}><ShoppingOutlined style={{ marginRight: 6 }} />购物车</span>
          {hasItems && <Tag color="blue">{totalItemCount()} 款产品</Tag>}
        </div>
        <Space>
          <Button icon={<ArrowLeftOutlined />} onClick={() => navigate('/products')}>继续挑选</Button>
          {hasItems && (
            <Popconfirm title="确定清空购物车？" onConfirm={() => { clearAllCarts(); message.success('购物车已清空'); }} okText="确定" cancelText="取消">
              <Button danger icon={<ClearOutlined />}>清空购物车</Button>
            </Popconfirm>
          )}
        </Space>
      </div>

      <div className={styles.content}>
        {!hasItems ? (
          <div className={styles.emptyWrap}>
            <Empty description="购物车是空的">
              <Button type="primary" onClick={() => navigate('/products')}>去挑选产品</Button>
            </Empty>
          </div>
        ) : (
          <>
            {/* LED 产品 */}
            {ledItems.length > 0 && (
              <div style={{ marginBottom: 24 }}>
                <div style={{ fontSize: 15, fontWeight: 600, marginBottom: 10, color: '#1e293b' }}>
                  💡 LED 产品
                </div>
                <div className={styles.tableCard}>
                  <Table<CartLEDItem>
                    rowKey="key" columns={ledColumns} dataSource={ledItems}
                    pagination={false} size="middle" scroll={{ x: 700 }}
                    locale={{ emptyText: '暂无' }}
                    summary={() => (
                      <Table.Summary.Row>
                        <Table.Summary.Cell index={0} colSpan={4} align="right">
                          <Text strong>LED 小计：</Text>
                        </Table.Summary.Cell>
                        <Table.Summary.Cell index={4} align="right">
                          <Text strong style={{ color: '#f5222d', fontSize: 16 }}>
                            ${totalLEDAmount().toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                          </Text>
                        </Table.Summary.Cell>
                        <Table.Summary.Cell index={5} />
                      </Table.Summary.Row>
                    )}
                  />
                </div>
              </div>
            )}

            {/* LCD 产品 */}
            {lcdItems.length > 0 && (
              <div style={{ marginBottom: 24 }}>
                <div style={{ fontSize: 15, fontWeight: 600, marginBottom: 10, color: '#1e293b' }}>
                  🖥️ LCD 产品
                </div>
                <div className={styles.tableCard}>
                  <Table<CartLCDItem>
                    rowKey="key" columns={lcdColumns} dataSource={lcdItems}
                    pagination={false} size="middle" scroll={{ x: 600 }}
                    locale={{ emptyText: '暂无' }}
                    summary={() => (
                      <Table.Summary.Row>
                        <Table.Summary.Cell index={0} colSpan={4} align="right">
                          <Text strong>LCD 小计：</Text>
                        </Table.Summary.Cell>
                        <Table.Summary.Cell index={4} align="right">
                          <Text strong style={{ color: '#f5222d', fontSize: 16 }}>
                            ${totalLCDAmount().toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                          </Text>
                        </Table.Summary.Cell>
                        <Table.Summary.Cell index={5} />
                      </Table.Summary.Row>
                    )}
                  />
                </div>
              </div>
            )}

            {/* 控制器产品 */}
            {ctrlItems.length > 0 && (
              <div style={{ marginBottom: 24 }}>
                <div style={{ fontSize: 15, fontWeight: 600, marginBottom: 10, color: '#1e293b' }}>
                  🎛️ 控制器产品
                </div>
                <div className={styles.tableCard}>
                  <Table<CartCtrlItem>
                    rowKey="key"
                    columns={[
                      { key: 'idx', title: '#', width: 40, render: (_, __, i) => i + 1 },
                      { key: 'item', title: '产品信息', render: (_, r) => (<div><div style={{ fontWeight: 600 }}>{r.item}</div><div style={{ fontSize: 12, color: '#94a3b8' }}>{r.model}</div></div>) },
                      { key: 'qty', title: '数量', width: 80, align: 'center', dataIndex: 'qty' },
                      { key: 'price', title: '单价', width: 110, align: 'right', render: (_, r) => `$${r.fobPrice.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}` },
                      { key: 'sub', title: '小计', width: 120, align: 'right', render: (_, r) => (<Text strong style={{ color: '#f5222d', fontSize: 15 }}>${(r.fobPrice * r.qty).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</Text>) },
                      { key: 'act', title: '', width: 50, render: (_, r) => (<Button type="text" danger size="small" icon={<DeleteOutlined />} onClick={() => removeCtrlItem(r.key)} />) },
                    ]}
                    dataSource={ctrlItems}
                    pagination={false} size="middle" scroll={{ x: 600 }}
                    summary={() => (
                      <Table.Summary.Row>
                        <Table.Summary.Cell index={0} colSpan={4} align="right"><Text strong>控制器小计：</Text></Table.Summary.Cell>
                        <Table.Summary.Cell index={4} align="right"><Text strong style={{ color: '#f5222d', fontSize: 16 }}>${totalCtrlAmount().toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</Text></Table.Summary.Cell>
                        <Table.Summary.Cell index={5} />
                      </Table.Summary.Row>
                    )}
                  />
                </div>
              </div>
            )}

            {/* 数字标牌产品 */}
            {dsItems.length > 0 && (
              <div style={{ marginBottom: 24 }}>
                <div style={{ fontSize: 15, fontWeight: 600, marginBottom: 10, color: '#1e293b' }}>📺 数字标牌</div>
                <div className={styles.tableCard}>
                  <Table<CartDSItem>
                    rowKey="key"
                    columns={[
                      { key: 'idx', title: '#', width: 40, render: (_, __, i) => i + 1 },
                      { key: 'info', title: '产品信息', render: (_, r) => (<div><div style={{ fontWeight: 600 }}>{r.productType}</div><div style={{ fontSize: 12, color: '#64748b' }}>规格: {r.specKey} | {r.model} | {r.priceLabel}</div></div>) },
                      { key: 'qty', title: '数量', width: 70, align: 'center', dataIndex: 'qty' },
                      { key: 'price', title: '单价', width: 100, align: 'right', render: (_, r) => `$${r.unitPrice.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}` },
                      { key: 'sub', title: '小计', width: 110, align: 'right', render: (_, r) => (<Text strong style={{ color: '#f5222d', fontSize: 15 }}>${(r.unitPrice * r.qty).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</Text>) },
                      { key: 'act', title: '', width: 50, render: (_, r) => (<Button type="text" danger size="small" icon={<DeleteOutlined />} onClick={() => removeDSItem(r.key)} />) },
                    ]}
                    dataSource={dsItems} pagination={false} size="middle" scroll={{ x: 600 }}
                    summary={() => (
                      <Table.Summary.Row>
                        <Table.Summary.Cell index={0} colSpan={4} align="right"><Text strong>数字标牌小计：</Text></Table.Summary.Cell>
                        <Table.Summary.Cell index={4} align="right"><Text strong style={{ color: '#f5222d', fontSize: 16 }}>${totalDSAmount().toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</Text></Table.Summary.Cell>
                        <Table.Summary.Cell index={5} />
                      </Table.Summary.Row>
                    )}
                  />
                </div>
              </div>
            )}

            {/* LED 处理器产品 */}
            {lpItems.length > 0 && (
              <div style={{ marginBottom: 24 }}>
                <div style={{ fontSize: 15, fontWeight: 600, marginBottom: 10, color: '#1e293b' }}>🔌 LED 处理器</div>
                <div className={styles.tableCard}>
                  <Table<CartLPItem>
                    rowKey="key"
                    columns={[
                      { key: 'idx', title: '#', width: 40, render: (_, __, i) => i + 1 },
                      { key: 'info', title: '产品信息', render: (_, r) => (<div><div style={{ fontWeight: 600 }}>{r.item}</div><div style={{ fontSize: 12, color: '#64748b' }}>{r.productType} | {r.specKey} | {r.model}</div></div>) },
                      { key: 'qty', title: '数量', width: 70, align: 'center', dataIndex: 'qty' },
                      { key: 'price', title: '单价', width: 100, align: 'right', render: (_, r) => `$${r.unitPrice.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}` },
                      { key: 'sub', title: '小计', width: 110, align: 'right', render: (_, r) => (<Text strong style={{ color: '#f5222d', fontSize: 15 }}>${(r.unitPrice * r.qty).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</Text>) },
                      { key: 'act', title: '', width: 50, render: (_, r) => (<Button type="text" danger size="small" icon={<DeleteOutlined />} onClick={() => removeLPItem(r.key)} />) },
                    ]}
                    dataSource={lpItems} pagination={false} size="middle" scroll={{ x: 600 }}
                    summary={() => (
                      <Table.Summary.Row>
                        <Table.Summary.Cell index={0} colSpan={4} align="right"><Text strong>LED 处理器小计：</Text></Table.Summary.Cell>
                        <Table.Summary.Cell index={4} align="right"><Text strong style={{ color: '#f5222d', fontSize: 16 }}>${totalLPAmount().toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</Text></Table.Summary.Cell>
                        <Table.Summary.Cell index={5} />
                      </Table.Summary.Row>
                    )}
                  />
                </div>
              </div>
            )}

            {/* 汇总 + 生成报价 */}
            <div className={styles.footer}>
              <div className={styles.totalRow}>
                <Text style={{ fontSize: 16 }}>合计：</Text>
                <Text strong style={{ fontSize: 24, color: '#f5222d' }}>
                  ${grandTotal().toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                </Text>
              </div>
              <Button type="primary" size="large" icon={<FileTextOutlined />} onClick={() => setQuoteModalOpen(true)}>
                生成报价
              </Button>
            </div>
          </>
        )}
      </div>

      {/* ========= 生成报价弹窗 ========= */}
      <Modal
        title="生成报价单"
        open={quoteModalOpen}
        onCancel={() => setQuoteModalOpen(false)}
        onOk={handleCreateQuotation}
        confirmLoading={submitting}
        okText="确认生成"
        cancelText="取消"
        width={640}
        destroyOnClose
      >
        <div style={{ display: 'flex', gap: 20 }}>
          <div style={{ flex: 1 }}>
            <Text strong style={{ display: 'block', marginBottom: 12 }}>👤 客户信息</Text>
            <Form layout="vertical" size="small">
              <Form.Item label="客户姓名" required style={{ marginBottom: 8 }}>
                <div style={{ display: 'flex', gap: 8 }}>
                  <Input value={customerName} onChange={(e) => setCustomerName(e.target.value)} readOnly placeholder="点击右侧按钮选择" style={{ flex: 1 }} />
                  <Button icon={<SearchOutlined />} onClick={() => setPickerOpen(true)}>选择</Button>
                </div>
              </Form.Item>
              <Form.Item label="电话" style={{ marginBottom: 8 }}>
                <Input value={customerPhone} onChange={(e) => setCustomerPhone(e.target.value)} placeholder="请输入客户电话" />
              </Form.Item>
              <Form.Item label="邮箱" style={{ marginBottom: 8 }}>
                <Input value={customerEmail} onChange={(e) => setCustomerEmail(e.target.value)} placeholder="请输入客户邮箱" />
              </Form.Item>
              <Form.Item label="公司名称" style={{ marginBottom: 0 }}>
                <Input value={customerCompany} onChange={(e) => setCustomerCompany(e.target.value)} placeholder="自动填入或手动输入" />
              </Form.Item>
            </Form>
          </div>

          <div style={{ flex: 1 }}>
            <Text strong style={{ display: 'block', marginBottom: 12 }}>🧑‍💼 销售员信息</Text>
            <Form layout="vertical" size="small">
              <Form.Item label="姓名" style={{ marginBottom: 8 }}>
                <Input value={user?.name || ''} disabled />
              </Form.Item>
              <Form.Item label="电话" style={{ marginBottom: 8 }}>
                <Input value={salesPhone} onChange={(e) => setSalesPhone(e.target.value)} placeholder="请输入销售员电话" />
              </Form.Item>
              <Form.Item label="邮箱/账号" style={{ marginBottom: 0 }}>
                <Input value={user?.email || ''} disabled />
              </Form.Item>
            </Form>
            <div style={{ marginTop: 20, padding: '12px 16px', background: '#fff7e6', borderRadius: 6, border: '1px solid #ffd591' }}>
              <Text type="secondary" style={{ fontSize: 12 }}>报价产品数</Text>
              <div style={{ fontSize: 18, fontWeight: 700 }}>
                {ledItems.length > 0 && `LED ${ledItems.length} 款`}
                {ledItems.length > 0 && lcdItems.length > 0 && ' + '}
                {lcdItems.length > 0 && `LCD ${lcdItems.length} 款`}
                {(ledItems.length > 0 || lcdItems.length > 0) && ctrlItems.length > 0 && ' + '}
                {ctrlItems.length > 0 && `控制器 ${ctrlItems.length} 款`}
                {(ledItems.length > 0 || lcdItems.length > 0 || ctrlItems.length > 0) && dsItems.length > 0 && ' + '}
                {dsItems.length > 0 && `数字标牌 ${dsItems.length} 款`}
              </div>
              <Text type="secondary" style={{ fontSize: 12 }}>预估总金额</Text>
              <div style={{ fontSize: 20, fontWeight: 700, color: '#f5222d' }}>
                ${grandTotal().toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
              </div>
            </div>
          </div>
        </div>
      </Modal>

      <CustomerPickerModal open={pickerOpen} onClose={() => setPickerOpen(false)} onSelect={handleSelectCustomer} />
    </div>
  );
};

export default CartPage;
