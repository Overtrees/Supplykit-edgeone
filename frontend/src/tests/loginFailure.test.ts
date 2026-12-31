import { describe, expect, it } from 'vitest'
import { classifyLoginFailure } from '../pages/LoginPage'

describe('classifyLoginFailure 登录故障分类', () => {
  it('数据库故障: __degraded / error_kind / health degraded 三路同判', () => {
    expect(
      classifyLoginFailure({ ok: false, __degraded: { state: 'db_unavailable' } }, null, false),
    ).toBe('db')
    expect(classifyLoginFailure({ ok: false, error_kind: 'db_unavailable' }, null, false)).toBe(
      'db',
    )
    expect(classifyLoginFailure(null, { status: 'degraded', db: 'error: quota' }, true)).toBe('db')
  })
  it('后端故障: error_kind / health 正常但登录失败', () => {
    expect(classifyLoginFailure({ ok: false, error_kind: 'backend_error' }, null, false)).toBe(
      'backend',
    )
    expect(classifyLoginFailure(null, { status: 'ok', db: 'ok' }, true)).toBe('backend')
  })
  it('后端不可达: 登录与探活都失败', () => {
    expect(classifyLoginFailure(null, null, true)).toBe('network')
  })
  it('凭据错误: ok=false 且无故障标记(负对照不误判故障)', () => {
    expect(classifyLoginFailure({ ok: false, error: '用户名或密码错误' }, null, false)).toBe('cred')
  })
})
