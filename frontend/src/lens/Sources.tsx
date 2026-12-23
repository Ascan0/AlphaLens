import { useEffect, useRef, useState } from 'react'
import { Database, Download, RefreshCw } from 'lucide-react'
import { call, Dataset, Feed } from './types'

export const labels: Record<string, string> = {
  demo: '合成演示',
  local: '本地日线',
  cn: '全部 A 股',
  hk: '港股',
  hs300: '沪深 300',
  ashare: '沪深 A 股',
  tushare: 'Tushare 沪深',
}
type Job = {
  state: string
  directory: string
  message: string
  pool: string
  feeds: Record<string, Feed>
}

const estimates: Record<string, string> = {
  cn: '沪深京 A 股 · 320 个交易日 · 约 200–350 MB',
  hk: '港交所港元股票 · 320 个交易日 · 约 100–180 MB',
  hs300: '沪深 300 成分股 · 最多 480 个交易日 · 约 30–50 MB',
  ashare: '沪深 A 股 · 320 个交易日 · 约 300–600 MB',
  tushare: '沪深 A 股 · 320 个交易日 · 约 300–600 MB',
}

export function Sources({
  compact = false,
  ds,
  source,
  load,
}: {
  compact?: boolean
  ds: Dataset
  source: string
  load: (id: string) => void
}) {
  const [job, set] = useState<Job>(),
    [error, fail] = useState(''),
    [choice, choose] = useState(estimates[source] ? source : 'cn')
  const prompt = useRef<HTMLDialogElement>(null)
  const [sending, send] = useState(false)
  function ask(id: string) {
    choose(id)
    prompt.current?.showModal()
  }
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
    prompt.current?.close()
    send(true)
    fail('')
    try {
      set(await call<Job>('feeds', { pool: choice, confirmed: true }))
    } catch (e) {
      fail((e as Error).message)
    } finally {
      send(false)
    }
  }
  const info = ds.feed
  const fieldNames: Record<string, string> = {
    pe: '市盈率',
    cap: '总市值',
    turnover_rate: '换手率',
  }
  const pending = busy || sending
  const ready = job?.feeds[choice]
  const download = (
    <>
      <dialog
        className="downloadPrompt"
        ref={prompt}
        aria-labelledby="downloadTitle"
      >
        <h2 id="downloadTitle">
          {ready ? '更新' : '下载'}
          {labels[choice]}行情到本机？
        </h2>
        <p>{estimates[choice]}</p>
        <p className="muted">
          以上为预计本地占用，更新时还需要临时空间。首次下载可能需要数十分钟。可继续使用当前行情，请保持本地服务运行。
        </p>
        <div className="storagePath">{job?.directory}</div>
        <p className="muted">
          仅本次联网，之后可离线使用。北京时间 17
          点前仅取上一交易日及更早的日线。中断后重新确认可复用缓存。
        </p>
        <div className="row">
          <button onClick={() => prompt.current?.close()}>取消</button>
          <button className="primary" disabled={pending || !job} onClick={sync}>
            {ready ? '确认更新' : '确认下载'}
          </button>
        </div>
      </dialog>
      {error && (
        <div role="alert" className="warning">
          {error}
        </div>
      )}
      {job?.message &&
        (busy || job.pool === choice) &&
        !(compact && job.state === 'done' && source === job.pool) && (
          <div
            role="status"
            className={job.state === 'error' ? 'warning' : 'note'}
          >
            {busy ? labels[job.pool] + ' · ' : ''}
            {job.message}{' '}
            {compact && job.state === 'done' && (
              <button onClick={() => load(job.pool)}>使用此行情</button>
            )}
          </div>
        )}
    </>
  )
  if (compact)
    return (
      <div className="marketPicker">
        <div className="row" aria-label="选择股票市场" role="group">
          {['cn', 'hk', 'hs300'].map((id) => {
            const local = source === id || !!job?.feeds[id]
            return (
              <button
                key={id}
                aria-pressed={source === id}
                disabled={!local && (pending || !job)}
                title={local ? '读取本地行情' : '查看下载选项'}
                onClick={() => {
                  if (!local) ask(id)
                  else if (id !== source) load(id)
                }}
              >
                {labels[id]}
                {!local && <Download aria-label="尚未下载" />}
              </button>
            )
          })}
        </div>
        {download}
      </div>
    )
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
          {info.universe && (
            <p className="muted">
              当前名单共 {info.universe} 只，最新有效成交 {info.latest}{' '}
              只。以当前名单回看历史存在幸存者偏差。估值只按采集日保存。
            </p>
          )}
          {source === 'hk' && (
            <p className="muted">
              只含港元股票，排除其他币种柜台、基金和衍生品。按港交所最新每手股数模拟，金额均为港元。
            </p>
          )}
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
      <h3>下载与更新</h3>
      <div className="row">
        <select
          aria-label="同步来源"
          value={choice}
          disabled={pending}
          onChange={(e) => choose(e.target.value)}
        >
          <option value="cn">全部 A 股 · 上海、深圳、北京</option>
          <option value="hk">港股 · 港元股票</option>
          <option value="hs300">AKShare + BaoStock · 沪深 300</option>
          <option value="ashare">BaoStock · 沪深 A 股</option>
          <option value="tushare">Tushare · 沪深 A 股</option>
        </select>
        <button
          onClick={() => ask(choice)}
          className="primary"
          disabled={pending || !job}
        >
          <RefreshCw />
          {pending ? '同步中' : ready ? '更新行情' : '下载行情'}
        </button>
      </div>
      <p className="muted">
        {estimates[choice]}。选择市场不会联网，确认后才会下载。失败时保留原库。
      </p>
      {choice === 'tushare' && (
        <p>
          先在本机双击 setup-tushare.command，输入新 Token
          并验证日线权限。无需在浏览器里填写。
        </p>
      )}
      {download}
      <h3>本地行情</h3>
      <p className="muted storagePath">{job?.directory}</p>
      {job && !Object.keys(job.feeds).length && (
        <p className="muted">此处暂无已下载的行情。</p>
      )}
      {Object.entries(job?.feeds || {}).map(([k, f]) => (
        <div key={k} className="spread">
          <span>
            {labels[k]}　{f.end} · {f.latest} 只
          </span>
          <button onClick={() => load(k)}>
            {source === k ? '重新读取' : '使用此行情'}
          </button>
        </div>
      ))}
    </section>
  )
}
