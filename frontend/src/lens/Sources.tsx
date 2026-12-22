import { useEffect, useState } from 'react'
import { Database, RefreshCw } from 'lucide-react'
import { call, Dataset, Feed } from './types'

export const labels: Record<string, string> = {
  demo: '合成演示',
  local: '本地日线',
  hs300: '沪深 300',
  ashare: '沪深 A 股',
  tushare: 'Tushare 沪深',
}
type Job = {
  state: string
  message: string
  pool: string
  feeds: Record<string, Feed>
}

export function Sources({
  ds,
  source,
  load,
}: {
  ds: Dataset
  source: string
  load: (id: string) => void
}) {
  const [job, set] = useState<Job>(),
    [error, fail] = useState(''),
    [choice, choose] = useState('hs300')
  const busy = job?.state === 'busy'
  useEffect(() => {
    let alive = true
    let timer: number
    const read = async () => {
      try {
        const update = await call<Job>('feeds')
        if (!alive) return
        set(update)
        if (update.state === 'busy') timer = window.setTimeout(read, 2600)
      } catch (e) {
        if (alive) fail((e as Error).message)
      }
    }
    void read()
    return () => {
      alive = false
      clearTimeout(timer)
    }
  }, [busy])
  async function sync() {
    fail('')
    try {
      set(await call<Job>('feeds', { pool: choice }))
    } catch (e) {
      fail((e as Error).message)
    }
  }
  const info = ds.feed
  const fieldNames: Record<string, string> = {
    pe: '市盈率',
    cap: '总市值',
    turnover_rate: '换手率',
  }
  return (
    <section className="feedPanel">
      {info && (
        <>
          <div className="row">
            <Database />
            <strong>{labels[source]} · 未复权日线</strong>
          </div>
          <p>
            量价来自 {info.prices}，交易日历来自 {info.calendar}。已保存{' '}
            {info.rows.toLocaleString()} 条记录。
          </p>
          {source === 'hs300' && (
            <p className="muted">
              按 {info.constituents}{' '}
              的成分股回看历史，存在幸存者偏差。估值取自收盘快照，不回填到历史日期。
            </p>
          )}
          <p className="muted">
            最新有效覆盖　
            {Object.entries(info.coverage)
              .map(([k, v]) => fieldNames[k] + ' ' + v + ' 只')
              .join(' · ') || '仅量价'}
          </p>
          {info.spot_matches != null && (
            <p className="muted">
              腾讯估值与收盘价匹配 {info.spot_matches} 只
              {info.bao_matches != null
                ? ' · BaoStock 收盘价匹配 ' + info.bao_matches + ' 只'
                : ''}
            </p>
          )}
          {info.warnings.map((x) => (
            <p key={x} className="warning">
              {x}
            </p>
          ))}
        </>
      )}
      <h3>更新真实行情</h3>
      <div className="row">
        <select
          aria-label="同步来源"
          value={choice}
          disabled={busy}
          onChange={(e) => choose(e.target.value)}
        >
          <option value="hs300">AKShare + BaoStock · 沪深 300</option>
          <option value="ashare">BaoStock · 沪深 A 股</option>
          <option value="tushare">Tushare · 沪深 A 股</option>
        </select>
        <button onClick={sync} className="primary" disabled={busy || !job}>
          <RefreshCw />
          {busy ? '同步中' : '同步日线'}
        </button>
      </div>
      <p className="muted">
        {choice === 'hs300'
          ? '默认收盘后更新，使用腾讯日线、指数成分名单与交易日历。'
          : '全市场按日期逐日下载 320 个交易日，首次同步可能时间较长，已完成日期可复用。'}{' '}
        北京时间 17 点前只取前一交易日。失败时保留原库。
      </p>
      {choice === 'tushare' && (
        <p>
          先在本机双击 setup-tushare.command，输入新 Token
          并验证日线权限。无需在浏览器里填写。
        </p>
      )}
      {error && <div className="warning">{error}</div>}
      {job?.message && (
        <p role="status" className={job.state === 'error' ? 'warning' : 'note'}>
          {job.message}
        </p>
      )}
      {Object.entries(job?.feeds || {}).map(([k, f]) => (
        <div key={k} className="spread">
          <span>
            {labels[k]}　{f.end} · {f.latest} 只
          </span>
          <button onClick={() => load(k)}>
            {source === k ? '重新载入' : '使用此行情'}
          </button>
        </div>
      ))}
    </section>
  )
}
