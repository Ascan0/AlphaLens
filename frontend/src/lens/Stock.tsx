import { createContext, useContext, useEffect, useRef, useState } from 'react'
import { X } from 'lucide-react'
import { call, download, money, pct, type Strategy, type Quote } from './types'
import { Help, scoreText } from './Explain'
import { labels } from './Sources'
import { explain } from './phrasing'

export type SymbolRef = {
  source: string
  code: string
  day?: string
  account?: string
  quote?: Quote
  strategy?: Strategy
}
export const WorkActions = createContext<{
  open: (ref: SymbolRef) => void
  monitor: (ref: SymbolRef) => void
  trade: (ref: SymbolRef) => void
  run: (
    strategy: Strategy,
    title: string,
    request: string,
    step: number,
  ) => void
} | null>(null)
type Bar = {
  date: string
  close: number
  low: number
  open: number
  high: number
  volume: number
}
type StockData = {
  snapshot: string
  name?: string
  asof: string
  lot: number
  bars: Bar[]
  extra: Record<string, number>
}
const fields: Record<string, string> = {
  pe: '市盈率',
  cap: '市值（亿）',
  roe: '净资产收益率',
  turnover_rate: '换手率',
  rsi: 'RSI',
}
function Chart({ bars }: { bars: Bar[] }) {
  const el = useRef<HTMLDivElement>(null)
  const [error, fail] = useState(false)
  useEffect(() => {
    let disposed = false,
      clean = () => {}
    import('echarts')
      .then((e) => {
        if (disposed || !el.current) return
        const chart = e.init(el.current)
        const days = bars.map((b) => b.date)
        const x = {
          type: 'category',
          data: days,
          axisLabel: { fontSize: 10, hideOverlap: true },
          axisLine: { lineStyle: { color: '#8996aa' } },
          axisTick: { show: false },
        }
        const y = {
          scale: true,
          splitNumber: 4,
          axisLabel: { fontSize: 10 },
          splitLine: { lineStyle: { color: '#edf0f5' } },
        }
        chart.setOption({
          animation: false,
          grid: [
            { top: 32, left: 56, right: 16, height: '51%' },
            { top: '65%', left: 56, right: 16, height: '15%' },
          ],
          axisPointer: { link: [{ xAxisIndex: 'all' }] },
          tooltip: {
            trigger: 'axis',
            confine: true,
            renderMode: 'richText',
            axisPointer: { type: 'cross' },
          },
          legend: { top: 0, data: ['日K', 'MA5', 'MA20', '成交量'] },
          xAxis: [
            { ...x, axisLabel: { show: false } },
            { ...x, gridIndex: 1 },
          ],
          yAxis: [
            y,
            {
              ...y,
              gridIndex: 1,
              splitNumber: 2,
              axisLabel: {
                formatter: (n: number) =>
                  n >= 1e4 ? (n / 1e4).toFixed(0) + '万' : n,
                fontSize: 10,
              },
            },
          ],
          dataZoom: [
            { type: 'inside', xAxisIndex: [0, 1] },
            { type: 'slider', xAxisIndex: [0, 1], height: 18, bottom: 10 },
          ],
          series: [
            {
              type: 'candlestick',
              name: '日K',
              data: bars.map((b) => [b.open, b.close, b.low, b.high]),
              itemStyle: {
                color: '#dc535b',
                color0: '#138976',
                borderColor: '#dc535b',
                borderColor0: '#138976',
              },
            },
            ...[5, 20].map((n, i) => ({
              type: 'line',
              name: 'MA' + n,
              color: i ? '#c79534' : '#4666d1',
              showSymbol: false,
              lineStyle: { width: 1.25 },
              data: bars.map((_, j) =>
                j + 1 < n
                  ? null
                  : +(
                      bars
                        .slice(j + 1 - n, j + 1)
                        .reduce((a, b) => a + b.close, 0) / n
                    ).toFixed(3),
              ),
            })),
            {
              type: 'bar',
              name: '成交量',
              xAxisIndex: 1,
              yAxisIndex: 1,
              data: bars.map((b) => ({
                value: b.volume,
                itemStyle: { color: b.close >= b.open ? '#e58388' : '#66b6a9' },
              })),
            },
          ],
        })
        const observer = new ResizeObserver(() => chart.resize())
        observer.observe(el.current)
        clean = () => {
          observer.disconnect()
          chart.dispose()
        }
      })
      .catch(() => {
        if (!disposed) fail(true)
      })
    return () => {
      disposed = true
      clean()
    }
  }, [bars])
  return error ? (
    <p>图表未能载入，可展开下方历史记录。</p>
  ) : (
    <div ref={el} className="candles" role="img" aria-label="历史日K与成交量" />
  )
}
export function StockDetail({
  item,
  close,
  fields: descriptions,
}: {
  item: SymbolRef
  close: () => void
  fields: Record<string, string>
}) {
  const ref = useRef<HTMLDialogElement>(null)
  const [loading, wait] = useState(false)
  const [data, load] = useState<StockData>(),
    [error, fail] = useState(''),
    [period, range] = useState(120)
  const actions = useContext(WorkActions)!
  const { source, code, day, account, quote, strategy } = item
  useEffect(() => {
    ref.current?.showModal()
    let live = true
    call<StockData>(
      'stock?' +
        new URLSearchParams({
          source,
          code,
          day: day || '',
          account: account || '',
        }),
    )
      .then((r) => {
        if (live) load(r)
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    return () => {
      live = false
    }
  }, [source, code, day, account])
  const bars = data?.bars.slice(-period) || []
  const last = bars[bars.length - 1],
    prev = data?.bars[data.bars.length - 2]
  return (
    <dialog
      className="stockSheet"
      aria-label="个股详情"
      ref={ref}
      onCancel={close}
    >
      <div className="spread">
        <div>
          <h2>
            {data?.name} {code}
          </h2>
          <span className="muted">
            {labels[source]} · {data?.asof || day} ·{' '}
            {source === 'hk' ? '港元' : '元'}
          </span>
        </div>
        <div className="row">
          <button
            onClick={() => {
              close()
              actions.trade({ source, code, day: data?.asof, account })
            }}
            disabled={!data}
          >
            模拟交易
          </button>
          {source !== 'demo' && (
            <button
              disabled={!data}
              onClick={() => {
                close()
                actions.monitor({ source, code })
              }}
            >
              设置行情提醒
            </button>
          )}
          <button onClick={close} aria-label="关闭个股详情">
            <X />
          </button>
        </div>
      </div>
      {error && <p className="warning">{error}</p>}
      {!error && !data && <p>载入本地行情…</p>}
      {last && data && (
        <>
          {last.date !== data.asof && (
            <p className="warning">
              该日无有效报价，最近交易记录为 {last.date}
            </p>
          )}
          <div className="metrics">
            <div>
              收盘价<b>{last.close.toFixed(2)}</b>
            </div>
            <div>
              较前次收盘<b>{prev ? pct(last.close / prev.close - 1) : '—'}</b>
            </div>
            <div>
              区间涨幅
              <Help
                label="区间涨幅"
                text="当前所选区间最后一个有效收盘价除以首个有效收盘价，再减去 1。图内缩放仅调整视图。"
              />
              <b>
                {bars.length > 1 ? pct(last.close / bars[0].close - 1) : '—'}
              </b>
            </div>
            <div>
              每手股数<b>{data.lot}</b>
            </div>
          </div>
          <div className="row">
            {[21, 60, 120, 250, 500, 0].map((n) => (
              <button
                key={n}
                className={n === period ? 'activeExp' : ''}
                onClick={() => range(n)}
                disabled={n > data.bars.length}
              >
                {n ? n + ' 日' : '全部 ' + data.bars.length + ' 日'}
              </button>
            ))}
          </div>
          {source !== 'demo' && source !== 'local' && !account && (
            <button
              className="plain"
              disabled={loading}
              onClick={async () => {
                if (
                  !confirm(
                    '向腾讯行情请求 ' +
                      code +
                      ' 更早的约 500 根未复权日线并保存在本机？只用于看图，不会改变选股、回测与模拟盘数据。',
                  )
                )
                  return
                wait(true)
                fail('')
                try {
                  load(
                    await call<StockData>('stock/earlier', {
                      source,
                      code,
                      day: data.asof,
                      confirmed: true,
                    }),
                  )
                  range(0)
                } catch (e) {
                  fail((e as Error).message)
                } finally {
                  wait(false)
                }
              }}
            >
              {loading ? '正在补充历史…' : '下载更早日线'}
            </button>
          )}
          <Chart bars={bars} />
          <div className="muted">
            {bars[0].date} 至 {last.date} · {bars.length} 条有效日线 ·
            仅展示已载入区间，缺失交易日跳过。
            {!['demo', 'local'].includes(source) &&
              ' 未复权价格可能受分红送转影响。'}
          </div>
          <div className="row">
            <span>开 {money(last.open)}</span>
            <span>高 {money(last.high)}</span>
            <span>低 {money(last.low)}</span>
            <span>成交量 {money(last.volume)}</span>
            {Object.entries(data.extra).map(([k, v]) => (
              <span key={k}>
                {fields[k]} {v.toFixed(2)}
                <Help label={fields[k]} />
              </span>
            ))}
          </div>
          {quote && strategy && (
            <section className="stockEvidence">
              <h3>
                筛选依据 · 排序分 {quote.score?.toFixed(3) ?? '—'}
                <Help label="分数" text={scoreText(strategy, quote)} />
              </h3>
              {strategy.rules.map((rule, i) => (
                <p key={i}>
                  {explain(rule, descriptions)}　
                  {quote.values[i] == null
                    ? '缺失'
                    : (quote.failed.includes(i) ? '未满足' : '符合') +
                      ' · 实际 ' +
                      quote.values[i]}
                </p>
              ))}
              {quote.case && (
                <p>
                  最相近正例 {quote.case.closest}　反例{' '}
                  {quote.case.counter || '无'}
                </p>
              )}
            </section>
          )}
          <details>
            <summary>历史记录 · 逐日开高低收与成交量</summary>
            <button
              onClick={() =>
                download(
                  [
                    'date,open,high,low,close,volume',
                    ...bars.map((b) =>
                      [b.date, b.open, b.high, b.low, b.close, b.volume].join(
                        ',',
                      ),
                    ),
                  ].join('\n'),
                  code + '-' + last.date + '.csv',
                )
              }
            >
              导出当前区间 CSV
            </button>
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    {['交易日', '开盘', '最高', '最低', '收盘', '成交量'].map(
                      (k) => (
                        <th key={k}>{k}</th>
                      ),
                    )}
                  </tr>
                </thead>
                <tbody>
                  {[...bars].reverse().map((b) => (
                    <tr key={b.date}>
                      <td>{b.date}</td>
                      <td>{money(b.open)}</td>
                      <td>{money(b.high)}</td>
                      <td>{money(b.low)}</td>
                      <td>{money(b.close)}</td>
                      <td>{money(b.volume)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        </>
      )}
    </dialog>
  )
}
