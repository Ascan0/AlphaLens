import { useEffect, useState } from 'react'
import { Account, Version, call, Report } from './types'
import { Results } from './Views'

type Candle = {
  date: string
  open: number
  close: number
  low: number
  high: number
  volume: number
}
export function CaseChart({
  source,
  code,
  day,
  dates,
  select,
}: {
  source: string
  code: string
  day: string
  dates: string[]
  select: (v: string) => void
}) {
  const [values, set] = useState<Candle[]>([]),
    [error, fail] = useState('')
  useEffect(() => {
    let stale = false
    set([])
    fail('')
    const timer = setTimeout(() => {
      call<Candle[]>('candles?' + new URLSearchParams({ source, code, day }))
        .then((data) => {
          if (!stale) set(data)
        })
        .catch((e) => {
          if (!stale) fail(e.message)
        })
    }, 170)
    return () => {
      clearTimeout(timer)
      stale = true
    }
  }, [source, code, day])
  const low = Math.min(...values.map((x) => x.low)),
    hi = Math.max(...values.map((x) => x.high)),
    volume = Math.max(...values.map((x) => x.volume))
  const y = (p: number) => 110 - ((p - low) * 95) / (hi - low || 1)
  const idx = dates.indexOf(day)
  return (
    <div className="candles">
      {values.length > 0 && (
        <>
          <svg
            viewBox="0 0 525 161"
            role="img"
            aria-label="历史案例前 21 日 K 线及成交量"
          >
            {[15, 65, 110].map((i) => (
              <path
                key={i}
                d={'M0 ' + i + 'H525'}
                stroke="#e3e8ef"
                strokeDasharray="4 4"
              />
            ))}
            {values.map((v, i) => (
              <g
                key={i}
                transform={'translate(' + (i * 25 + 12) + ',0)'}
                color={v.close >= v.open ? '#d55e4b' : '#149882'}
              >
                <title>
                  {v.date} 开 {v.open} 高 {v.high.toFixed(2)} 低{' '}
                  {v.low.toFixed(2)} 收 {v.close}
                </title>
                <line
                  y1={y(v.high)}
                  y2={y(v.low)}
                  stroke="currentColor"
                  strokeWidth="1.4"
                />
                <rect
                  x="-6"
                  width="12"
                  y={Math.min(y(v.open), y(v.close))}
                  height={Math.max(1, Math.abs(y(v.open) - y(v.close)))}
                  fill="currentColor"
                />
                <rect
                  x="-6"
                  width="12"
                  y={158 - (v.volume / volume) * 34}
                  height={(v.volume / volume) * 34}
                  fill="currentColor"
                  opacity=".45"
                />
              </g>
            ))}
          </svg>
          <div className="spread muted">
            <span>{values[0].date}</span>
            <span>截止 {day} · 后续走势已隐藏</span>
          </div>
        </>
      )}
      {error && <p className="warning">{error}</p>}
      {dates.length > 22 && (
        <label>
          滑动选取案例结束日
          <input
            aria-label="选择走势截止日"
            type="range"
            min="22"
            max={dates.length - 1}
            value={idx < 22 ? 22 : idx}
            onChange={(e) => select(dates[+e.target.value])}
          />
        </label>
      )}
    </div>
  )
}

type Proposed = {
  added: string[]
  removed: string[]
  remaining: number
  snapshot: string
  account: Account
}
export function VersionSwitch({
  d,
  versions,
  onChange,
}: {
  d: Account
  versions: Version[]
  onChange: (a: Account) => void
}) {
  const [target, choose] = useState(''),
    [error, fail] = useState(''),
    [pending, save] = useState<Proposed>(),
    [busy, wait] = useState(false)
  const v = versions.find((x) => x.id === d.version)
  const choices = versions.filter(
    (x) =>
      x.id !== d.version &&
      x.source === d.source &&
      x.asof <= d.date &&
      JSON.stringify(x.plan) === JSON.stringify(v?.plan),
  )
  async function run(confirmed: boolean) {
    wait(true)
    fail('')
    try {
      const p = await call<Proposed>('switch', {
        id: d.id,
        rev: d.rev,
        version: target,
        confirmed,
        snapshot: pending?.snapshot || '',
      })
      if (confirmed) onChange(p.account)
      else save(p)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <>
      {d.switches?.map((x) => (
        <p className="note" key={x.day}>
          {x.day} 从 {x.before} 切换到 {x.after}，分界净值 {x.nav}{' '}
          {d.source === 'hk' ? '港元' : '元'}
        </p>
      ))}
      {d.next_version ? (
        <p className="note">
          下次调仓切换到 {d.next_version}。暂停账户会取消这次切换。
        </p>
      ) : (
        d.mode !== 'manual' &&
        d.state === 'active' && (
          <details>
            <summary>下次调仓使用其他策略版本</summary>
            <p>
              只列出同一行情来源、相同交易计划的版本。保留当前持仓、已提交委托与历史流水。切换也会更新规则对照。
            </p>
            {choices.length > 0 ? (
              <div className="row">
                <select
                  disabled={busy}
                  aria-label="目标策略版本"
                  value={target}
                  onChange={(e) => {
                    choose(e.target.value)
                    save(undefined)
                    fail('')
                  }}
                >
                  <option value="">选择目标版本</option>
                  {choices.map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.name} · {v.id}
                    </option>
                  ))}
                </select>
                <button disabled={!target || busy} onClick={() => run(false)}>
                  预览调仓差异
                </button>
              </div>
            ) : (
              <p className="muted">尚无其他可切换的版本。</p>
            )}
            {pending && (
              <>
                <p>
                  若按当前行情计算，新增 {pending.added.join('、') || '无'}
                  ，移出 {pending.removed.join('、') || '无'}。将在{' '}
                  {pending.remaining} 个交易日后按届时行情重新计算。
                </p>
                <button disabled={busy} onClick={() => run(true)}>
                  确认下次调仓切换
                </button>
              </>
            )}
            {error && <p className="warning">{error}</p>}
          </details>
        )
      )}
    </>
  )
}

export function Forward({
  version,
  latest,
}: {
  version: Version
  latest: string
}) {
  const [report, set] = useState<Report>(),
    [error, fail] = useState(''),
    [busy, wait] = useState(false)
  return (
    <details>
      <summary>观察日之后的表现</summary>
      <p>
        固定条件与成本，从观察日收盘开始，使用之后的行情单独回测。模型按当时已经到期的标签滚动训练。已查看或调参用过的时段只能作探索性比较。
      </p>
      {version.asof >= latest ? (
        <p className="muted">
          当前已是最新日期。在「数据与模型」选择更早的观察日并重新选股，可以预留验证期。
        </p>
      ) : (
        <button
          disabled={busy}
          onClick={async () => {
            wait(true)
            fail('')
            try {
              set(await call<Report>('forward', { version: version.id }))
            } catch (e) {
              fail((e as Error).message)
            } finally {
              wait(false)
            }
          }}
        >
          {busy ? '验证中…' : '验证 ' + version.asof + ' 至 ' + latest}
        </button>
      )}
      {error && <p className="warning">{error}</p>}
      {report && (
        <Results data={report} unit={version.source === 'hk' ? '港元' : '元'} />
      )}
    </details>
  )
}
