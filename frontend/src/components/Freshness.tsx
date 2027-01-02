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
    import_date?: string
    biz_date?: string
    biz_days?: number | null
    import_level?: number
    biz_level?: number
    derived?: boolean
    missing?: boolean
    flow_date?: string
    calibration_at?: string
    calibration_period?: string
    ledger_period?: string
    begin_date?: string
  }>
  metrics: Array<{
    key: string
    label: string
    days: number | null
    level: number
    from: string
    updated_at?: string
    dep_biz_date?: string
    dep_level?: number
    dep_from?: string
  }>
  staleLevel: number
  scopes?: Record<string, { level: number; culprit: string; days: number | null; extra: number }>
}

/** 作用域圆点(§15.267): 页眉/页内按依赖分工, 旧后端无 scopes 时回退 staleLevel */
export function staleScope(data: FreshData | null, scope: string) {
  const sc = data?.scopes?.[scope]
  if (sc) return sc
  return { level: data?.staleLevel || 0, culprit: '', days: null, extra: 0 }
}

const DOT_COLOR = ['transparent', 'var(--warning)', 'var(--danger)']
const LEVEL_COLOR = ['var(--muted2)', 'var(--warning)', 'var(--danger)']

const fmtDays = (d: number | null): string => {
  if (d === null || d === undefined) return t('fr.unknown')
  if (d <= 0) return t('fr.today')
  if (d === 1) return t('fr.yesterday')
  return t('fr.days_ago', { n: d })
}

// 指标实际更新时间: 今天显时刻, 跨日显日期+自然日差
const fmtUpdated = (at?: string): string => {
  if (!at) return t('fr.unknown')
  const d = at.slice(0, 10)
  const today = new Date()
  const pad = (n: number) => String(n).padStart(2, '0')
  const todayStr = `${today.getFullYear()}-${pad(today.getMonth() + 1)}-${pad(today.getDate())}`
  if (d === todayStr) return t('fr.updated_today', { time: at.slice(11, 16) })
  const diff = Math.round(
    (new Date(todayStr + 'T00:00:00').getTime() - new Date(d + 'T00:00:00').getTime()) / 86400000,
  )
  return `${d} · ${fmtDays(Math.max(diff, 0))}`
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
  extra,
}: {
  level: number
  days?: number | null
  label?: string
  extra?: number
}) {
  if (!level) return null
  const hint = label
    ? extra
      ? t('fr.data_stale_more', { label, d: days ?? '?', n: extra })
      : t('fr.data_stale', { label, d: days ?? '?' })
    : undefined
  return (
    <span
      title={hint}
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
  label,
  extra,
  onClick,
}: {
  level: number
  days?: number | null
  label?: string
  extra?: number
  onClick?: () => void
}) {
  if (!level) return null
  return (
    <span
      onClick={onClick}
      title={
        label
          ? extra
            ? t('fr.data_stale_more_click', { label, d: days ?? '?', n: extra })
            : t('fr.data_stale_click2', { label, d: days ?? '?' })
          : t('fr.data_stale_click', { d: days ?? '?' })
      }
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
        style={{ position: 'fixed', inset: 0, zIndex: 9998, background: 'transparent' }}
      />
      {/* 面板容器 — 底部居中浮起(非贴底全宽) */}
      <div
        style={{
          position: 'fixed',
          left: 0,
          right: 0,
          bottom: 'calc(env(safe-area-inset-bottom) + 14px)',
          zIndex: 9999,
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
            // 安全区只算一次: 容器 bottom 已含 safe-area, 内层不再叠加(§15.264)
            padding: '18px 14px 14px',
            boxShadow: 'var(--shadow-sheet)',
            pointerEvents: 'auto',
            maxHeight: '70vh',
            overflowY: 'auto',
          }}
        >
          <div className="fresh-title">
            <span>{t('fr.title')}</span>
            <button
              type="button"
              className="fresh-close clickable"
              onClick={onClose}
              aria-label={t('common.close')}
            >
              {t('common.close')}
            </button>
          </div>
          <div className="fresh-hint">{t('fr.hint')}</div>

          <div className="fresh-section">{t('fr.section_dash')}</div>
          <div className="fresh-list">
            {(data.metrics || []).map(m => (
              <div key={m.key} className="fresh-row">
                <span className="fresh-label">{m.label}</span>
                {/* 更新时间恒灰, 只给依赖截至着色: 红的是依赖旧, 不是更新旧 */}
                <span className="fresh-value" title={fmtUpdated(m.updated_at)}>
                  <span className="fresh-main" style={{ color: LEVEL_COLOR[0] }}>
                    {fmtUpdated(m.updated_at)}
                  </span>
                  {m.dep_biz_date ? (
                    <span
                      className="fresh-sub"
                      style={{ color: LEVEL_COLOR[m.dep_level ?? m.level] }}
                    >
                      {t('fr.dep_until', {
                        from: m.dep_from || m.from,
                        date: m.dep_biz_date.slice(5),
                      })}
                    </span>
                  ) : null}
                </span>
              </div>
            ))}
          </div>

          <div className="fresh-section">{t('fr.section_src')}</div>
          <div className="fresh-list">
            {(data.sources || []).map(s2 => (
              <div key={s2.doc_type} className="fresh-row">
                <span className="fresh-label">{s2.label}</span>
                <span
                  className="fresh-value"
                  title={`${s2.import_date || s2.biz_date || '—'} · ${fmtDays(s2.days)}`}
                >
                  <span
                    className="fresh-main"
                    style={{ color: LEVEL_COLOR[s2.import_level ?? s2.level] }}
                  >
                    {s2.missing
                      ? `— · ${t('fr.never_imported')}`
                      : s2.doc_type === 'inventory'
                        ? `${s2.flow_date || '—'} · ${fmtDays(s2.days)}`
                        : `${s2.import_date || s2.biz_date || s2.last_biz_date || '—'} · ${fmtDays(s2.days)}`}
                  </span>
                  {s2.missing ? (
                    <span className="fresh-sub">{t('fr.no_record')}</span>
                  ) : s2.doc_type === 'inventory' ? (
                    <span className="fresh-sub">
                      {s2.calibration_at
                        ? t('fr.calibration', { date: s2.calibration_at.slice(0, 10) })
                        : t('fr.carryover', { period: s2.ledger_period || '—' })}
                    </span>
                  ) : s2.biz_date && s2.biz_days != null && s2.biz_date !== s2.import_date ? (
                    <span className="fresh-sub" style={{ color: LEVEL_COLOR[s2.biz_level ?? 0] }}>
                      {t('fr.data_until', { date: s2.biz_date })}
                    </span>
                  ) : null}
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
