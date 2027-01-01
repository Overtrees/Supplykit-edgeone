import React, { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { api, freshStamp } from '../api/client'
import { t } from '../locale'

/**
 * 数据新鲜度(2026-10-29)
 * · StaleDot: 各列表页标题末尾的小圆点(仅超期显示, ≤7天不渲染 → 零布局影响)
 * · FreshPopover: 点击圆点看指标级 + 源级明细(文本过长一律 ellipsis)
 */
export type FreshData = {
  sources: Array<{
    doc_type: string
    label: string
    days: number | null
    level: number
    last_biz_date: string
    last_import_at?: string
  }>
  metrics: Array<{ key: string; label: string; days: number | null; level: number; from: string }>
  staleLevel: number
}

const DOT_COLOR = ['transparent', 'var(--warning)', 'var(--danger)']
const LEVEL_COLOR = ['var(--muted2)', 'var(--warning)', 'var(--danger)']

const fmtDays = (d: number | null): string => {
  if (d === null || d === undefined) return t('fr.unknown')
  if (d <= 0) return t('fr.today')
  return t('fr.days_ago', { n: d })
}

// loggedIn: 取数时机必须与登录态对齐(2026-12-01 根治看板胶囊圆点不出)。
//   App 在登录完成前就已挂载, 而这支 hook 原本一生只发一次请求: 挂载时无 token →
//   /data-freshness 被 401、catch 静默吞掉、data 恒 null; 登录成功不重挂 App、
//   channel 又不变, effect 永不重跑 → 胶囊圆点与明细浮层整会话皆空。各列表页的
//   页内圆点是页面在登录后挂载时各自调的, 时机天然正确, 所以一直正常。
//   现在: 未登录不发(不再把唯一一发浪费在注定 401 的时刻), 登录翻 true 时
//   由依赖变化自动补发。列表页只在登录后存在, 用默认 true, 行为不变。
//   另补会话内保鲜(同日用户确认的业务语义: 圆点达到阈值自动出现、持续到数据
//   导入更新后才消失): 只在挂载查一次的话, 应用开着跨过阈值圆点不会出现、
//   导入更新后圆点也不会自己消失。故切回前台重查 + 15 分钟慢速轮询, 单次
//   请求失败不锁死, 下个触发点自愈 —— 圆点的出现/消失只跟数据状态走。
export function useFreshness(channel?: string, loggedIn: boolean = true) {
  const [data, setData] = useState<FreshData | null>(null)
  useEffect(() => {
    if (!loggedIn) return
    let alive = true
    const load = () => {
      api
        .get<FreshData>(`/api/data-freshness?channel=${channel || 'jd'}&t=${freshStamp()}`, {
          timeout: 20000,
        })
        .then(r => {
          if (alive) setData(r?.data || null)
        })
        .catch(() => {})
    }
    load()
    const onVis = () => {
      if (document.visibilityState === 'visible') load()
    }
    document.addEventListener('visibilitychange', onVis)
    const timer = setInterval(load, 15 * 60 * 1000)
    return () => {
      alive = false
      document.removeEventListener('visibilitychange', onVis)
      clearInterval(timer)
    }
  }, [channel, loggedIn])
  return data
}

/** 标题末尾小圆点: 仅超期时渲染(7px, 不挤布局) */
export function StaleDot({
  level,
  days,
  label,
}: {
  level: number
  days?: number | null
  label?: string
}) {
  if (!level) return null
  return (
    <span
      title={label ? t('fr.data_stale', { label, d: days ?? '?' }) : undefined}
      style={{
        width: 7,
        height: 7,
        borderRadius: '50%',
        background: DOT_COLOR[level],
        display: 'inline-block',
        marginLeft: 5,
        flexShrink: 0,
        verticalAlign: 'middle',
      }}
    />
  )
}

/** 胶囊内左侧圆点(看板): 与「同步中」徽标同位置逻辑, 无条件占位小(有则显示) */
export function StaleDotInline({
  level,
  days,
  onClick,
}: {
  level: number
  days?: number | null
  onClick?: () => void
}) {
  if (!level) return null
  return (
    <span
      onClick={onClick}
      title={t('fr.data_stale_click', { d: days ?? '?' })}
      style={{
        width: 7,
        height: 7,
        borderRadius: '50%',
        background: DOT_COLOR[level],
        display: 'inline-block',
        flexShrink: 0,
        marginRight: 3,
        cursor: 'pointer',
      }}
    />
  )
}

/** 点击圆点后的明细浮层: 指标级 + 源级, 严格 ellipsis 防溢出 */
export function FreshPopover({
  data,
  onClose,
}: {
  data: FreshData | null
  onClose: () => void
  anchorTop?: number
}) {
  // 2026-10-29 改底部弹窗(portal → body): 原 absolute 定位于 header 胶囊内, 被 overflow:hidden 裁断
  if (!data) return null
  return createPortal(
    <>
      {/* 遮罩(项目范式: ConfirmDialog / Dashboard 底部弹窗一致) */}
      <div
        onClick={onClose}
        style={{ position: 'fixed', inset: 0, zIndex: 4000, background: 'transparent' }}
      />
      {/* 面板容器 — 底部居中浮起(非贴底全宽) */}
      <div
        style={{
          position: 'fixed',
          left: 0,
          right: 0,
          bottom: 'calc(env(safe-area-inset-bottom) + 14px)',
          zIndex: 4001,
          display: 'flex',
          justifyContent: 'center',
          padding: '0 14px',
          pointerEvents: 'none',
        }}
      >
        <div
          onClick={e => e.stopPropagation()}
          className="material-regular"
          style={{
            width: '100%',
            maxWidth: 600,
            borderRadius: 'var(--radius-lg)',
            padding: '18px 14px calc(14px + env(safe-area-inset-bottom))',
            boxShadow: 'var(--shadow-sheet)',
            pointerEvents: 'auto',
            maxHeight: '70vh',
            overflowY: 'auto',
          }}
        >
          <div className="fresh-title">
            <span>{t('fr.title')}</span>
            <span className="fresh-close clickable" onClick={onClose}>
              {t('common.close')}
            </span>
          </div>
          <div className="fresh-hint">{t('fr.hint')}</div>

          <div className="fresh-section">{t('fr.section_dash')}</div>
          <div className="fresh-list">
            {(data.metrics || []).map(m => (
              <div key={m.key} className="fresh-row">
                <span className="fresh-label">{m.label}</span>
                <span className="fresh-value" style={{ color: LEVEL_COLOR[m.level] }}>
                  {fmtDays(m.days)}
                  {m.from ? ` · ${m.from}` : ''}
                </span>
              </div>
            ))}
          </div>

          <div className="fresh-section">{t('fr.section_src')}</div>
          <div className="fresh-list">
            {(data.sources || []).map(s2 => (
              <div key={s2.doc_type} className="fresh-row">
                <span className="fresh-label">{s2.label}</span>
                <span className="fresh-value" style={{ color: LEVEL_COLOR[s2.level] }}>
                  {s2.last_biz_date || (s2.last_import_at || '').slice(0, 10) || '—'} ·{' '}
                  {fmtDays(s2.days)}
                </span>
              </div>
            ))}
            {!(data.sources || []).length && <div className="fresh-empty">{t('fr.empty')}</div>}
          </div>
        </div>
      </div>
    </>,
    document.body,
  )
}
