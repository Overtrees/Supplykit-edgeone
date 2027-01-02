import { t } from '../../locale'
import { FLD_EN, FLD_ZH } from './fieldNames'
/**
 * 清洗导入的字段字典与预设(纯数据/纯函数, 无 React 依赖)。
 *
 * 从 CleansingPage 外提: 原文件 2398 行里约 490 行是这类常量, 与渲染无关。
 * 口径说明保留原位注释(必填列为什么这么定、别名为什么这么归一), 改动前先读。
 */

/** 列名信息(detect 接口返回的列) */
export interface ColumnInfo {
  name?: string
  [k: string]: unknown
}

/** 列映射条目(导入清洗): target/t 为映射目标字段, 动态列配置走 unknown */
export interface ColMapItem {
  target?: string
  t?: string
  [k: string]: unknown
}

/** 用户自定义字段(映射/预览下拉末尾追加) */
export interface CustomField {
  t?: string
  l?: string
  tp?: string
  [k: string]: unknown
}

/** 表格列状态映射行(值→销量池/仅记录) */
export interface ColMapRow {
  name?: string
  group?: string
  [k: string]: unknown
}

/** 失败明细行 */
export interface FailDetail {
  sku?: string
  reason?: string
  [k: string]: unknown
}

/** 清洗各接口(detect/preview/execute/status/dup-check)的统一响应形状:
 *  已知字段精确类型, 动态扩展字段在边界处收敛为 unknown。 */
export interface CleanseData {
  ok?: boolean
  error?: string
  message?: string
  columns?: ColumnInfo[]
  expiry_skus?: string[]
  total?: number
  preview?: Record<string, unknown>[]
  success?: number
  failed?: number
  duplicate?: boolean
  overlap_partial?: boolean
  total_rows?: number
  task_id?: string
  async?: boolean
  submitted?: number | string
  failed_details?: FailDetail[]
  status?: string
  page?: number
  new?: number
  overlap?: number
  [k: string]: unknown
}

/** 字段字典条目(TARGET_FIELDS 各数组元素) */
export interface FieldDef {
  t: string
  l: string
  tp: string
  [k: string]: unknown
}

export const INV_FIELDS = [
  { t: 'warehouse', l: 'warehouse', tp: 'string' },
  { t: 'sku', l: 'sku', tp: 'string' },
  { t: 'barcode', l: 'barcode', tp: 'string' },
  { t: 'product_name', l: 'product_name', tp: 'string' },
  { t: 'channel', l: 'channel', tp: 'string' },
  { t: 'brand', l: 'brand', tp: 'string' },
  { t: 'price', l: 'price', tp: 'number' },
  { t: 'beginning_stock', l: 'beginning_stock', tp: 'number' },
  { t: 'in_transit_qty', l: 'in_transit_qty', tp: 'number' },
  { t: 'month_inbound', l: 'month_inbound', tp: 'number' },
  { t: 'month_outbound', l: 'month_outbound', tp: 'number' },
  { t: 'available_qty', l: 'available_qty', tp: 'number' },
  { t: 'turnover_days', l: 'turnover_days', tp: 'number' },
  { t: 'c_transit', l: 'c_transit', tp: 'number' },
  { t: 'locked_qty', l: 'locked_qty', tp: 'number' },
  // 手工安全线(备选): 动态线(日销×周期)优先, 仅动态不可算时兜底; 留空/0=不设
  { t: 'safety_qty', l: 'safety_qty', tp: 'number' },
  { t: 'weight', l: 'weight', tp: 'number' },
  { t: 'volume', l: 'volume', tp: 'number' },
  { t: 'note', l: 'note', tp: 'string' },
]
export const PROD_FIELDS = [
  { t: 'sku', l: 'sku', tp: 'string' },
  { t: 'barcode', l: 'barcode', tp: 'string' },
  { t: 'channel', l: 'channel', tp: 'string' },
  { t: 'product_name', l: 'product_name', tp: 'string' },
  { t: 'store', l: 'store', tp: 'string' },
  { t: 'category', l: 'category', tp: 'string' },
  { t: 'brand', l: 'brand', tp: 'string' },
  { t: 'price', l: 'price', tp: 'number' },
  { t: 'box_qty', l: 'box_qty', tp: 'number' },
  { t: 'unit', l: 'unit', tp: 'string' },
  { t: 'weight', l: 'weight', tp: 'number' },
  { t: 'volume', l: 'volume', tp: 'number' },
  { t: 'status', l: 'status', tp: 'string' },
  // 2026-11-01 是否做效期管理(三态: 是/否; 必填): 决定后续出入库按效期精确扣减还是按到货顺序扣减
  { t: 'expiry_managed', l: 'expiry_managed', tp: 'string' },
]
export const SYS_FIELDS = [
  { t: 'order_no', l: 'order_no', tp: 'string' },
  { t: 'barcode', l: 'barcode', tp: 'string' },
  { t: 'store', l: 'store', tp: 'string' },
  { t: 'warehouse', l: 'warehouse', tp: 'string' },
  { t: 'product_name', l: 'product_name', tp: 'string' },
  { t: 'total_amount', l: 'total_amount', tp: 'number' },
  { t: 'order_status', l: 'order_status', tp: 'string' },
  { t: 'ordered_at', l: 'ordered_at', tp: 'date' },
  { t: 'paid_at', l: 'paid_at', tp: 'date' },
  { t: 'prod_date', l: 'prod_date', tp: 'date' },
  { t: 'exp_date', l: 'exp_date', tp: 'date' },
  { t: 'source_order_id', l: 'source_order_id', tp: 'string' },
  { t: 'sku', l: 'sku', tp: 'string' },
  { t: 'quantity', l: 'quantity', tp: 'number' },
  { t: 'unit_price', l: 'unit_price', tp: 'number' },
  { t: 'supplier', l: 'supplier', tp: 'string' },
  { t: 'supplier_code', l: 'supplier_code', tp: 'string' },
  { t: 'remark', l: 'remark', tp: 'string' },
  { t: 'platform', l: 'platform', tp: 'string' },
  { t: 'shipped_at', l: 'shipped_at', tp: 'date' },
  { t: 'sender', l: 'sender', tp: 'string' },
  { t: 'sender_phone', l: 'sender_phone', tp: 'string' },
  { t: 'currency', l: 'currency', tp: 'string' },
  { t: 'discount', l: 'discount', tp: 'number' },
  { t: 'freight', l: 'freight', tp: 'number' },
  { t: 'category', l: 'category', tp: 'string' },
  { t: 'brand', l: 'brand', tp: 'string' },
  { t: 'spec', l: 'spec', tp: 'string' },
  { t: 'weight', l: 'weight', tp: 'number' },
  { t: 'volume', l: 'volume', tp: 'number' },
  // GMV 金额明细(方案A): 运费/补贴/税费/满减/实付
  { t: 'freight_amount', l: 'freight_amount', tp: 'number' },
  { t: 'subsidy_amount', l: 'subsidy_amount', tp: 'number' },
  { t: 'tax_amount', l: 'tax_amount', tp: 'number' },
  { t: 'discount_amount', l: 'discount_amount', tp: 'number' },
  { t: 'actual_amount', l: 'actual_amount', tp: 'number' },
  // 供应商导入
  { t: 'supplier_name', l: 'supplier_name', tp: 'string' },
  { t: 'contact_person', l: 'contact_person', tp: 'string' },
  { t: 'contact_phone', l: 'contact_phone', tp: 'string' },
  { t: 'score', l: 'score', tp: 'number' },
  { t: 'status', l: 'status', tp: 'string' },
  // 进销存B仓
  { t: 'c_transit', l: 'c_transit', tp: 'number' },
]
export const ALIAS = {
  订单号: 'order_no',
  订单编号: 'order_no',
  采购单号: 'order_no',
  原始单号: 'source_order_id',
  外部单号: 'source_order_id',
  平台订单号: 'source_order_id',
  商品编号: 'sku',
  货号: 'sku',
  SKU: 'sku',
  商品名称: 'product_name',
  产品名称: 'product_name',
  名称: 'product_name',
  数量: 'quantity',
  采购数量: 'quantity',
  订货数量: 'quantity',
  原始采购数量: 'quantity',
  单价: 'unit_price',
  价格: 'unit_price',
  采购价格: 'unit_price',
  金额: 'total_amount',
  总金额: 'total_amount',
  采购金额: 'total_amount',
  实收金额: 'total_amount',
  店铺: 'store',
  店铺名: 'store',
  门店: 'store',
  仓库: 'warehouse',
  京东仓库: 'warehouse',
  发货仓: 'warehouse',
  状态: 'order_status',
  订单状态: 'order_status',
  日期: 'ordered_at',
  订购时间: 'ordered_at',
  下单时间: 'ordered_at',
  入库时间: 'paid_at',
  供应商: 'supplier',
  供应商名称: 'supplier_name',
  供应商编码: 'supplier_code',
  供应商编号: 'supplier_code',
  供应商简码: 'supplier_code',
  联系人: 'contact_person',
  联系电话: 'contact_phone',
  评分: 'score',
  运费: 'freight_amount',
  折扣: 'discount_amount',
  平台补贴: 'subsidy_amount',
  税费: 'tax_amount',
  税额: 'tax_amount',
  实际支付: 'actual_amount',
  实付金额: 'actual_amount',
  'B-C调拨在途': 'c_transit',
  调拨在途: 'c_transit',
  商品状态: 'status',
  在售: 'status',
  停用: 'status',
  备注: 'remark',
  平台: 'platform',
  订单来源: 'platform',
  来源: 'platform',
  收货人: 'sender',
  收货负责人: 'sender',
  收货电话: 'sender_phone',
  电话: 'sender_phone',
  币种: 'currency',
  货币: 'currency',
  品牌: 'brand',
  规格: 'spec',
  分类: 'category',
  商品分类: 'category',
  // 2026-11-01 补: 69码 此前**没有任何别名** —— 客户表里这列叫「69码/条形码/条码」居多,
  //   智能建议一律识别不出, 全靠手工映射; 而 69码 正是多码链路的入口, 漏映射 = 整批无码。
  '69码': 'barcode',
  '69 码': 'barcode',
  '69条码': 'barcode',
  条码: 'barcode',
  条形码: 'barcode',
  商品条码: 'barcode',
  国际条码: 'barcode',
  国标码: 'barcode',
  是否做效期管理: 'expiry_managed',
  是否效期管理: 'expiry_managed',
  效期管理: 'expiry_managed',
  是否管理效期: 'expiry_managed',
  安全线: 'safety_qty',
  安全库存: 'safety_qty',
  手工安全线: 'safety_qty',
}

// 各导入类型专属字段集(下拉按类型过滤, 避免订单页出现库存/出入库无关字段)
export const ORDER_FIELDS = [
  { t: 'order_no', l: 'order_no', tp: 'string' },
  { t: 'source_order_id', l: 'source_order_id', tp: 'string' },
  { t: 'store', l: 'store', tp: 'string' },
  { t: 'warehouse', l: 'warehouse', tp: 'string' },
  { t: 'sku', l: 'sku', tp: 'string' },
  { t: 'barcode', l: 'barcode', tp: 'string' },
  { t: 'product_name', l: 'product_name', tp: 'string' },
  { t: 'quantity', l: 'quantity', tp: 'number' },
  { t: 'unit_price', l: 'unit_price', tp: 'number' },
  { t: 'total_amount', l: 'total_amount', tp: 'number' },
  { t: 'discount_amount', l: 'discount_amount', tp: 'number' },
  { t: 'freight_amount', l: 'freight_amount', tp: 'number' },
  { t: 'subsidy_amount', l: 'subsidy_amount', tp: 'number' },
  { t: 'tax_amount', l: 'tax_amount', tp: 'number' },
  { t: 'actual_amount', l: 'actual_amount', tp: 'number' },
  { t: 'order_status', l: 'order_status', tp: 'string' },
  { t: 'ordered_at', l: 'ordered_at', tp: 'date' },
  { t: 'paid_at', l: 'paid_at', tp: 'date' },
  { t: 'shipped_at', l: 'shipped_at', tp: 'date' },
  { t: 'platform', l: 'platform', tp: 'string' },
  { t: 'channel', l: 'channel', tp: 'string' },
  { t: 'data_source', l: 'data_source', tp: 'string' },
  { t: 'supplier', l: 'supplier', tp: 'string' },
  { t: 'sender', l: 'sender', tp: 'string' },
  { t: 'sender_phone', l: 'sender_phone', tp: 'string' },
  { t: 'remark', l: 'remark', tp: 'string' },
]
export const INBOUND_FIELDS = [
  { t: 'sku', l: 'sku', tp: 'string' },
  { t: 'barcode', l: 'barcode', tp: 'string' },
  { t: 'product_name', l: 'product_name', tp: 'string' },
  { t: 'brand', l: 'brand', tp: 'string' },
  { t: 'store', l: 'store', tp: 'string' },
  { t: 'category', l: 'category', tp: 'string' },
  { t: 'quantity', l: 'quantity', tp: 'number' },
  { t: 'supplier', l: 'supplier', tp: 'string' },
  { t: 'inbound_date', l: 'inbound_date', tp: 'date' },
  { t: 'channel', l: 'channel', tp: 'string' },
  { t: 'platform', l: 'platform', tp: 'string' },
  { t: 'warehouse', l: 'warehouse', tp: 'string' },
  { t: 'warehouse_type', l: 'warehouse_type', tp: 'string' },
  { t: 'prod_date', l: 'prod_date', tp: 'date' },
  { t: 'exp_date', l: 'exp_date', tp: 'date' },
  { t: 'price', l: 'price', tp: 'number' },
  { t: 'box_qty', l: 'box_qty', tp: 'number' },
  { t: 'unit', l: 'unit', tp: 'string' },
  { t: 'weight', l: 'weight', tp: 'number' },
  { t: 'volume', l: 'volume', tp: 'number' },
  { t: 'status', l: 'status', tp: 'string' },
  { t: 'remark', l: 'remark', tp: 'string' },
]
export const OUTBOUND_FIELDS = [
  { t: 'sku', l: 'sku', tp: 'string' },
  { t: 'barcode', l: 'barcode', tp: 'string' },
  { t: 'product_name', l: 'product_name', tp: 'string' },
  { t: 'brand', l: 'brand', tp: 'string' },
  { t: 'store', l: 'store', tp: 'string' },
  { t: 'category', l: 'category', tp: 'string' },
  { t: 'quantity', l: 'quantity', tp: 'number' },
  { t: 'target_warehouse', l: 'target_warehouse', tp: 'string' },
  { t: 'outbound_date', l: 'outbound_date', tp: 'date' },
  { t: 'channel', l: 'channel', tp: 'string' },
  { t: 'platform', l: 'platform', tp: 'string' },
  { t: 'warehouse', l: 'warehouse', tp: 'string' },
  { t: 'prod_date', l: 'prod_date', tp: 'date' },
  { t: 'exp_date', l: 'exp_date', tp: 'date' },
  { t: 'price', l: 'price', tp: 'number' },
  { t: 'box_qty', l: 'box_qty', tp: 'number' },
  { t: 'unit', l: 'unit', tp: 'string' },
  { t: 'weight', l: 'weight', tp: 'number' },
  { t: 'volume', l: 'volume', tp: 'number' },
  { t: 'status', l: 'status', tp: 'string' },
  { t: 'remark', l: 'remark', tp: 'string' },
]
export const SUPPLIER_FIELDS = [
  { t: 'supplier_code', l: 'supplier_code', tp: 'string' },
  { t: 'supplier_name', l: 'supplier_name', tp: 'string' },
  { t: 'contact_person', l: 'contact_person', tp: 'string' },
  { t: 'contact_phone', l: 'contact_phone', tp: 'string' },
  { t: 'score', l: 'score', tp: 'number' },
  { t: 'status', l: 'status', tp: 'string' },
  { t: 'channel', l: 'channel', tp: 'string' },
  { t: 'brand', l: 'brand', tp: 'string' },
]
// 2026-10-16 GMV 回款(资金流水——平台账单/对账单——payout 到账时间归属)
export const GMV_FLOW_FIELDS = [
  { t: 'platform', l: 'platform', tp: 'string' },
  { t: 'shop', l: 'shop', tp: 'string' },
  { t: 'flow_no', l: 'flow_no', tp: 'string' },
  { t: 'related_no', l: 'related_no', tp: 'string' },
  { t: 'arrived_time', l: 'arrived_time', tp: 'string' },
  { t: 'amount', l: 'amount', tp: 'number' },
  { t: 'flow_type', l: 'flow_type', tp: 'string' },
  { t: 'settled_amount', l: 'settled_amount', tp: 'number' },
  { t: 'data_source', l: 'data_source', tp: 'string' },
]
// 2026-10-27 单一字段源(导出供模板弹窗): 内置预设映射 + 下载模板表头均由此派生——
// 新列只需加进对应 X_FIELDS, 预设/下载模板自动同步(零漂移)
export const TARGET_FIELDS = {
  order: ORDER_FIELDS,
  inventory: INV_FIELDS,
  platform_inv: INV_FIELDS,
  inventory_b: INV_FIELDS,
  product: PROD_FIELDS,
  supplier: SUPPLIER_FIELDS,
  inbound: INBOUND_FIELDS,
  outbound: OUTBOUND_FIELDS,
  gmv_flow: GMV_FLOW_FIELDS,
}
// 预设映射(内置): label→target 全字段(与下载模板表头同源)
export const presetMapping = (tt: string): Record<string, string> => {
  const fields = (TARGET_FIELDS as Record<string, FieldDef[]>)[tt] || []
  const m: Record<string, string> = {}
  for (const f of fields) m[f.l] = f.t
  return m
}

// 2026-10-27 模板必选字段(按业务导入链: 去重键 + 汇总必需):
// 订单=order_no|sku(+69码)三键去重, quantity 求和, ordered_at 归期;
// 库存=sku|warehouse 唯一键 + available_qty; 商品=sku+名称; 供应商=编码+名称;
// 入库/出库=sku+数量+日期; GMV回款=platform+flow_no 去重键(缺失整批跳过)+amount
export const PRESET_REQUIRED: Record<string, string[]> = {
  // warehouse 加入必填: 写入侧本就硬拦(传统补货按仓库核算日销), 此前定义漏了 → 两处口径不一
  order: ['order_no', 'sku', 'quantity', 'ordered_at', 'warehouse'],
  // own: 可用/期初二选一(后端兼容 available_qty / beginning_stock), 故不强制
  inventory: ['sku', 'warehouse'],
  platform_inv: ['sku', 'warehouse', 'available_qty'],
  inventory_b: ['sku', 'warehouse', 'available_qty'],
  // 2026-11-01 效期管理标记必填(缺失则出入库无法判断扣减口径; 拦截在前端, 后端只写入)
  product: ['sku', 'product_name', 'expiry_managed'],
  supplier: ['supplier_code', 'supplier_name'],
  // 2026-10-29 仓库必选(为多自有仓准备); 效期(prod_date/exp_date)可选——部分品类不做效期管理
  inbound: ['sku', 'quantity', 'inbound_date', 'warehouse', 'warehouse_type'],
  outbound: ['sku', 'quantity', 'outbound_date', 'warehouse', 'warehouse_type'],
  gmv_flow: ['platform', 'flow_no', 'amount', 'arrived_time'],
}
// 示例行(仅必选列给样例, 可选列留空)——下载模板第二行
export const PRESET_EXAMPLE: Record<string, Record<string, string>> = {
  order: {
    order_no: 'JD-20261022-0001',
    sku: 'SKU-0001-J',
    quantity: '2',
    ordered_at: '2026-10-22 10:00:00',
  },
  inventory: { sku: 'SKU-0001-J', warehouse: '华东C仓', available_qty: '100' },
  platform_inv: { sku: 'SKU-0001-J', warehouse: '京东仓', available_qty: '100' },
  inventory_b: { sku: 'SKU-0001-J', warehouse: 'B仓', available_qty: '100' },
  product: { sku: 'SKU-0001-J', product_name: '示例商品', expiry_managed: '是' },
  supplier: { supplier_code: 'SUP-001', supplier_name: '示例供应商' },
  inbound: { sku: 'SKU-0001-J', quantity: '50', inbound_date: '2026-10-22' },
  outbound: { sku: 'SKU-0001-J', quantity: '10', outbound_date: '2026-10-22' },
  gmv_flow: {
    platform: '京东',
    flow_no: 'FLOW-20261022-001',
    amount: '99.00',
    arrived_time: '2026-10-22 10:00:00',
  },
}
export const presetExample = (tt: string): Record<string, string> => PRESET_EXAMPLE[tt] || {}
export const presetRequired = (tt: string): string[] => PRESET_REQUIRED[tt] || []
// 2026-11-01 必填列通用检查: PRESET_REQUIRED 此前只被模板下载消费, 导入流程零消费 ——
// 拦截散落在 doExecute 的 4 个专项检查里, 用户没点"写入"就永远看不到提示(实测反馈:
// 商品未映射「是否做效期管理」列, 映射页/预览页全程无提示)。preview 入口先 toast 预警
// (可继续预览数据), 预览页常驻警示条, 写入时硬拦; 专项检查保留(带业务解释的文案优先)。
// 2027-01-01 映射联动(用户定版): 出入库文件含效期管理 SKU 时, 批次信息列
// (到期日 exp_date, 批次身份键)动态进必填, 认现有必填映射拦截机制;
// 无效期 SKU 维持可选。extra 由清洗页选文件后回查商品标记算出。
export const EXPIRY_BATCH_REQUIRED = ['exp_date']
export const missingRequired = (
  tt: string,
  mp: Record<string, ColMapItem>,
  extra: string[] = [],
): string[] => {
  const fields = (TARGET_FIELDS as Record<string, FieldDef[]>)[tt] || []
  const miss: string[] = []
  for (const t of [...(PRESET_REQUIRED[tt] || []), ...extra]) {
    const ok = Object.values(mp || {}).some(m => m && (m.target === t || m.t === t))
    if (!ok) miss.push((fields.find(f => f.t === t) || ({} as FieldDef)).l || t)
  }
  return miss
}
// 导入类型的中文名词条(下载文件名/预设标题)。存的是**词条键**, 渲染走 docTypeLabel()
export const DOC_TYPE_NAMES: Record<string, string> = {
  order: 'cl.dt_order',
  inventory: 'cl.dt_inventory',
  platform_inv: 'cl.dt_platform_inv',
  inventory_b: 'cl.dt_inventory_b',
  product: 'cl.dt_product',
  supplier: 'cl.dt_supplier',
  inbound: 'cl.dt_inbound',
  outbound: 'cl.dt_outbound',
  gmv_flow: 'cl.dt_gmv_flow',
}
/** 导入类型的中文名词(未知类型原样返回 code) */
export const docTypeLabel = (tt: string) => (DOC_TYPE_NAMES[tt] ? t(DOC_TYPE_NAMES[tt]) : tt)
export const TARGET_TARGETS = {}
for (const _k in TARGET_FIELDS) TARGET_TARGETS[_k] = TARGET_FIELDS[_k].map(f => f.t)

// 归一化别名扩展(列名兼容: 英文/变体/去空格符号; 供自动识别第二个匹配层)
export const _nk = s =>
  String(s || '')
    .toLowerCase()
    .replace(/[\s_\-/（）()【】·]/g, '')
export const ALIAS_EXT = {
  订单号: 'order_no',
  订单编号: 'order_no',
  采购单号: 'order_no',
  订单id: 'order_no',
  单号: 'order_no',
  单据编号: 'order_no',
  orderno: 'order_no',
  orderid: 'order_no',
  order_no: 'order_no',
  商品编号: 'sku',
  货号: 'sku',
  商品编码: 'sku',
  sku: 'sku',
  itemid: 'sku',
  item_id: 'sku',
  客服sku: 'sku',
  商品名称: 'product_name',
  产品名称: 'product_name',
  名称: 'product_name',
  品名: 'product_name',
  productname: 'product_name',
  itemname: 'product_name',
  product_name: 'product_name',
  货品名称: 'product_name',
  // 2026-11-01 补: 归一化后的条码写法(_nk 会去掉空格/下划线/连字符)
  '69码': 'barcode',
  '69': 'barcode',
  条码: 'barcode',
  条形码: 'barcode',
  商品条码: 'barcode',
  国际条码: 'barcode',
  barcode: 'barcode',
  barcodeno: 'barcode',
  ean: 'barcode',
  ean13: 'barcode',
  ean码: 'barcode',
  upc: 'barcode',
  数量: 'quantity',
  采购数量: 'quantity',
  订货数量: 'quantity',
  件数: 'quantity',
  qty: 'quantity',
  quantity: 'quantity',
  订购数量: 'quantity',
  单价: 'unit_price',
  价格: 'unit_price',
  采购价格: 'unit_price',
  unitprice: 'unit_price',
  price: 'unit_price',
  金额: 'total_amount',
  总金额: 'total_amount',
  采购金额: 'total_amount',
  实收金额: 'total_amount',
  总额: 'total_amount',
  订单金额: 'total_amount',
  totalamount: 'total_amount',
  amount: 'total_amount',
  total: 'total_amount',
  店铺: 'store',
  店铺名: 'store',
  门店: 'store',
  store: 'store',
  店铺名称: 'store',
  仓库: 'warehouse',
  京东仓库: 'warehouse',
  发货仓: 'warehouse',
  发货仓库: 'warehouse',
  所属仓库: 'warehouse',
  warehouse: 'warehouse',
  仓库名称: 'warehouse',
  状态: 'order_status',
  订单状态: 'order_status',
  orderstatus: 'order_status',
  order_status: 'order_status',
  status: 'order_status',
  交易状态: 'order_status',
  日期: 'ordered_at',
  订购时间: 'ordered_at',
  下单时间: 'ordered_at',
  订单日期: 'ordered_at',
  下单日期: 'ordered_at',
  订购日期: 'ordered_at',
  下单时间time: 'ordered_at',
  date: 'ordered_at',
  orderdate: 'ordered_at',
  orderedat: 'ordered_at',
  供应商: 'supplier',
  supplier: 'supplier',
  供应商名称: 'supplier_name',
  供应商编码: 'supplier_code',
  供应商编号: 'supplier_code',
  联系人: 'contact_person',
  联系电话: 'contact_phone',
  评分: 'score',
  备注: 'remark',
  remark: 'remark',
  平台: 'platform',
  platform: 'platform',
  订单来源: 'platform',
  生产日期: 'prod_date',
  生产日: 'prod_date',
  proddate: 'prod_date',
  生产年月: 'prod_date',
  到期日期: 'exp_date',
  到期日: 'exp_date',
  失效日期: 'exp_date',
  有效期至: 'exp_date',
  expdate: 'exp_date',
  保质期至: 'exp_date',
  入库日期: 'paid_at',
  入库时间: 'paid_at',
  支付时间: 'paid_at',
  paidat: 'paid_at',
  实际入库日期: 'paid_at',
  出库日期: 'outbound_date',
  outdate: 'outbound_date',
  出库时间: 'outbound_date',
  品牌: 'brand',
  brand: 'brand',
  分类: 'category',
  商品分类: 'category',
  category: 'category',
  品类: 'category',
}

/** 表头后缀(必)/(选)/(req.)/(opt.)剥离: 模板表头带后缀, 别名认裸名 */
export const stripReqSuffix = (name: string) =>
  String(name || '')
    .replace(/\s*[（(](\u5fc5|\u9009|req\.?|opt\.?)[）)]\s*$/i, '')
    .trim()

/**
 * 列名 → 目标字段(类型感知): 先认当前导入类型字段集的中英标签(fieldLabelIn 同源,
 * 含安全线 Safety stock), 同名标签(金额/单价/店铺/状态/备注/入库日期)按类型消歧;
 * 再认全局 ALIAS/ALIAS_EXT, 命中不在本类型字段集则不采纳。
 */
export function resolveAlias(tt: string, name: string): string {
  const bare = stripReqSuffix(name)
  const fields = (TARGET_FIELDS as Record<string, FieldDef[]>)[tt] || []
  for (const f of fields) {
    if (f.t === bare || FLD_ZH[f.t] === bare || FLD_EN[f.t] === bare) return f.t
  }
  const nk = _nk(bare)
  for (const f of fields) {
    if (_nk(f.t) === nk || _nk(FLD_ZH[f.t] || '') === nk || _nk(FLD_EN[f.t] || '') === nk)
      return f.t
  }
  const g = ALIAS[bare] || ALIAS_EXT[nk]
  if (g && (!fields.length || fields.some(f => f.t === g))) return g
  return ''
}
