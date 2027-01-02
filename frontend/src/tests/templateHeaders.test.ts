import { describe, it, expect } from 'vitest'
import { TARGET_FIELDS, presetRequired, resolveAlias } from '../pages/cleansing/fields'
import { fieldLabelIn } from '../pages/cleansing/fieldNames'

/** §15.269 全部导入类型模板表头随语言 census:
 *  每类型 × 每列 × 中英, 表头=fieldLabelIn+(必/选|req/opt), 自动映射须认回原字段。 */
describe('模板表头双语全列 census', () => {
  for (const [tt, fields] of Object.entries(TARGET_FIELDS)) {
    it(tt + ' 中英表头全列自动映射回原字段', () => {
      const req = presetRequired(tt)
      for (const f of fields as { t: string }[]) {
        const zh = fieldLabelIn('zh', f.t) + (req.includes(f.t) ? '(必)' : '(选)')
        const en = fieldLabelIn('en', f.t) + (req.includes(f.t) ? '(req.)' : '(opt.)')
        expect(resolveAlias(tt, zh), tt + ' zh ' + zh).toBe(f.t)
        expect(resolveAlias(tt, en), tt + ' en ' + en).toBe(f.t)
        expect(resolveAlias(tt, fieldLabelIn('zh', f.t))).toBe(f.t)
        expect(resolveAlias(tt, fieldLabelIn('en', f.t))).toBe(f.t)
        expect(resolveAlias(tt, f.t)).toBe(f.t)
      }
    })
  }
  it('安全线双语别名', () => {
    for (const tt of ['inventory', 'platform_inv', 'inventory_b']) {
      expect(resolveAlias(tt, '安全线(选)')).toBe('safety_qty')
      expect(resolveAlias(tt, 'Safety stock(opt.)')).toBe('safety_qty')
      expect(resolveAlias(tt, '安全库存')).toBe('safety_qty')
    }
  })
})
