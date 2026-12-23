import { labels } from './Sources'
import { useState, useEffect } from 'react'
import {
  Account,
  call,
  Dataset,
  Curve,
  Order,
  Report,
  Signals,
  money,
  pct,
  Version,
  download,
} from './types'

export function Plot({ a, b }: { a: Curve; b?: Curve }) {
  const data = [...(b || []), ...a].map((x) => x[1])
  const lo = Math.min(...data),
    hi = Math.max(...data),
    len = Math.max(a.length, b?.length || 0, 2)
  const points = (v: Curve) =>
    v
      .map(([, y], i) =>
        [(i / (len - 1)) * 640, 128 - ((y - lo) / (hi - lo || 1)) * 110].join(
          ',',
        ),
      )
      .join(' ')
  return (
    <div className="plot">
      <div className="spread muted">
        <span>最高 {money(hi)}</span>
        <span>最低 {money(lo)}</span>
      </div>
      <svg
        viewBox="0 0 640 145"
        role="img"
        aria-label="历史变化曲线"
        preserveAspectRatio="none"
      >
        {[18, 55, 91, 128].map((y) => (
          <path
            key={y}
            d={'M0 ' + y + 'H640'}
            stroke="#e0e8ed"
            strokeDasharray="4 4"
          />
        ))}
        {b && (
          <polyline
            points={points(b)}
            fill="none"
            stroke="#ca852d"
            strokeWidth="2"
          />
        )}
        <polyline
          points={points(a)}
          fill="none"
          stroke="#375ede"
          strokeWidth="2.4"
        />
      </svg>
      <div className="spread muted">
        <span>{a[0][0]}</span>
        <span>{a[a.length - 1][0]}</span>
      </div>
    </div>
  )
}

function Trades({ orders }: { orders: Order[] }) {
  return (
    <details>
      <summary>交易明细（{orders.length}）</summary>
      <div className="scroll">
        <table>
          <thead>
            <tr>
              {[
                '信号 → 撮合',
                '代码',
                '方向',
                '委托 / 成交',
                '价格',
                '资金变动',
                '结果',
              ].map((k) => (
                <th key={k}>{k}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {orders
              .slice()
              .reverse()
              .map((o, i) => (
                <tr key={i}>
                  <td>
                    {o.signal} → {o.date}
                  </td>
                  <td>{o.code}</td>
                  <td>{o.side === 'buy' ? '买' : '卖'}</td>
                  <td>
                    {o.shares} / {o.filled}
                  </td>
                  <td>{o.price ?? '—'}</td>
                  <td>{o.cash_delta ?? '—'}</td>
                  <td>{o.status}</td>
                </tr>
              ))}
          </tbody>
        </table>
      </div>
    </details>
  )
}

export function Results({
  data,
  unit = '元',
}: {
  data: Report
  unit?: string
}) {
  const { a, b } = data
  return (
    <>
      <div className="spread">
        <h2>组合净值</h2>
        <span className="muted">
          <b>━━ 当前策略</b>　
          <span style={{ color: '#b47721' }}>━━ 规则对照</span>
        </span>
      </div>
      <Plot a={b.curve} b={a.curve} />
      <div className="scroll">
        <table>
          <thead>
            <tr>
              {[
                '排序',
                '净收益',
                '最大回撤',
                '日均命中率',
                '兑现比例',
                '可评 / 入选',
              ].map((s) => (
                <th key={s}>{s}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {[a, b].map((r, i) => (
              <tr key={i}>
                <td>
                  {i ? '当前' : '对照'}
                  {r.stopped ? ' · 触发暂停' : ''}
                </td>
                <td>{pct(r.net)}</td>
                <td>{pct(r.drawdown)}</td>
                <td>{pct(r.hit)}</td>
                <td>{pct(r.realized)}</td>
                <td>
                  {r.evaluated} / {r.picked}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="note">
        配对 {data.pairs} 期，命中率差{' '}
        {data.delta === null
          ? '不可计算'
          : (data.delta * 100).toFixed(2) + ' 个百分点'}
        。{data.summary}{' '}
        {data.interval && (
          <>
            连续批次分块重采样 95% 探索区间 [
            {(100 * data.interval[0]).toFixed(1)},{' '}
            {(100 * data.interval[1]).toFixed(1)}] 个百分点。
          </>
        )}
      </p>
      <p className="muted">
        信号按固定持有期扣费后跑赢同期可评标的中位数计为命中。按信号日等权平均；兑现比例包含到期未成交标的。组合按实际模拟仓位计价，末日持仓未强制清算。历史案例为回顾性探索。
      </p>
      <details>
        <summary>逐期信号</summary>
        {b.periods.map((x) => (
          <p key={x.day}>
            {x.day}　命中 {x.hits} / 可评 {x.evaluated}　
            {x.codes.join('、') || '空仓'}
          </p>
        ))}
      </details>
      {b.costs !== undefined && (
        <p>
          成交 {b.events.filter((e) => e.filled).length} 笔 · 税费{' '}
          {money(b.costs)} {unit} · 滑点 {money(b.slippage!)} {unit} · 期末仓位{' '}
          {pct(b.exposure!)}
        </p>
      )}
      <Trades orders={b.events} />
      <button
        onClick={() =>
          download(JSON.stringify(data, null, 2), 'comparison.json')
        }
      >
        导出对照报告
      </button>
    </>
  )
}
export const modes: Record<string, string> = {
  manual: '手动模拟',
  review: '逐笔确认',
  auto: '自动模拟',
}
export function Paper({
  account: d,
  lots,
  version: v,
  action,
  disabled,
}: {
  account: Account
  lots?: Record<string, number>
  version: Version
  action: (v: object) => void
  disabled: boolean
}) {
  const [code, setCode] = useState(''),
    [shares, setShares] = useState(100)
  const [otherLots, setOtherLots] = useState<Dataset['lots']>()
  useEffect(() => {
    if (d.source !== 'hk' || d.mode !== 'manual' || lots) return
    let active = true
    void call<Dataset>('data?source=hk')
      .then((data) => {
        if (active) setOtherLots(data.lots)
      })
      .catch(() => {
        if (active) setOtherLots({})
      })
    return () => {
      active = false
    }
  }, [d.source, d.mode, lots])
  const boardLots = lots ?? otherLots
  const lot = d.source === 'hk' ? boardLots?.[code] : 100
  const active = d.state === 'active'
  const nav = d.curve[d.curve.length - 1][1]
  const closed = d.events.filter((e) => e.filled).length
  return (
    <div key={d.id}>
      <div className="spread">
        <h2>{d.name}</h2>
        <span className="tag">
          {modes[d.mode]} ·{' '}
          {active ? '运行中' : d.state === 'paused' ? '已暂停' : '已终止'}
        </span>
      </div>
      <p className="muted">
        {labels[d.source]}
        {d.source === 'hk' && ' · 港元 · 简化费率'}　{d.date}　版本 {v.id}
        　每 {v.plan.interval} 日调仓
      </p>
      <div className="metrics">
        <div>
          净值<b>{money(nav)}</b>
        </div>
        <div>
          账面现金<b>{money(d.cash)}</b>
        </div>
        <div>
          净收益<b>{pct(nav / v.plan.cash - 1)}</b>
        </div>
        <div>
          最大回撤<b>{pct(d.drawdown)}</b>
        </div>
      </div>
      {d.audit_error && (
        <div className="warning">
          账本与交易流水不符，已冻结自动任务。请核对成交明细。
        </div>
      )}
      {d.shadow && (
        <p className="note">
          蓝线为当前账户，橙线为不经人工干预的规则对照。对照净收益{' '}
          {pct(d.shadow.curve[d.shadow.curve.length - 1][1] / v.plan.cash - 1)}{' '}
          · 最大回撤 {pct(d.shadow.drawdown)} ·{' '}
          {d.shadow.state === 'active' ? '跟随主账户推进' : '对照已触发暂停'}
        </p>
      )}
      {d.curve.length > 1 && <Plot a={d.curve} b={d.shadow?.curve} />}
      {d.daily && (
        <p>
          每日观察 · {d.watch?.join('、') ?? '下次同步显示'}
          　仅更新名单，调仓周期不变。
        </p>
      )}
      <fieldset disabled={disabled}>
        {d.state !== 'stopped' && (
          <div className="row">
            {!active && !d.audit_error && (
              <button onClick={() => action({ action: 'mark' })}>
                仅更新持仓估值
              </button>
            )}
            {active && (
              <button
                className="primary"
                onClick={() => action({ action: 'step' })}
              >
                {d.source === 'demo' ? '推进下一交易日' : '同步下一交易日'}
              </button>
            )}
            <button
              onClick={() => action({ action: active ? 'pause' : 'resume' })}
            >
              {active ? '暂停并撤单' : '恢复并重新生成计划'}
            </button>
            <button
              onClick={() =>
                confirm(
                  '冻结此虚拟账户并撤单，保留账本，不自动卖出。确定终止？',
                ) && action({ action: 'stop' })
              }
            >
              终止
            </button>
          </div>
        )}
        {active && d.mode === 'manual' && (
          <div className="row">
            <input
              style={{ width: 115 }}
              placeholder="股票代码"
              value={code}
              onChange={(e) => {
                setCode(e.target.value)
                if (boardLots?.[e.target.value])
                  setShares(boardLots[e.target.value])
              }}
            />
            <input
              style={{ width: 100 }}
              type="number"
              aria-label="委托股数"
              step={lot ?? 1}
              min={lot ?? 1}
              value={shares}
              onChange={(e) => setShares(+e.target.value)}
            />
            {lot && <span className="muted">每手 {lot} 股</span>}
            {['buy', 'sell'].map((side) => (
              <button
                key={side}
                onClick={() =>
                  action({ action: 'order', codes: [code], side, shares })
                }
              >
                {side === 'buy' ? '模拟买入' : '模拟卖出'}
              </button>
            ))}
          </div>
        )}
        <h3>下一开盘委托 · {d.pending.length}</h3>
        {d.pending.length > 0 && (
          <p className="muted">
            未批准的委托将在下一交易日失效。下单与成交分开记账。
          </p>
        )}
        {d.pending.map((o) => (
          <div className="order" key={o.code}>
            <strong>{o.code}</strong>
            <span>
              {o.side === 'buy' ? '买入' : '卖出'} {o.shares} 股
            </span>
            <span>
              {o.status === 'pending'
                ? '待撮合'
                : o.status === 'review'
                  ? '待批准'
                  : '已驳回'}
            </span>
            {o.status !== 'pending' && (
              <button
                onClick={() => action({ action: 'approve', codes: [o.code] })}
              >
                批准
              </button>
            )}
            {o.status !== 'rejected' && (
              <button
                onClick={() => action({ action: 'reject', codes: [o.code] })}
              >
                撤销
              </button>
            )}
          </div>
        ))}
      </fieldset>
      <h3>当前持仓 · {Object.keys(d.positions).length}</h3>
      {Object.entries(d.positions).map(([k, p]) => (
        <div className="spread" key={k}>
          <b>{k}</b>
          <span>{p.shares} 股</span>
          <span>买入均价 {p.buy_price.toFixed(2)}</span>
        </div>
      ))}
      <p className="note">
        执行复盘　{closed} 笔成交，{d.events.length - closed} 笔未执行。
        {d.events.filter((o) => o.status === '未批准').length}{' '}
        笔因审批未通过。现金占比 {pct(d.cash / nav)}。
      </p>
      <Trades orders={d.events} />
    </div>
  )
}
export function SignalResults({ v }: { v: Signals }) {
  return (
    <section>
      <div className="metrics">
        {(
          [
            ['日均命中率', v.hit],
            ['可评覆盖率', v.coverage],
            ['兑现比例', v.realized],
            ['绝对盈利比例', v.profitable],
          ] as const
        ).map(([k, n]) => (
          <div key={k}>
            {k}
            <b>{pct(n)}</b>
          </div>
        ))}
      </div>
      <p>
        已到期 {v.picked} 次，可评 {v.evaluated}{' '}
        次，跑赢同期可交易样本净收益中位数 {v.hits} 次。单次平均净收益{' '}
        {pct(v.mean)}。
      </p>
      <p className="muted">
        无法入场 {v.blocked} 次，资金不足或到期无法退出 {v.unpriced} 次，未到期{' '}
        {v.immature} 次。含重复入选 {v.repeat}{' '}
        次。命中率按有效信号日等权计算，兑现比例以全部到期入选为分母。未模拟账户持仓。
      </p>
      <details>
        <summary>各期表现</summary>
        {v.periods.map((x) => (
          <p key={x.day}>
            {x.day} → {x.maturity || '未到期'}　
            {x.codes
              .map(
                (code, i) => code + ' ' + (x.maturity ? pct(x.returns[i]) : ''),
              )
              .join('、') || '无候选'}
          </p>
        ))}
      </details>
      <button
        onClick={() => download(JSON.stringify(v, null, 2), 'signals.json')}
      >
        导出信号研究
      </button>
    </section>
  )
}
