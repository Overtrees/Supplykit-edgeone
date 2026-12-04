/**
 * 枚举值的展示文案: 仓库类型 / 订单状态 / 效期档位。
 *
 * 共同点: **取值是后端契约(中文或英文码), 不能改**; 要本地化的是"显示"这一层。
 * 所以这里只做 值 → i18n 键 的映射, 页面不再写 `es === 'ok' ? '✓ 正常' : ...` 这类三元。
 */
import { t } from '../locale'

/** 仓库类型(own/platform/platform_b): 与后端 warehouse_type 取值一致 */
export function whTypeLabel(wt: string): string {
  if (wt === 'own') return t('inv.own')
  if (wt === 'platform') return t('inv.platform')
  if (wt === 'platform_b') return t('inv.warehouse_b')
  return wt || ''
}

/**
 * 订单状态: 库里存中文(导入文件原样), 不做数据迁移 —— 只把 5 个已知值映射到词条,
 * 未知值原样显示(用户数据不动)。
 */
const ORDER_STATUS_KEYS: Record<string, string> = {
  已完成: 'oms.st.done',
  待发货: 'oms.st.to_ship',
  已发货: 'oms.st.shipped',
  待确认: 'oms.st.to_confirm',
  申请退款: 'oms.st.refund',
}

export function orderStatusLabel(v: string): string {
  if (!v) return t('common.all')
  const k = ORDER_STATUS_KEYS[v]
  return k ? t(k) : v
}

/**
 * 订单阶段分布的桶名(后端 dashboard funnel 的 name 是状态原值 + "总订单")。
 * 与 orderStatusLabel 同源映射, 未知值原样显示。
 */
export function orderStageLabel(v: string): string {
  if (v === '总订单') return t('dash.funnel_total')
  return orderStatusLabel(v)
}

/** 订单状态 pill 配色: 库里存的是导入原样中文, 按关键词判档; 未知值给 warning */
export function orderStatusTone(status: string): 'success' | 'danger' | 'info' | 'warning' {
  const s = status || ''
  if (s.includes('完成') || s.includes('签收') || s.includes('收货')) return 'success'
  if (s.includes('退款') || s.includes('取消') || s.includes('退货') || s.includes('售后'))
    return 'danger'
  if (s.includes('发货') || s.includes('出库')) return 'info'
  return 'warning'
}

/** 效期档位码白名单 —— 后端只可能有这四种; 未登记值渲染 '-' 而不是裸键名 */
const EXP_STATUS_CODES = new Set(['ok', 'warn', 'over', 'expired'])

/**
 * 效期档位(批次/行级): 后端给 ok / warn / over / expired 四种码。
 * 带符号的写法只在表格里用(密度高), 语义与文字一致, 便于扫读。
 * 2026-12-04: 旧码 'no' 退役 —— 它本义是「已消耗 ≥1/3」却被文案映射成「无批次」,
 *   有批次的行也显示无批次。档位与超1/3标记自此两层分离(§15.245):
 *   档位只管总效期总体判断(over = 已消耗超 2/3), 超1/3 走独立字段 batch_over_third。
 */
export function expiryStatusLabel(code: string, withIcon = true): string {
  // 2026-11-06: 原来先选字面量 key 再 `t(key + '_icon')`, 审计脚本只认前缀拼接,
  //   于是 3 条 `inv.exp.*_icon` 被算成死键。改成直接前缀拼接(审计可识别), 但保留
  //   白名单兜底 —— 后端若返回未登记的档位码, 仍返回 '-' 而不是渲染出裸键名。
  if (!EXP_STATUS_CODES.has(code)) return '-'
  return withIcon ? t('inv.exp.' + code + '_icon') : t('inv.exp.' + code)
}

/** 效期档位的颜色变量(与文案同源, 避免两处各写一套 if) */
export function expiryStatusColor(code: string): string {
  return code === 'ok'
    ? 'var(--success)'
    : code === 'warn'
      ? 'var(--warning)'
      : code === 'over'
        ? 'var(--danger)'
        : code === 'expired'
          ? 'var(--accent-purple)'
          : 'var(--muted2)'
}

/**
 * 效期动作建议: 库存表备注列的第二段。二维判定(档位 × 超1/3标记):
 * 档位先行(过期报废、超2/3 清仓), 未到这两档但已超1/3 的, 业务含义是
 * 「不可送仓」—— 走线下/内购/临期渠道处理, 与笼统清仓区分(2026-12-04 定案)。
 */
export function expiryActionLabel(code: string, pct: number, overThird = ''): string {
  if (code === 'expired') return t('inv.act.scrap')
  if (code === 'over') return t('inv.act.clear')
  if (overThird === 'over' && (code === 'ok' || code === 'warn')) return t('inv.act.no_intake')
  if (code === 'warn') return t('inv.act.promo')
  if (code === 'ok') return pct > 30 ? t('inv.act.slow') : t('inv.act.normal')
  return ''
}
