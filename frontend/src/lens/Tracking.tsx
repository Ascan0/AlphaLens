import { useContext, useEffect, useState } from 'react'
import { Bell, Pause, Play, RefreshCw, Sparkles } from 'lucide-react'
import { WorkActions } from './Stock'
import { call, type Version } from './types'
import { Help } from './Explain'
import './tracking.css'

type Entry = { code: string; name?: string; reason?: string; score: number }
export type Tracker = {
  version: string
  enabled: boolean
  revision: string
  error: string
  summary: string
  history: string[]
  result: {
    top: Entry[]
    incoming?: Entry[]
    exits?: Entry[]
    pending?: Entry[]
    snapshot: string
    day: string
    coverage?: number
    total?: number
  }
}

export function useTracking(tab: number, id?: string) {
  const [rows, set] = useState<Tracker[]>([])
  const [error, fail] = useState('')
  const [refresh, reload] = useState(0)
  useEffect(() => {
    let live = true
    async function read() {
      try {
        const data = await call<Tracker[]>('tracking')
        if (live) {
          set(data)
          fail('')
        }
      } catch (e) {
        if (live) fail((e as Error).message)
      }
    }
    void read()
    const timer = window.setInterval(() => {
      if (!document.hidden) void read()
    }, 30000)
    return () => {
      live = false
      clearInterval(timer)
    }
  }, [tab, id, refresh])
  return { rows, error, refresh: () => reload((i) => i + 1) }
}

export function Tracking({
  version,
  state,
  discuss,
}: {
  version: Version
  state: ReturnType<typeof useTracking>
  discuss?: (item: Tracker) => void
}) {
  const item = state.rows.find((x) => x.version === version.id)
  const actions = useContext(WorkActions)
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  const r = item?.result
  const count = version.strategy.count
  const demo = version.source === 'demo'
  async function act(action: string) {
    if (
      action === 'start' &&
      !confirm(
        '按此策略版本和模型核对最新本地日线，比较前 ' +
          count +
          ' 名。' +
          (demo
            ? '演示数据只核对已公开日期。'
            : '服务运行时每分钟检查一次本地数据变化。') +
          '不会自动下载、调用大模型或交易。确认开启？',
      )
    )
      return
    if (
      action === 'delete' &&
      !confirm(
        '停止跟踪并清除该版本的跟踪记录？策略、对话、报告和账户都会保留。',
      )
    )
      return
    wait(true)
    fail('')
    try {
      await call('tracking/' + version.id, {
        action,
        confirmed: true,
        revision: item?.revision || '',
      })
    } catch (e) {
      fail((e as Error).message)
    } finally {
      state.refresh()
      wait(false)
    }
  }
  function entries(list: Entry[] | undefined, title: string) {
    if (!list?.length || !r) return null
    return (
      <div className="trackGroup">
        <strong>
          {title} · {list.length}
        </strong>
        <div className="row">
          {list.map((x) => (
            <div key={x.code}>
              <button
                disabled={x.reason === '已不在股票池'}
                onClick={() =>
                  actions?.open({
                    source: version.source,
                    code: x.code,
                    day: r.day,
                  })
                }
              >
                {x.name || x.code}
                {x.name && <small>{x.code}</small>}
              </button>
              {x.reason && <span className="muted">{x.reason}</span>}
            </div>
          ))}
        </div>
      </div>
    )
  }
  return (
    <section className="tracking" aria-label="策略跟踪">
      <div className="row">
        <Bell size={16} />
        <strong>
          {item ? (item.enabled ? '日线跟踪中' : '跟踪已暂停') : '日线跟踪'}
        </strong>
        <Help
          label="日线跟踪"
          text="比较本次与上次成功核对的前 N 名，首次以保存版本为基准。N 为选股数量。多日未更新只比较两个端点。同日数据修订也会重算。行情缺失时单独列为待核对。"
        />
        {!item ? (
          <>
            <span className="muted">
              行情更新后，核对前 {count} 名的进出变化
            </span>
            <button
              disabled={busy || !!state.error}
              onClick={() => act('start')}
            >
              开启跟踪
            </button>
          </>
        ) : (
          <>
            <button
              disabled={busy}
              onClick={() => act(item.enabled ? 'pause' : 'resume')}
            >
              {item.enabled ? <Pause /> : <Play />}
              {item.enabled ? '暂停跟踪' : '恢复跟踪'}
            </button>
            {item.enabled && (
              <button disabled={busy} onClick={() => act('check')}>
                <RefreshCw />
                立即核对
              </button>
            )}
            <button
              className="plain"
              disabled={busy}
              onClick={() => act('delete')}
            >
              删除跟踪
            </button>
          </>
        )}
      </div>
      {(error || state.error || item?.error) && (
        <p role="alert" className="warning">
          {error || state.error || item?.error}
        </p>
      )}
      {item && r && (
        <>
          <p role="status">{item.summary}</p>
          {entries(r.incoming, '新进入')}
          {entries(r.exits, '已退出')}
          {entries(r.pending, '待核对')}
          <div className="row">
            {discuss && (
              <button
                disabled={busy || !!item.error}
                onClick={() => discuss(item)}
              >
                <Sparkles />
                带入对话复核
              </button>
            )}
            <span className="muted">
              {demo ? '合成演示 · 仅已公开日线' : '仅使用已下载的日线'} ·
              不自动交易
            </span>
          </div>
          <details>
            <summary>当前名单与核对记录</summary>
            <p className="muted">
              {r.day} · 快照 {r.snapshot}{' '}
              {r.total && ' · 可计算 ' + r.coverage + '/' + r.total}{' '}
              {version.strategy.experiment &&
                ' · 固定模型 ' + version.strategy.experiment}
            </p>
            {entries(r.top, '当前入选') || <p>当前无入选股票</p>}
            {item.history.map((h, i) => (
              <p key={i}>{h}</p>
            ))}
          </details>
        </>
      )}
    </section>
  )
}
