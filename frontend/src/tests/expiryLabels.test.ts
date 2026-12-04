import { describe, it, expect, beforeEach, afterEach } from 'vitest'
import { setLocale, t, zh, en } from '../locale'
import { expiryStatusLabel, expiryStatusColor, expiryActionLabel } from '../components/statusLabels'

/**
 * 2026-12-04 效期两层分离(§15.245)的守门测试。
 *
 * 病灶: 档位码 'no' 本义是「已消耗 ≥1/3」, 却被文案映射成「无批次」—— 有批次、
 * 有百分比的行也显示无批次; 且档位与超1/3标记共用一码, 备注动作只看档位,
 * 看不出「已超1/3 = 不可送仓」。修法: 档位换码 over(超2/3), 超1/3 独立成
 * batch_over_third 字段, 动作建议改二维(档位 × 超1/3)。这里锁文案映射与组合。
 */
describe('效期档位文案(两层分离后)', () => {
  beforeEach(() => setLocale('zh'))
  afterEach(() => setLocale('zh'))

  it('四档映射: ok 正常 / warn 临近 / over 超2/3 / expired 过期', () => {
    expect(expiryStatusLabel('ok')).toBe('✓ 正常')
    expect(expiryStatusLabel('warn')).toBe('⚠️ 临近')
    expect(expiryStatusLabel('over')).toBe('✗ 超2/3')
    expect(expiryStatusLabel('expired')).toBe('✗ 过期')
    expect(expiryStatusLabel('over', false)).toBe('超2/3')
  })

  it('退役码 no 不再映射到任何文案(负对照: 不得回潮成「无批次」)', () => {
    expect(expiryStatusLabel('no')).toBe('-')
    expect(expiryStatusLabel('no', false)).toBe('-')
    for (const code of ['ok', 'warn', 'over', 'expired']) {
      expect(expiryStatusLabel(code)).not.toContain('无批次')
      expect(expiryStatusLabel(code, false)).not.toContain('无批次')
    }
  })

  it('字典层: inv.exp.no / inv.exp.no_icon 双语已删, inv.exp.over 双语在位', () => {
    for (const dict of [zh, en]) {
      expect(dict['inv.exp.no']).toBeUndefined()
      expect(dict['inv.exp.no_icon']).toBeUndefined()
      expect(dict['inv.exp.over']).toBeTruthy()
      expect(dict['inv.exp.over_icon']).toBeTruthy()
      expect(dict['inv.exp.ot_no']).toBeTruthy()
      expect(dict['inv.act.no_intake']).toBeTruthy()
    }
    expect(zh['inv.exp.over']).toBe('超2/3')
    expect(en['inv.exp.over']).toBe('Over 2/3')
    expect(Object.values(zh).join(' ')).not.toContain('无批次')
    expect(Object.values(en).join(' ')).not.toContain('No batch')
  })

  it('over 档配色与 danger 同级', () => {
    expect(expiryStatusColor('over')).toBe('var(--danger)')
    expect(expiryStatusColor('ok')).toBe('var(--success)')
  })

  it('英文映射: over → Over 2/3', () => {
    setLocale('en')
    expect(expiryStatusLabel('over')).toBe('✗ Over 2/3')
    expect(expiryStatusLabel('over', false)).toBe('Over 2/3')
  })
})

describe('备注动作建议(档位 × 超1/3 二维)', () => {
  beforeEach(() => setLocale('zh'))
  afterEach(() => setLocale('zh'))

  it('34% 正常·现已超1/3 → 不可送仓(本批根治的目标行)', () => {
    expect(expiryActionLabel('ok', 34, 'over')).toBe('不可送仓，转线下/内购/临期渠道处理')
  })

  it('临近档 + 已超1/3 → 同样先走不可送仓(送仓口径优先于促销)', () => {
    expect(expiryActionLabel('warn', 50, 'over')).toBe('不可送仓，转线下/内购/临期渠道处理')
  })

  it('超2/3 档即使已超1/3 也走清仓(档位先行)', () => {
    expect(expiryActionLabel('over', 70, 'over')).toBe('尽快清仓/退供')
    expect(expiryActionLabel('over', 70, '')).toBe('尽快清仓/退供')
  })

  it('其余组合保持原口径: 过期报废 / 临近促销 / 正常按动销分档', () => {
    expect(expiryActionLabel('expired', 100, '')).toBe('报废/退供应商')
    expect(expiryActionLabel('warn', 50, '')).toBe('促销去库/调拨')
    expect(expiryActionLabel('warn', 50, 'near')).toBe('促销去库/调拨')
    expect(expiryActionLabel('ok', 20, '')).toBe('正常销售')
    expect(expiryActionLabel('ok', 34, '')).toBe('动销放缓，促动销')
    expect(expiryActionLabel('', 0, '')).toBe('')
  })

  it('备注整串组合: {pct}% {档位}{·现已超1/3} → {动作}', () => {
    const note =
      34 +
      '% ' +
      expiryStatusLabel('ok', false) +
      t('inv.exp.ot_suffix') +
      ' → ' +
      expiryActionLabel('ok', 34, 'over')
    expect(note).toBe('34% 正常·现已超1/3 → 不可送仓，转线下/内购/临期渠道处理')
  })

  it('后缀文案: 加「现」字强调当前状态(仅备注后缀, 超1/3列文案不动)', () => {
    expect(zh['inv.exp.ot_suffix']).toBe('·现已超1/3')
    expect(en['inv.exp.ot_suffix']).toBe('·Now over 1/3')
    expect(zh['inv.exp.over_third_icon']).toBe('✗ 已超1/3')
    expect(en['inv.exp.over_third_icon']).toBe('✗ Over 1/3')
  })
})
