import { describe, expect, it } from 'vitest'
import landingHtml from '../../public/landing.html?raw'
import swJs from '../../public/sw.js?raw'
import appTsx from '../App.tsx?raw'

// 入口单源断言(2026-12-31): 存量用户曾停在旧 pages.dev 前端+旧后端,
// 见旧文案「无法连接到服务器」。landing 指针与 SW 缓存策略锁行为:
// 指针只认生产单源; SW 不预缓存/不缓存 index(版本指针认网络)。
describe('入口单源与 SW 缓存策略', () => {
  it('landing 只指向生产单源, 无旧入口残留', () => {
    expect(landingHtml).toContain('https://supplykit.top')
    expect(landingHtml).not.toContain('pythonanywhere')
    expect(landingHtml).not.toContain('pages.dev')
  })
  it('SW 不预缓存 index 且导航不入缓存(负对照: assets 仍可缓存)', () => {
    expect(swJs).not.toMatch(/PRECACHE = \[[^\]]*'\/'/)
    expect(swJs).toContain("e.request.mode === 'navigate'")
    expect(swJs).toContain('caches.match')
  })
  it('降级胶囊只在登录后显示, 登录页无胶囊(负对照: 登录后仍有)', () => {
    expect(appTsx).not.toContain('degraded && !loggedIn')
    expect(appTsx).toContain('app-degraded-banner')
  })
})
