import { useContext, useEffect, useState } from 'react'
import { call, money, pct } from './types'
import { WorkActions } from './Stock'

type Totals = {
  net: number
  realized: number
  floating: number
  fees: number
  slip: number
  gross: number
}
type Attribution = {
  source: string
  date: string
  totals: Totals
  contrast?: Pick<Totals, 'net' | 'gross' | 'fees' | 'slip'> | null
  rows: (Totals & { code: string })[]
  unfilled: Record<string, number>
  fills: number
  partial: number
  pending: number
  drawdown: { start: string; end: string; rate: number; loss: number }
}

export function PaperReview({
  uid,
  discuss,
}: {
  uid: string
  discuss: () => void
}) {
  const actions = useContext(WorkActions)!
  const [data, load] = useState<Attribution>(),
    [error, fail] = useState('')
  const t = data?.totals
  return (
    <details
      className="p1Box"
      onToggle={(e) => {
        if (!e.currentTarget.open || data) return
        fail('')
        call<Attribution>('attribution/' + uid)
          .then(load)
          .catch((e) => fail(e.message))
      }}
    >
      <summary>复盘归因 · 盈亏来源与成交成本</summary>
      {error ? (
        <p className="warning">{error}</p>
      ) : !data || !t ? (
        <p>正在核对账户流水…</p>
      ) : (
        <>
          <h3>
            {data.date} · 净损益 {money(t.net)}{' '}
            {data.source === 'hk' ? '港元' : '元'}
          </h3>
          <p>
            已实现 {money(t.realized)}　浮动 {money(t.floating)}
          </p>
          <p>
            按原始开盘价计算的毛损益 {money(t.gross)}，扣除税费 {money(t.fees)}{' '}
            和滑点 {money(t.slip)} 后得到净损益。以实际成交数量为准。
          </p>
          {data.contrast && (
            <p>
              相对同期影子账户，净损益差 {money(data.contrast.net)}，毛损益差{' '}
              {money(data.contrast.gross)}，执行成本差{' '}
              {money(data.contrast.fees + data.contrast.slip)}
              。差额均按本账户减影子账户计算。
            </p>
          )}
          <p>
            最大回撤 {pct(data.drawdown.rate)} · {data.drawdown.start} 至{' '}
            {data.drawdown.end}，净值减少 {money(data.drawdown.loss)}
          </p>
          <p>
            成交 {data.fills} 笔，含部分成交 {data.partial} 笔。待处理{' '}
            {data.pending} 笔。
          </p>
          {Object.entries(data.unfilled).map(([reason, n]) => (
            <p key={reason}>
              {reason} · {n} 笔
            </p>
          ))}
          <div className="p1List">
            {data.rows.map((r) => (
              <article key={r.code}>
                <button
                  onClick={() =>
                    actions.open({
                      source: data.source,
                      code: r.code,
                      day: data.date,
                      account: uid,
                    })
                  }
                >
                  {r.code}
                </button>
                　净贡献 <strong>{money(r.net)}</strong>
                <p className="muted">
                  已实现 {money(r.realized)} · 浮动 {money(r.floating)} · 税费{' '}
                  {money(r.fees)} · 滑点 {money(r.slip)}
                </p>
              </article>
            ))}
          </div>
          <button onClick={discuss}>让 Agent 解读账户汇总</button>
        </>
      )}
    </details>
  )
}

type Watch = {
  id: string
  symbol: string
  active: boolean
  status: string
  metric: 'price' | 'change'
  op: 'gte' | 'lte'
  threshold: number
  lag: number | null
  quote?: { name: string; price: number; time: string; change: number }
  alerts: { time: string; value: number; price: number }[]
}
export function useWatches() {
  const [items, set] = useState<Watch[]>([]),
    [error, fail] = useState(''),
    [busy, wait] = useState(false)
  useEffect(() => {
    if (busy) return
    let live = true
    async function reload() {
      try {
        const current = await call<Watch[]>('live')
        if (live) {
          set(current)
          fail('')
        }
      } catch {
        if (live) fail('监控服务未连接，显示上次状态')
      }
    }
    void reload()
    const timer = setInterval(reload, 15000)
    return () => {
      live = false
      clearInterval(timer)
    }
  }, [busy])
  async function change(path: string, body: unknown = {}) {
    wait(true)
    try {
      set(await call<Watch[]>('live' + path, body))
    } finally {
      wait(false)
    }
  }
  return { items, error, busy, change }
}
const clock = (s: string) => s.slice(0, 19).replace('T', ' ')
export function Monitor({
  discuss,
  watches,
  seed,
  codes,
}: {
  discuss: () => void
  watches: ReturnType<typeof useWatches>
  seed: string
  codes: string[]
}) {
  const { items, busy, change } = watches
  const [code, stock] = useState(seed),
    [metric, field] = useState('price'),
    [op, direction] = useState('gte'),
    [value, threshold] = useState(''),
    [error, fail] = useState('')
  async function submit(path: string, body?: unknown) {
    fail('')
    try {
      await change(path, body)
      if (!path) threshold('')
    } catch (e) {
      fail((e as Error).message)
    }
  }
  return (
    <section className="p1Box">
      <h3>盘中行情监控 · {items.filter((i) => i.active).length} 条已启用</h3>
      <p className="muted">
        确认后仅向腾讯行情发送订阅代码。服务运行时每 15
        秒检查一次，报价可能延迟。仅在连续交易时段且报价不超过 90
        秒时提醒，不会交易或改动日线。
      </p>
      <form
        className="row"
        onSubmit={(e) => {
          e.preventDefault()
          void submit('', {
            symbol: code,
            metric,
            op,
            threshold: Number(value),
            confirmed: true,
          })
        }}
      >
        <input
          aria-label="监控代码"
          placeholder="6 位 A 股 / 5 位港股"
          list="monitorSymbols"
          maxLength={12}
          value={code}
          onChange={(e) => stock(e.target.value)}
          required
        />
        <datalist id="monitorSymbols">
          {Array.from(new Set(codes)).map((x) => (
            <option value={x} key={x} />
          ))}
        </datalist>
        <select
          aria-label="监控指标"
          value={metric}
          onChange={(e) => {
            field(e.target.value)
            threshold('')
          }}
        >
          <option value="price">价格</option>
          <option value="change">较昨收涨跌幅 %</option>
        </select>
        <select
          aria-label="监控方向"
          value={op}
          onChange={(e) => direction(e.target.value)}
        >
          <option value="gte">达到或高于</option>
          <option value="lte">达到或低于</option>
        </select>
        <input
          aria-label="监控阈值"
          type="number"
          step="any"
          min={metric === 'price' ? 0.0001 : -100}
          required
          placeholder="阈值"
          value={value}
          onChange={(e) => threshold(e.target.value)}
        />
        <button className="primary" disabled={busy}>
          确认订阅
        </button>
      </form>
      {(error || watches.error) && (
        <p role="alert" className="warning">
          {error || watches.error}
        </p>
      )}
      {items.length > 0 && (
        <button onClick={discuss}>让 Agent 检查行情监控</button>
      )}
      {items.map((x) => {
        const q = x.quote,
          path = '/' + x.id + '/'
        return (
          <article key={x.id}>
            <div className="spread">
              <strong>
                {q?.name} {x.symbol} ·{' '}
                {x.metric === 'price' ? '价格' : '涨跌幅'}{' '}
                {x.op === 'gte' ? '≥' : '≤'} {x.threshold}
                {x.metric === 'change' ? '%' : ''}
              </strong>
              <span>{x.status}</span>
            </div>
            {q && (
              <p>
                上次报价 {q.price} {x.symbol.startsWith('hk') ? '港元' : '元'} ·{' '}
                {q.change.toFixed(2)}%　
                <small>
                  {clock(q.time)} 北京时间 · 相差 {x.lag} 秒
                </small>
              </p>
            )}
            {!!x.alerts.length && (
              <details>
                <summary>
                  最近触发 {clock(x.alerts[0].time)} · 共保留 {x.alerts.length}{' '}
                  条
                </summary>
                {x.alerts.map((a, i) => (
                  <p key={i}>
                    {clock(a.time)} ·{' '}
                    {x.metric === 'price' ? a.price : a.value.toFixed(2) + '%'}
                  </p>
                ))}
              </details>
            )}
            <div className="row">
              {x.active && (
                <button
                  disabled={busy}
                  onClick={() => void submit(path + 'refresh')}
                >
                  刷新报价
                </button>
              )}
              <button
                disabled={busy}
                onClick={() =>
                  void submit(path + (x.active ? 'pause' : 'resume'))
                }
              >
                {x.active ? '暂停监控' : '恢复监控'}
              </button>
              <button
                disabled={busy}
                onClick={() => {
                  if (confirm('删除该规则和触发记录？'))
                    void submit(path + 'delete')
                }}
              >
                删除
              </button>
            </div>
          </article>
        )
      })}
    </section>
  )
}
