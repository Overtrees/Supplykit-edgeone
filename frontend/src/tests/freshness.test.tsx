import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, renderHook, waitFor, act } from '@testing-library/react'
import { useFreshness, StaleDotInline, FreshPopover } from '../components/Freshness'

/**
 * 2026-12-01 看板胶囊新鲜度圆点不出 —— 根治的守门测试。
 *
 * 根因: App 在登录完成前已挂载, useFreshness 一生只发一次请求, 那一发无 token
 * 必然 401 且被静默吞掉, 登录后又不重发 → 胶囊圆点整会话不出(页内圆点是各页
 * 登录后挂载时各自调的, 所以正常)。修法: 取数时机与登录态对齐 —— 未登录不发,
 * 登录翻 true 时由 effect 依赖变化自动补发。这里锁的就是这个时序机制。
 */
const { getMock } = vi.hoisted(() => ({ getMock: vi.fn() }))
vi.mock('../api/client', () => ({
  api: { get: (...a: unknown[]) => getMock(...a) },
  freshStamp: () => 'test',
}))
vi.mock('../locale', () => ({ t: (k: string) => k }))

describe('useFreshness 取数时机与登录态对齐', () => {
  beforeEach(() => {
    getMock.mockReset()
    getMock.mockResolvedValue({ data: { sources: [], metrics: [], staleLevel: 2 } })
  })

  it('未登录时不发请求, 登录翻 true 后自动补发并拿到数据', async () => {
    const { result, rerender } = renderHook(({ li }: { li: boolean }) => useFreshness('jd', li), {
      initialProps: { li: false },
    })
    expect(getMock).not.toHaveBeenCalled()
    expect(result.current).toBeNull()
    rerender({ li: true })
    await waitFor(() => expect(result.current?.staleLevel).toBe(2))
    expect(getMock).toHaveBeenCalledTimes(1)
  })

  it('已登录挂载只发一次, 同参数重渲染不重发(无请求风暴)', async () => {
    const { result, rerender } = renderHook(({ li }: { li: boolean }) => useFreshness('jd', li), {
      initialProps: { li: true },
    })
    await waitFor(() => expect(result.current?.staleLevel).toBe(2))
    rerender({ li: true })
    expect(getMock).toHaveBeenCalledTimes(1)
  })

  it('不传 loggedIn(各列表页用法)默认发请求, 行为不变', async () => {
    const { result } = renderHook(() => useFreshness('jd'))
    await waitFor(() => expect(result.current?.staleLevel).toBe(2))
    expect(getMock).toHaveBeenCalledTimes(1)
  })

  it('会话内保鲜: 15 分钟间隔自动重查(圆点随数据状态出现/消失)', async () => {
    vi.useFakeTimers()
    try {
      const { result } = renderHook(() => useFreshness('jd', true))
      await act(async () => {})
      expect(result.current?.staleLevel).toBe(2)
      expect(getMock).toHaveBeenCalledTimes(1)
      await act(async () => {
        vi.advanceTimersByTime(15 * 60 * 1000)
      })
      expect(getMock).toHaveBeenCalledTimes(2)
    } finally {
      vi.useRealTimers()
    }
  })

  it('会话内保鲜: 切回前台时重查', async () => {
    Object.defineProperty(document, 'visibilityState', {
      value: 'visible',
      configurable: true,
    })
    const { result } = renderHook(() => useFreshness('jd', true))
    await waitFor(() => expect(result.current?.staleLevel).toBe(2))
    expect(getMock).toHaveBeenCalledTimes(1)
    act(() => {
      document.dispatchEvent(new Event('visibilitychange'))
    })
    await waitFor(() => expect(getMock).toHaveBeenCalledTimes(2))
  })

  it('单次请求失败不锁死: 下个轮询周期重查成功后恢复', async () => {
    vi.useFakeTimers()
    try {
      getMock.mockRejectedValueOnce(new Error('network'))
      const { result } = renderHook(() => useFreshness('jd', true))
      await act(async () => {})
      expect(result.current).toBeNull()
      await act(async () => {
        vi.advanceTimersByTime(15 * 60 * 1000)
      })
      expect(result.current?.staleLevel).toBe(2)
    } finally {
      vi.useRealTimers()
    }
  })
})

describe('StaleDotInline 阈值渲染门(语义不被改坏)', () => {
  it('level>=1 渲染圆点, level=0 不渲染', () => {
    const { container, rerender } = render(<StaleDotInline level={2} days={9} />)
    expect(container.querySelector('span')).not.toBeNull()
    rerender(<StaleDotInline level={0} days={9} />)
    expect(container.querySelector('span')).toBeNull()
  })
})

describe('FreshPopover §15.264 呈现', () => {
  it('关闭是按钮语义, 未导入与未知区分, 依赖来源标注', () => {
    const data = {
      staleLevel: 2,
      metrics: [
        {
          key: 'gmv',
          label: 'GMV',
          days: 4,
          level: 2,
          from: '订单',
          updated_at: '2027-01-02 09:25:00',
          dep_biz_date: '2026-12-29',
          dep_level: 2,
          dep_from: '订单',
        },
      ],
      sources: [
        {
          doc_type: 'inventory',
          label: '库存',
          days: null,
          level: 0,
          last_biz_date: '',
          missing: true,
        },
        {
          doc_type: 'order',
          label: '订单',
          days: 4,
          level: 2,
          import_level: 2,
          biz_level: 2,
          last_biz_date: '2026-12-29',
          import_date: '2026-12-29',
          biz_date: '2026-12-29',
          biz_days: 4,
          content_old: false,
        },
      ],
    }
    const { container } = render(<FreshPopover data={data} onClose={() => {}} />)
    expect(document.body.querySelector('button.fresh-close')).not.toBeNull()
    expect(document.body.textContent).toContain('fr.never_imported')
    expect(document.body.textContent).toContain('fr.no_record')
    expect(document.body.textContent).toContain('fr.dep_until')
    expect(container).toBeTruthy()
  })
})
